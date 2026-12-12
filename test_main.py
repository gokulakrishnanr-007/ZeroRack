"""Main SkillRack automation controller (`UCL`) and standalone entrypoint."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import queue
import threading
import time
from typing import Any, Callable
import warnings

from pynput.keyboard import Listener
from selenium import webdriver
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.by import By
from selenium.webdriver.edge.options import Options as EdgeOptions
from selenium.webdriver.edge.service import Service as EdgeService
from selenium.webdriver.firefox.options import Options as FirefoxOptions
from selenium.webdriver.firefox.service import Service as FirefoxService
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from apicall import InvalidGroqKeyError
from login import LoginFailedError, login, standard_navigation
from navigation import (
    LANGUAGE_CONFIG,
    NavigationState,
    navigate_code_editor,
    program_solution_algorithm,
    scrape_navigation_options,
)
from type_code import RuntimeControlInterrupted, set_runtime_controls

VALID_NAV_KEYS = set("0123456789abcdefg")
BROWSER_CHOICES = ("auto", "firefox", "chrome", "edge")


class BotStoppedException(Exception):
    """Raised when a clean shutdown is requested by the controller."""


class SkipChallengeException(Exception):
    """Raised when the user requests skipping the current challenge."""


class _ControllerOverlay:
    """Headless status proxy used when launched from the ZeroRack PyWebView UI."""

    def __init__(self, status_callback: Callable[[str], None] | None = None) -> None:
        self._callback = status_callback

    def set_status(self, text: str) -> None:
        if self._callback is not None:
            self._callback(text)

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None


def _find_cached_driver(folder_name: str, exe_name: str) -> str | None:
    """Return most recently cached Selenium driver binary if present locally."""
    base = Path.home() / ".cache" / "selenium" / folder_name
    if not base.exists():
        return None
    try:
        candidates = sorted(
            base.rglob(exe_name), key=lambda p: p.stat().st_mtime, reverse=True
        )
        return str(candidates[0]) if candidates else None
    except Exception:
        return None


def _launch_with_cache(driver_cls, service_cls, opts, cache_folder: str, exe_name: str):
    """Launch WebDriver from local cache immediately, falling back to Selenium Manager."""
    cached = _find_cached_driver(cache_folder, exe_name)
    if cached:
        try:
            service = service_cls(executable_path=cached, log_output=os.devnull)
            return driver_cls(service=service, options=opts)
        except Exception:
            pass
    return driver_cls(options=opts)


def _launch_firefox():
    opts = FirefoxOptions()
    opts.set_preference("dom.webdriver.enabled", False)
    opts.set_preference("useAutomationExtension", False)
    opts.set_preference("dom.event.clipboardevents.enabled", False)
    opts.set_preference("browser.shell.checkDefaultBrowser", False)
    opts.set_preference("app.update.enabled", False)
    opts.set_preference("datareporting.policy.dataSubmissionEnabled", False)
    opts.set_preference("browser.startup.homepage_override.mstone", "ignore")
    opts.set_preference("toolkit.telemetry.enabled", False)
    return _launch_with_cache(
        webdriver.Firefox, FirefoxService, opts, "geckodriver", "geckodriver.exe"
    )


def _apply_chromium_fast_flags(opts) -> None:
    for flag in (
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-sync",
        "--disable-background-networking",
        "--disable-default-apps",
    ):
        opts.add_argument(flag)
    try:
        opts.add_experimental_option("excludeSwitches", ["enable-automation"])
        opts.add_experimental_option("useAutomationExtension", False)
    except Exception:
        pass


def _launch_chrome():
    opts = ChromeOptions()
    _apply_chromium_fast_flags(opts)
    return _launch_with_cache(
        webdriver.Chrome, ChromeService, opts, "chromedriver", "chromedriver.exe"
    )


def _launch_edge():
    opts = EdgeOptions()
    _apply_chromium_fast_flags(opts)
    return _launch_with_cache(
        webdriver.Edge, EdgeService, opts, "msedgedriver", "msedgedriver.exe"
    )


def create_webdriver(browser: str = "auto"):
    """Launch Chrome, Edge, or Firefox (auto-detect tries Chrome -> Edge -> Firefox for speed)."""
    choice = (browser or "auto").strip().lower()
    if choice not in BROWSER_CHOICES:
        choice = "auto"

    launchers = {
        "chrome": _launch_chrome,
        "edge": _launch_edge,
        "firefox": _launch_firefox,
    }

    order = ["chrome", "edge", "firefox"] if choice == "auto" else [choice]
    errors: list[str] = []
    for name in order:
        try:
            driver = launchers[name]()
            if name in ("chrome", "edge"):
                try:
                    driver.execute_cdp_cmd(
                        "Page.addScriptToEvaluateOnNewDocument",
                        {
                            "source": (
                                "Object.defineProperty(navigator, 'webdriver', "
                                "{get: () => undefined});"
                            )
                        },
                    )
                except Exception:
                    pass
            print(f"🌐 Launched {name.capitalize()} WebDriver.", flush=True)
            return driver
        except Exception as exc:
            errors.append(f"{name}: {exc}")

    raise RuntimeError(
        "Could not start a supported browser (Chrome, Edge, or Firefox). "
        + " | ".join(errors)
    )


def key_to_zero_based_index(key_or_idx: Any, one_based_keyboard: bool = True) -> int | None:
    """Convert an integer index or 1-9 / a-g key into SkillRack's 0-based index."""
    if isinstance(key_or_idx, int) and not isinstance(key_or_idx, bool):
        return key_or_idx if key_or_idx >= 0 else None

    raw = str(key_or_idx).strip().lower()
    if not raw:
        return None

    if raw.startswith("idx:"):
        try:
            idx = int(raw[4:])
            return idx if idx >= 0 else None
        except ValueError:
            return None

    if raw.isdigit():
        num = int(raw)
        if one_based_keyboard:
            # 1->0, 2->1, ..., 9->8, 0->9 (10th item)
            return 9 if num == 0 else num - 1
        return num

    if len(raw) == 1 and "a" <= raw <= "g":
        return ord(raw) - ord("a") + 10

    return None


class UCL:
    """Handles WebDriver lifecycle, login, navigation, and solution execution."""

    def __init__(
        self,
        nav_queue: queue.Queue[Any] | None = None,
        status_callback: Callable[[str], None] | None = None,
        solved_callback: Callable[[int], None] | None = None,
        options_callback: Callable[[int, list[dict]], None] | None = None,
        stats_callback: Callable[[int, int], None] | None = None,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
        auto_language: str | None = None,
        headless_overlays: bool = False,
        stop_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
        skip_event: threading.Event | None = None,
        browser: str = "auto",
    ) -> None:
        """Initialize WebDriver, overlay, and log into SkillRack."""
        self.nav_queue: queue.Queue[Any] = nav_queue if nav_queue is not None else queue.Queue()
        self.status_callback = status_callback
        self.solved_callback = solved_callback
        self.options_callback = options_callback
        self.stats_callback = stats_callback
        self.progress_callback = progress_callback
        self.auto_language = auto_language if auto_language in {"0", "1", "2", "3", "4", "5"} else None
        self.stop_event = stop_event if stop_event is not None else threading.Event()
        self.pause_event = pause_event if pause_event is not None else threading.Event()
        self.skip_event = skip_event if skip_event is not None else threading.Event()
        self.nav_state = NavigationState()
        self.solved_count = 0
        self.retried_count = 0
        self.current_topic_title = ""
        self.current_part_title = ""
        self.current_part_total = 0
        self.part_solved_count = 0
        self.current_topic_parts: list[str] = []
        self._last_scraped_options: dict[int, list[dict]] = {}

        set_runtime_controls(self.pause_event, self.stop_event, self.skip_event)

        self._captcha_module = None
        self.driver = create_webdriver(browser)
        self.overlay = _ControllerOverlay(status_callback)

        login(self.driver, self.overlay)

    def _init_captcha_engine(self) -> None:
        """Load OCR engine on the main thread with visible progress."""
        if self._captcha_module is not None:
            return
        self.overlay.set_status("Loading OCR (1/3)...")
        print("[OCR 1/3] Preparing OCR libraries...", flush=True)
        os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
        os.environ.setdefault("NVIDIA_VISIBLE_DEVICES", "")
        warnings.filterwarnings("ignore")
        for logger_name in ("easyocr", "easyocr.easyocr"):
            logging.getLogger(logger_name).setLevel(logging.ERROR)
        import captcha_solver

        captcha_solver.warmup(status_callback=self.overlay.set_status)
        self._captcha_module = captcha_solver

    def _solve_captcha(self, element_id: str) -> None:
        self.overlay.set_status("🔐 Solving CAPTCHA...")
        if self._captcha_module is None:
            self._init_captcha_engine()
        self._captcha_module.solve_captcha(self.driver, element_id)

    def request_stop(self) -> None:
        """Signal the automation loop to stop and close the browser cleanly."""
        self.stop_event.set()
        self.pause_event.clear()
        try:
            self.driver.quit()
        except Exception:
            pass

    def request_pause(self) -> None:
        self.pause_event.set()
        self.overlay.set_status("Paused (F8 to resume)")

    def request_resume(self) -> None:
        self.pause_event.clear()
        self.overlay.set_status("Resumed")

    def request_skip(self) -> None:
        self.skip_event.set()
        self.pause_event.clear()
        self.overlay.set_status("Skipping challenge...")

    def _check_controls(self) -> None:
        if self.stop_event.is_set():
            raise BotStoppedException("Automation stopped by controller.")
        if self.skip_event.is_set():
            raise SkipChallengeException("Challenge skipped by user.")
        while self.pause_event.is_set():
            if self.stop_event.is_set():
                raise BotStoppedException("Automation stopped by controller.")
            if self.skip_event.is_set():
                raise SkipChallengeException("Challenge skipped by user.")
            time.sleep(0.1)

    def _emit_options(self, step_index: int, options: list[dict]) -> None:
        if self.options_callback is not None:
            self.options_callback(step_index, options)

    def _emit_stats(self) -> None:
        if self.stats_callback is not None:
            self.stats_callback(self.solved_count, self.retried_count)

    def _emit_progress(self, payload: dict[str, Any]) -> None:
        if self.progress_callback is not None:
            self.progress_callback(payload)

    def _notify_solved(self) -> None:
        self.solved_count += 1
        self.part_solved_count += 1
        if self.solved_callback is not None:
            self.solved_callback(self.solved_count)
        self._emit_stats()
        self._emit_progress(
            {
                "event": "problem_solved",
                "language": self.nav_state.ai_response_language,
                "topic": self.current_topic_title,
                "part": self.current_part_title,
                "part_solved": self.part_solved_count,
                "part_total": self.current_part_total,
                "topic_parts": self.current_topic_parts,
            }
        )
        if self.current_part_total > 0 and self.part_solved_count >= self.current_part_total:
            self._emit_progress(
                {
                    "event": "part_completed",
                    "language": self.nav_state.ai_response_language,
                    "topic": self.current_topic_title,
                    "part": self.current_part_title,
                    "solved": self.part_solved_count,
                    "topic_parts": self.current_topic_parts,
                }
            )

    def _notify_retried(self) -> None:
        self.retried_count += 1
        self._emit_stats()

    def _resolve_navigation_choice(
        self, raw_input: Any, scraped: list[dict], step_index: int
    ) -> int | None:
        if isinstance(raw_input, int) and not isinstance(raw_input, bool):
            return raw_input if raw_input >= 0 else None

        text = str(raw_input).strip().lower()
        if text.isdigit():
            disp = 10 if text == "0" else int(text)
            if scraped:
                match = next((o for o in scraped if int(o.get("display", -1)) == disp), None)
                if match is not None and int(match.get("index", -1)) >= 0:
                    return int(match["index"])
                return None
            return disp if step_index == 2 else disp - 1

        return key_to_zero_based_index(raw_input, one_based_keyboard=True)

    def wait_for_user_input(self, step_index: int = 1) -> int:
        """Return 0-based navigation index from auto-language, UI picker/1-9, or keyboard."""
        self._check_controls()

        if step_index == 1 and self.auto_language is not None:
            choice = int(self.auto_language)
            lang_name = LANGUAGE_CONFIG.get(choice, (f"Option {choice}", ""))[0]
            self.overlay.set_status(f"Opening {lang_name}...")
            self._emit_options(step_index, [])
            return choice

        scraped = scrape_navigation_options(self.driver, step_index)
        self._last_scraped_options[step_index] = scraped
        self._emit_options(step_index, scraped)
        step_hint = {1: "Pick language (1-9)", 2: "Pick topic (1-9)", 3: "Pick part (1-9)"}.get(
            step_index, "Pick option (1-9)"
        )
        self.overlay.set_status(step_hint)

        pressed_key: str | None = None
        key_lock = threading.Lock()

        def on_press(key):
            nonlocal pressed_key
            try:
                ch = key.char.lower() if getattr(key, "char", None) else ""
                if not ch and getattr(key, "vk", None) is not None:
                    vk = int(key.vk)
                    if 96 <= vk <= 105:
                        ch = str(vk - 96)
                if ch in VALID_NAV_KEYS:
                    with key_lock:
                        pressed_key = ch
                    return False
            except Exception:
                pass
            return None

        listener = Listener(on_press=on_press)
        listener.start()
        navigate_choice: int | None = None
        try:
            while navigate_choice is None:
                self._check_controls()
                with key_lock:
                    if pressed_key is not None:
                        navigate_choice = self._resolve_navigation_choice(
                            pressed_key, scraped, step_index
                        )
                        pressed_key = None
                        if navigate_choice is not None:
                            break
                try:
                    queued = self.nav_queue.get(timeout=0.1)
                    navigate_choice = self._resolve_navigation_choice(
                        queued, scraped, step_index
                    )
                except queue.Empty:
                    pass
        finally:
            self._emit_options(step_index, [])
            try:
                listener.stop()
            except Exception:
                pass
            while not self.nav_queue.empty():
                try:
                    self.nav_queue.get_nowait()
                except queue.Empty:
                    break

        self.overlay.set_status(f"Opening #{navigate_choice + 1}...")
        chosen_item = next(
            (o for o in self._last_scraped_options.get(step_index, []) if o.get("index") == navigate_choice),
            None,
        )
        if step_index == 2:
            self.current_topic_title = chosen_item["title"] if chosen_item else f"Topic {navigate_choice + 1}"
            self.current_part_title = ""
            self.current_topic_parts = []
            self.part_solved_count = 0
            self._emit_progress(
                {
                    "event": "select_topic",
                    "language": self.nav_state.ai_response_language,
                    "topic": self.current_topic_title,
                }
            )
        elif step_index == 3:
            self.current_topic_parts = [
                str(o.get("title", "")) for o in self._last_scraped_options.get(3, []) if o.get("title")
            ]
            self.current_part_title = chosen_item["title"] if chosen_item else f"Part {navigate_choice + 1}"
            self.current_part_total = int(chosen_item.get("challenges_count", 0)) if chosen_item else 0
            self.part_solved_count = 0
            self._emit_progress(
                {
                    "event": "select_part",
                    "language": self.nav_state.ai_response_language,
                    "topic": self.current_topic_title,
                    "part": self.current_part_title,
                    "topic_parts": self.current_topic_parts,
                }
            )
        return navigate_choice

    def restart_program(self) -> None:
        """Navigate back to Code Tutor root and restart main_program()."""
        self.skip_event.clear()
        if self.stop_event.is_set():
            raise BotStoppedException("Automation stopped.")
        print("⚠ Restarting program...")
        standard_navigation(self.driver)

    def _has_challenge_panel(self) -> bool:
        return bool(
            self.driver.find_elements(By.CLASS_NAME, "ace_editor")
            or self.driver.find_elements(By.ID, "multifibpanel")
        )

    def _handle_skip(self) -> None:
        """Recover cleanly from a user Skip request by proceeding or returning to track."""
        self.skip_event.clear()
        print("⏭️ Skipping current challenge...")
        try:
            proceed_btns = self.driver.find_elements(By.XPATH, "//button[contains(.,'Proceed')]")
            visible = [b for b in proceed_btns if b.is_displayed()]
            if visible:
                self.driver.execute_script("arguments[0].click();", visible[0])
                time.sleep(1.5)
                return
        except Exception:
            pass
        standard_navigation(self.driver)

    def main_program(self) -> None:
        """Run the main navigation and problem-solving loop."""
        while not self.stop_event.is_set():
            try:
                navigate_choice = 0
                for navigating_input_count in range(1, 4):
                    self._check_controls()
                    navigate_choice = self.wait_for_user_input(navigating_input_count)
                    nav_err = navigate_code_editor(
                        self.driver,
                        navigate_choice,
                        navigating_input_count,
                        self.nav_state,
                    )
                    if nav_err is not None:
                        raise nav_err
                    time.sleep(0.3)

                def inner_container_program() -> None:
                    self._check_controls()
                    try:
                        expected_first = f"j_id_4i:cttbl:{navigate_choice}:j_id_4q"
                        if self.nav_state.first_container_button_class == expected_first:
                            print("inside first container button class condition")
                            self._solve_captcha("j_id_5s")
                        else:
                            if not self.driver.find_elements(By.ID, "capval"):
                                first_btn_locators = self.driver.find_elements(
                                    By.ID, "pctbl:0:j_id_5w"
                                ) or self.driver.find_elements(By.CSS_SELECTOR, "button[id^='pctbl:0:']")
                                if not first_btn_locators:
                                    WebDriverWait(self.driver, 10).until(
                                        EC.presence_of_element_located(
                                            (By.CSS_SELECTOR, "button[id^='pctbl:0:'], #capval")
                                        )
                                    )
                                    first_btn_locators = self.driver.find_elements(
                                        By.ID, "pctbl:0:j_id_5w"
                                    ) or self.driver.find_elements(By.CSS_SELECTOR, "button[id^='pctbl:0:']")
                                if first_btn_locators:
                                    self.driver.execute_script("arguments[0].click();", first_btn_locators[0])
                                    print("✅ First Program button Clicked.")
                            self._solve_captcha("j_id_76")

                        program_solution_algorithm(
                            self.driver,
                            self.overlay,
                            self.nav_state,
                            retry_callback=self._notify_retried,
                        )
                        print("✅ Program solution completed")
                        self._notify_solved()
                    except (BotStoppedException, LoginFailedError, InvalidGroqKeyError, SkipChallengeException):
                        raise
                    except RuntimeControlInterrupted as exc:
                        if exc.reason == "stop":
                            raise BotStoppedException("Automation stopped.") from exc
                        raise SkipChallengeException("Challenge skipped.") from exc
                    except Exception as exc:
                        print(f"❌ Inner Container Error: {exc}")
                        raise

                inner_container_program()

                while not self.stop_event.is_set():
                    try:
                        self._check_controls()
                        first_program_button = self.driver.find_elements(
                            By.ID, "pctbl:0:j_id_5w"
                        ) or self.driver.find_elements(By.CSS_SELECTOR, "button[id^='pctbl:0:']")
                        has_editor = self._has_challenge_panel()

                        if not first_program_button and not has_editor:
                            print("⚠ First program button and ace_editor not found. Restarting...")
                            if self.part_solved_count > 0:
                                self._emit_progress(
                                    {
                                        "event": "part_completed",
                                        "language": self.nav_state.ai_response_language,
                                        "topic": self.current_topic_title,
                                        "part": self.current_part_title,
                                        "solved": self.part_solved_count,
                                        "topic_parts": self.current_topic_parts,
                                    }
                                )
                            self.restart_program()
                            break
                        elif first_program_button and not has_editor:
                            inner_container_program()
                        else:
                            program_solution_algorithm(
                                self.driver,
                                self.overlay,
                                self.nav_state,
                                retry_callback=self._notify_retried,
                            )
                            self._notify_solved()
                    except (BotStoppedException, LoginFailedError, InvalidGroqKeyError):
                        raise
                    except (SkipChallengeException, RuntimeControlInterrupted) as exc:
                        if isinstance(exc, RuntimeControlInterrupted) and exc.reason == "stop":
                            raise BotStoppedException("Automation stopped.") from exc
                        self._handle_skip()
                        if not self._has_challenge_panel():
                            break
                    except Exception as exc:
                        print(f"❌ Main Loop Error: {exc}")
                        self.restart_program()
                        break

            except (BotStoppedException, LoginFailedError) as exc:
                print(f"🛑 {exc}")
                return
            except InvalidGroqKeyError:
                self.request_stop()
                raise
            except (SkipChallengeException, RuntimeControlInterrupted) as exc:
                if isinstance(exc, RuntimeControlInterrupted) and exc.reason == "stop":
                    print("🛑 Automation stopped cleanly.")
                    return
                self._handle_skip()
            except Exception as exc:
                if self.stop_event.is_set():
                    return
                print(f"❌ Fatal Error: {exc}")
                try:
                    self.restart_program()
                except (BotStoppedException, LoginFailedError):
                    return
                except InvalidGroqKeyError:
                    self.request_stop()
                    raise


if __name__ == "__main__":
    UCL(
        status_callback=lambda msg: print(f"[Status] {msg}", flush=True),
        headless_overlays=True,
    ).main_program()
