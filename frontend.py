"""ZeroRack PyWebView Frontend (Warm Cream / Deep Indigo / Emerald / Tangerine).

Uses Windows Edge WebView2 via pywebview:
- Starts cleanly with only the main Dashboard window (`ZeroRack` + GK-Builds splash)
- Creates the frameless always-on-top Mini Bar HUD (`ZeroRack HUD`) dynamically on Start
  and destroys it on Expand/Stop so no blank window ever lingers on Desktop
"""

from __future__ import annotations

import ctypes
import multiprocessing
import os
import queue
import sys
import threading
import time
from typing import Any

from pynput import keyboard as pynput_keyboard
import webview

from bot_bridge import (
    BUNDLE_DIR,
    BotProcessManager,
    LANGUAGE_OPTIONS,
    annotate_options,
    load_settings,
    run_worker,
    save_settings,
    toggle_option_completed,
)

UI_DIR = BUNDLE_DIR / "ui"
ICON_PATH = BUNDLE_DIR / "zerorack.ico"


def _format_status(raw: str) -> str:
    text = (raw or "").strip()
    low = text.lower()
    if "press a key from (0-9)" in low:
        return "Pick option (1–9)"
    if "logging in" in low:
        return "Logging in..."
    if "opening browser" in low or "zerorack by gk-builds" in low or "checking groq" in low or "starting browser" in low or "loading models" in low:
        return "Opening browser..."
    if "opening skillrack" in low:
        return "Opening SkillRack..."
    if "identifying solution" in low:
        return "Finding solution..."
    if "typing extracted solution" in low:
        return "Typing solution..."
    if "typing ai solution" in low:
        return "Typing AI solution..."
    if "solving via groq" in low:
        return text.replace("Solving via Groq ", "Solving ")
    if "typing attempt" in low:
        return text.replace("Typing Attempt ", "Typing ")
    if "fix & run manually" in low:
        return "Fix & click Run"
    return text


class MiniBarAPI:
    """Dedicated JS API proxy for the dynamically created Mini Bar window."""

    def __init__(self, core: "ZeroRackAPI") -> None:
        self._core = core

    def poll_state(self) -> dict[str, Any]:
        return self._core.poll_minibar_state()

    def toggle_pause(self) -> None:
        self._core.toggle_pause()

    def skip_challenge(self) -> None:
        self._core.skip_challenge()

    def expand_to_dashboard(self) -> None:
        self._core.expand_to_dashboard()

    def stop_bot(self) -> None:
        self._core.stop_bot()

    def send_nav_choice(self, zero_based_index: int, display_label: str) -> None:
        self._core.send_nav_choice(zero_based_index, display_label)

    def send_nav_key_num(self, display_num: int) -> None:
        self._core.send_nav_key_num(display_num)

    def toggle_picker_item_completed(self, step_index: int, title: str) -> None:
        self._core.toggle_picker_item_completed(step_index, title)

    def resize_minibar(self, height: int) -> None:
        self._core.resize_minibar(height)


class ZeroRackAPI:
    """Thread-safe JS bridge exposed to the Dashboard and Mini Bar.

    Note: All internal Python objects (windows, BotProcessManager, locks) MUST
    use underscore-prefixed names so pywebview does not recursively inspect
    WinForms `.native` objects during JS bridge registration.
    """

    _MINIBAR_WIDTH = 496

    def __init__(self, ui_uri: str) -> None:
        self._ui_uri = ui_uri
        self._bot = BotProcessManager()
        self._lock = threading.Lock()
        self._win_lock = threading.Lock()
        self._paused = False
        self._launching = False
        self._collapsed = False
        self._status = "Idle"
        self._logs: list[str] = []
        self._options_step = 0
        self._options: list[dict] = []
        self._elapsed_seconds = 0
        self._active_tab_request = ""
        self._account_error = ""
        self._last_f8_time = 0.0

        self._dash_win: webview.Window | None = None
        self._mini_win: webview.Window | None = None
        self._stop_threads = threading.Event()
        self._hotkey_listener: pynput_keyboard.Listener | None = None

    def _attach_dashboard(self, dash_win: webview.Window) -> None:
        self._dash_win = dash_win
        threading.Thread(target=self._event_loop, daemon=True).start()
        threading.Thread(target=self._timer_loop, daemon=True).start()
        self._start_hotkey_listener()

    def _start_hotkey_listener(self) -> None:
        def on_press(key):
            if key == pynput_keyboard.Key.f8:
                now = time.monotonic()
                if now - self._last_f8_time > 0.35:
                    self._last_f8_time = now
                    self.toggle_pause()
                return

            with self._lock:
                picking = self._options_step > 0 and bool(self._options)
            if not picking or not self._bot.is_running:
                return

            ch = ""
            try:
                if getattr(key, "char", None):
                    ch = str(key.char).lower()
                elif getattr(key, "vk", None) is not None:
                    vk = int(key.vk)
                    if 96 <= vk <= 105:
                        ch = str(vk - 96)
                    elif 48 <= vk <= 57:
                        ch = str(vk - 48)
            except Exception:
                ch = ""

            if ch in set("0123456789abcdefg"):
                now = time.monotonic()
                if now - getattr(self, "_last_nav_key_time", 0.0) > 0.25:
                    self._last_nav_key_time = now
                    if ch.isdigit():
                        self.send_nav_key_num(int(ch))
                    else:
                        self._bot.send_nav_key(ch)

        try:
            listener = pynput_keyboard.Listener(on_press=on_press)
            listener.daemon = True
            listener.start()
            self._hotkey_listener = listener
        except Exception:
            pass

    def _event_loop(self) -> None:
        while not self._stop_threads.is_set():
            try:
                kind, payload = self._bot.event_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            if kind == "status":
                with self._lock:
                    self._status = _format_status(str(payload))
            elif kind == "options":
                step, opts = payload
                with self._lock:
                    self._options_step = int(step)
                    self._options = list(opts or [])
            elif kind == "log":
                with self._lock:
                    self._logs.append(str(payload))
                    if len(self._logs) > 600:
                        self._logs = self._logs[-400:]
            elif kind == "browser_ready":
                with self._lock:
                    should_pop_minibar = self._launching
                    self._launching = False
                if should_pop_minibar:
                    threading.Thread(
                        target=self._collapse_after_browser_ready, daemon=True
                    ).start()
            elif kind == "stopped":
                returncode, stop_requested = payload
                with self._lock:
                    self._paused = False
                    self._launching = False
                    self._options = []
                    if returncode == 2:
                        msg = "Invalid SkillRack Login"
                        self._status = msg
                        self._account_error = (
                            "SkillRack rejected those credentials. Update them and try again."
                        )
                        self._active_tab_request = "account"
                        self._logs.append(f"[ZeroRack] {msg}.")
                    elif returncode == 3:
                        msg = "Invalid Groq API Key"
                        self._status = msg
                        self._account_error = (
                            "Groq rejected your API key (401). Update your Groq API Key in Account and try again."
                        )
                        self._active_tab_request = "account"
                        self._logs.append(f"[ZeroRack] {msg}.")
                    else:
                        msg = "Stopped" if stop_requested else f"Exited ({returncode})"
                        self._status = msg
                        self._logs.append(f"[ZeroRack] Bot {msg}.")
                        if not stop_requested and returncode != 0:
                            self._active_tab_request = "logs"
                if self._collapsed:
                    self.expand_to_dashboard()

    def _timer_loop(self) -> None:
        while not self._stop_threads.is_set():
            time.sleep(1.0)
            with self._lock:
                if self._bot.is_running and not self._paused:
                    self._elapsed_seconds += 1

    # ---- JS API Methods ----
    def get_initial_state(self) -> dict[str, Any]:
        s = load_settings()
        needs_setup = not (
            s.get("login_id") and s.get("login_password") and s.get("groq_api_key")
        )
        return {"settings": s, "needs_setup": needs_setup}

    def poll_state(self) -> dict[str, Any]:
        with self._lock:
            tab_req = self._active_tab_request
            self._active_tab_request = ""
            acc_err = self._account_error
            self._account_error = ""
            return {
                "running": self._bot.is_running,
                "launching": self._launching,
                "paused": self._paused,
                "status": self._status,
                "solved": self._bot.solved_count,
                "retried": self._bot.retried_count,
                "elapsed_seconds": self._elapsed_seconds,
                "options_step": self._options_step,
                "options": list(self._options),
                "logs": list(self._logs),
                "active_tab_request": tab_req,
                "account_error": acc_err,
            }

    def poll_minibar_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._bot.is_running,
                "paused": self._paused,
                "status": self._status,
                "solved": self._bot.solved_count,
                "retried": self._bot.retried_count,
                "elapsed_seconds": self._elapsed_seconds,
                "options_step": self._options_step,
                "options": list(self._options),
            }

    def save_account(self, payload: dict[str, str]) -> bool:
        save_settings(payload)
        return True

    def start_bot(self, payload: dict[str, str]) -> bool:
        save_settings(payload)
        level_choice = payload.get("level_choice", "1")
        lang_choice = payload.get("language_choice", "1")
        lang_label = dict(LANGUAGE_OPTIONS).get(lang_choice, "Manual Selection")
        browser = payload.get("browser", "auto")
        groq_model = payload.get("groq_model", "auto")

        with self._lock:
            self._paused = False
            self._launching = True
            self._elapsed_seconds = 0
            self._options = []
            self._status = "Opening browser..."
            self._logs = [
                f"[ZeroRack by GK-Builds] Starting (Level {level_choice}, {lang_label}, browser: {browser})..."
            ]

        with self._win_lock:
            self._collapsed = False

        self._bot.start(
            payload["login_id"],
            payload["login_password"],
            payload["groq_api_key"],
            lang_choice,
            groq_model,
            browser,
            level_choice,
        )
        return True

    def toggle_pause(self) -> None:
        if not self._bot.is_running:
            return
        with self._lock:
            self._paused = not self._paused
            paused = self._paused
            if paused:
                self._status = "Paused (F8)"
                self._logs.append("[ZeroRack] Paused (press F8 or Resume to continue).")
            else:
                self._status = "Resumed"
                self._logs.append("[ZeroRack] Resumed.")
        if paused:
            self._bot.pause()
        else:
            self._bot.resume()

    def skip_challenge(self) -> None:
        if not self._bot.is_running:
            return
        with self._lock:
            self._paused = False
            self._status = "Skipping..."
            self._logs.append("[ZeroRack] Skipping current challenge...")
        self._bot.skip()

    def stop_bot(self) -> None:
        with self._lock:
            self._paused = False
            self._launching = False
            self._options = []
            self._status = "Stopping..."
            self._logs.append("[ZeroRack] Stopping bot...")
        self._bot.stop()
        with self._win_lock:
            was_collapsed = self._collapsed
        if was_collapsed:
            self.expand_to_dashboard()

    def clear_logs(self) -> None:
        with self._lock:
            self._logs.clear()

    def send_nav_choice(self, zero_based_index: int, display_label: str) -> None:
        with self._lock:
            self._options = []
            self._status = f"Opening {display_label}..."
            self._logs.append(f"[Nav] Selected {display_label}")
        self._bot.send_nav_index(int(zero_based_index))

    def send_nav_key_num(self, display_num: int) -> None:
        with self._lock:
            self._options = []
            self._status = f"Opening #{display_num}..."
            self._logs.append(f"[Nav] Selected #{display_num}")
        self._bot.send_nav_key(str(display_num))

    def toggle_picker_item_completed(self, step_index: int, title: str) -> None:
        if not title:
            return
        new_state = toggle_option_completed(
            int(step_index),
            title,
            self._bot.current_language,
            self._bot.current_topic,
        )
        with self._lock:
            self._options = annotate_options(
                int(step_index),
                self._options,
                self._bot.current_language,
                self._bot.current_topic,
            )
            mark = "✓ Marked completed" if new_state else "Unmarked"
            self._logs.append(f"[Progress] {mark}: {title}")

    def resize_minibar(self, height: int) -> None:
        with self._win_lock:
            win = self._mini_win
        if win is None:
            return
        try:
            win.resize(self._MINIBAR_WIDTH, max(86, int(height)))
        except Exception:
            pass

    def _destroy_minibar(self) -> None:
        with self._win_lock:
            win = self._mini_win
            self._mini_win = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    @staticmethod
    def _resolve_hwnd(win: webview.Window | None, title: str) -> int:
        if win is not None:
            try:
                native = getattr(win, "native", None)
                if native is not None and hasattr(native, "Handle"):
                    return int(native.Handle.ToInt64())
            except Exception:
                pass
        try:
            return int(ctypes.windll.user32.FindWindowW(None, title) or 0)
        except Exception:
            return 0

    def _pin_minibar_topmost(self) -> None:
        """Promote Mini Bar HWND to Windows HWND_TOPMOST without stealing focus."""
        with self._win_lock:
            win = self._mini_win
        hwnd = self._resolve_hwnd(win, "ZeroRack HUD")
        if not hwnd:
            return
        try:
            # HWND_TOPMOST=-1; SWP_NOSIZE(1) | SWP_NOMOVE(2) | SWP_NOACTIVATE(0x10) | SWP_SHOWWINDOW(0x40)
            ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
        except Exception:
            pass

    def _bring_dashboard_to_front(self, dash_win: webview.Window | None) -> None:
        hwnd = self._resolve_hwnd(dash_win, "ZeroRack")
        if not hwnd:
            return
        try:
            user32 = ctypes.windll.user32
            # Toggle TOPMOST -> NOTOPMOST to raise above browser windows cleanly
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def _collapse_after_browser_ready(self) -> None:
        # Let browser window finish foregrounding before floating Mini Bar on top of it
        time.sleep(0.35)
        if not self._bot.is_running:
            return
        self.collapse_to_minibar()
        time.sleep(0.25)
        self._pin_minibar_topmost()

    def collapse_to_minibar(self) -> None:
        with self._lock:
            self._launching = False
        with self._win_lock:
            self._collapsed = True
            dash_win = self._dash_win
        if dash_win is not None:
            try:
                dash_win.hide()
            except Exception:
                pass
        with self._win_lock:
            if not self._collapsed:
                return
            if self._mini_win is None:
                screens = webview.screens
                sw = screens[0].width if screens else 1366
                mini_x = max(12, sw - self._MINIBAR_WIDTH - 16)
                mini = webview.create_window(
                    title="ZeroRack HUD",
                    url=f"{self._ui_uri}#minibar",
                    js_api=MiniBarAPI(self),
                    width=self._MINIBAR_WIDTH,
                    height=86,
                    x=mini_x,
                    y=16,
                    frameless=True,
                    easy_drag=False,
                    on_top=True,
                    resizable=False,
                    shadow=True,
                    background_color="#F5F2EB",
                )
                mini.events.shown += lambda: threading.Thread(
                    target=self._pin_minibar_topmost, daemon=True
                ).start()
                self._mini_win = mini
            else:
                try:
                    self._mini_win.show()
                except Exception:
                    pass
                self._pin_minibar_topmost()

    def expand_to_dashboard(self) -> None:
        with self._win_lock:
            self._collapsed = False
            dash_win = self._dash_win
        self._destroy_minibar()
        with self._lock:
            if self._bot.is_running and not self._active_tab_request:
                self._active_tab_request = "logs"
        if dash_win is not None:
            try:
                dash_win.show()
                self._bring_dashboard_to_front(dash_win)
            except Exception:
                pass

    def _shutdown(self) -> None:
        self._stop_threads.set()
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
        if self._bot.is_running:
            self._bot.stop()
        self._destroy_minibar()
        os._exit(0)


def main() -> None:
    multiprocessing.freeze_support()
    if "--worker" in sys.argv:
        run_worker()
        return
    if "--check-frozen" in sys.argv:
        import bs4, easyocr, easyocr.detection, easyocr.recognition, groq, pynput, sympy, torch, torchvision, torchvision.ops
        import selenium.webdriver.chrome.webdriver, selenium.webdriver.edge.webdriver, selenium.webdriver.firefox.webdriver
        assert hasattr(torch.ops.torchvision, "nms"), "torchvision::nms missing"
        import captcha_solver
        captcha_solver.warmup()
        print("FROZEN_IMPORTS_OK", flush=True)
        return

    ui_uri = (UI_DIR / "index.html").as_uri()
    api = ZeroRackAPI(ui_uri)

    screens = webview.screens
    sw = screens[0].width if screens else 1366
    sh = screens[0].height if screens else 768
    dash_w, dash_h = 620, 560
    dash_x = max(0, (sw - dash_w) // 2)
    dash_y = max(0, (sh - dash_h) // 2 - 20)

    dash_win = webview.create_window(
        title="ZeroRack",
        url=f"{ui_uri}#dashboard",
        js_api=api,
        width=dash_w,
        height=dash_h,
        x=dash_x,
        y=dash_y,
        min_size=(540, 440),
        background_color="#F5F2EB",
    )

    dash_win.events.closed += api._shutdown

    def on_started() -> None:
        api._attach_dashboard(dash_win)

    icon_arg = str(ICON_PATH) if ICON_PATH.exists() else None
    webview.start(on_started, icon=icon_arg, debug=False)


if __name__ == "__main__":
    main()
