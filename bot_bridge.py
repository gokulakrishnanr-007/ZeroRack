"""Direct IPC bridge between the ZeroRack PyWebView frontend and UCL controller."""

from __future__ import annotations

import ast
from datetime import datetime
import json
import os
import queue
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

IS_FROZEN = bool(getattr(sys, "frozen", False))
PROJECT_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", PROJECT_DIR))
SETTINGS_FILE = PROJECT_DIR / "frontend_settings.json"
PROGRESS_FILE = PROJECT_DIR / "bot_progress.json"
CONFIG_FILE = BUNDLE_DIR / "config.py"
APICALL_FILE = BUNDLE_DIR / "apicall.py"

VALID_NAV_KEYS = set("0123456789abcdefg")
BROWSER_CHOICES: tuple[str, ...] = ("auto", "firefox", "chrome", "edge")

# Matches the exact order & backend case 0-5 in navigation.py on codeprogramgroup.xhtml
LANGUAGE_OPTIONS: list[tuple[str, str]] = [
    ("0", "C Programming"),
    ("1", "Java Programming"),
    ("2", "Python Programming"),
    ("3", "C++ Programming"),
    ("4", "SQL"),
    ("5", "Data Structures in C"),
]
VALID_LANGUAGE_CHOICES = {code for code, _ in LANGUAGE_OPTIONS} | {"manual"}
VALID_LEVEL_CHOICES = {"1", "2", "3", "4", "5", "6"}


def _extract_config_defaults() -> tuple[str, str]:
    """Read LOGIN_ID and LOGIN_PASSWORD from config.py safely via AST."""
    if not CONFIG_FILE.exists():
        return "", ""
    try:
        tree = ast.parse(CONFIG_FILE.read_text(encoding="utf-8", errors="ignore"))
        values: dict[str, str] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                if isinstance(node.value.value, str):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id in {"LOGIN_ID", "LOGIN_PASSWORD"}:
                            values[target.id] = node.value.value
        return values.get("LOGIN_ID", ""), values.get("LOGIN_PASSWORD", "")
    except Exception:
        return "", ""


def _extract_groq_key_default() -> str:
    """Read default Groq API key from apicall.py safely via AST."""
    if not APICALL_FILE.exists():
        return ""
    try:
        tree = ast.parse(APICALL_FILE.read_text(encoding="utf-8", errors="ignore"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                if isinstance(node.value.value, str):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id == "_DEFAULT_API_KEY":
                            return node.value.value
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func_name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else node.func.attr
                    if isinstance(node.func, ast.Attribute)
                    else ""
                )
                if func_name == "Groq":
                    for kw in node.keywords:
                        if kw.arg == "api_key" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            return kw.value.value
    except Exception:
        pass
    return ""


def load_settings() -> dict[str, str]:
    """Load frontend settings, falling back to config.py and apicall.py defaults."""
    default_id, default_pw = _extract_config_defaults()
    default_key = _extract_groq_key_default()

    settings: dict[str, str] = {
        "login_id": default_id,
        "login_password": default_pw,
        "groq_api_key": default_key,
        "groq_model": "auto",
        "browser": "auto",
        "level_choice": "1",
        "language_choice": "1",
    }

    if SETTINGS_FILE.exists():
        try:
            stored = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                for key in ("login_id", "login_password", "groq_api_key", "groq_model", "browser", "level_choice", "language_choice"):
                    val = stored.get(key)
                    if isinstance(val, str) and val.strip():
                        settings[key] = val.strip() if key != "login_password" else val
        except Exception:
            pass

    if settings["level_choice"] not in VALID_LEVEL_CHOICES:
        settings["level_choice"] = "1"
    if settings["language_choice"] not in VALID_LANGUAGE_CHOICES:
        settings["language_choice"] = "1"
    if settings["browser"].lower() not in BROWSER_CHOICES:
        settings["browser"] = "auto"
    else:
        settings["browser"] = settings["browser"].lower()
    if not settings["groq_model"]:
        settings["groq_model"] = "auto"

    return settings


def save_settings(settings: dict[str, str]) -> None:
    """Persist user preferences to frontend_settings.json."""
    level = settings.get("level_choice", "1").strip()
    if level not in VALID_LEVEL_CHOICES:
        level = "1"
    lang = settings.get("language_choice", "1").strip()
    if lang not in VALID_LANGUAGE_CHOICES:
        lang = "1"
    browser = settings.get("browser", "auto").strip().lower()
    if browser not in BROWSER_CHOICES:
        browser = "auto"
    model = settings.get("groq_model", "auto").strip() or "auto"
    payload = {
        "login_id": settings.get("login_id", "").strip(),
        "login_password": settings.get("login_password", ""),
        "groq_api_key": settings.get("groq_api_key", "").strip(),
        "groq_model": model,
        "browser": browser,
        "level_choice": level,
        "language_choice": lang,
    }
    SETTINGS_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _emit_ui_status(text: str) -> None:
    single_line = " ".join(str(text).split())
    print(f"[UI_STATUS] {single_line}", flush=True)


def _emit_ui_stats(solved: int, retried: int) -> None:
    print(f"[UI_STATS] {json.dumps({'solved': solved, 'retried': retried})}", flush=True)


def _emit_ui_options(step_index: int, options: list[dict]) -> None:
    print(
        f"[UI_OPTIONS] {json.dumps({'step': step_index, 'options': options})}",
        flush=True,
    )


def _emit_ui_progress(payload: dict[str, Any]) -> None:
    print(f"[UI_PROGRESS] {json.dumps(payload)}", flush=True)


def _norm_lang(language: str) -> str:
    low = (language or "").strip().lower()
    if "python" in low:
        return "python"
    if "java" in low:
        return "java"
    if "c++" in low or "cpp" in low:
        return "cpp"
    if "sql" in low:
        return "sql"
    if low == "c" or "data structures in c" in low or low.startswith("c "):
        return "c"
    return low or "default"


def _topic_key(language: str, topic: str) -> str:
    return f"topic::{_norm_lang(language)}::{topic.strip().lower()}"


def _part_key(language: str, topic: str, part: str) -> str:
    return f"part::{_norm_lang(language)}::{topic.strip().lower()}::{part.strip().lower()}"


def load_progress() -> dict[str, Any]:
    """Load persistent topic/part progress and log history from bot_progress.json."""
    if not PROGRESS_FILE.exists():
        return {"items": {}, "history": []}
    try:
        data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            items = data.get("items")
            history = data.get("history")
            return {
                "items": items if isinstance(items, dict) else {},
                "history": history if isinstance(history, list) else [],
            }
    except Exception:
        pass
    return {"items": {}, "history": []}


def save_progress(data: dict[str, Any]) -> None:
    """Write local topic/part completion progress to bot_progress.json."""
    PROGRESS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def record_progress_event(payload: dict[str, Any]) -> str | None:
    """Update bot_progress.json from a worker progress event; return optional log notice."""
    event = payload.get("event")
    language = str(payload.get("language", ""))
    topic = str(payload.get("topic", "")).strip()
    part = str(payload.get("part", "")).strip()
    topic_parts = [str(p).strip() for p in payload.get("topic_parts", []) if str(p).strip()]
    now = datetime.now().isoformat(timespec="seconds")

    data = load_progress()
    items = data["items"]
    history = data["history"]
    notice: str | None = None

    if event in ("select_part", "problem_solved") and topic:
        t_key = _topic_key(language, topic)
        t_entry = items.setdefault(
            t_key,
            {"title": topic, "language": language, "solved": 0, "completed": False, "in_progress": True},
        )
        t_entry["in_progress"] = True
        if event == "problem_solved":
            t_entry["solved"] = int(t_entry.get("solved", 0)) + 1
        t_entry["updated_at"] = now

        if part:
            p_key = _part_key(language, topic, part)
            p_entry = items.setdefault(
                p_key,
                {"title": part, "topic": topic, "language": language, "solved": 0, "completed": False, "in_progress": True},
            )
            p_entry["in_progress"] = True
            if event == "problem_solved":
                p_entry["solved"] = int(p_entry.get("solved", 0)) + 1
            p_entry["updated_at"] = now

    elif event == "part_completed" and topic and part:
        p_key = _part_key(language, topic, part)
        p_entry = items.setdefault(p_key, {"title": part, "topic": topic, "language": language, "solved": 0, "completed": False})
        p_entry["completed"] = True
        p_entry["solved"] = max(int(p_entry.get("solved", 0)), int(payload.get("solved", 0)))
        p_entry["updated_at"] = now
        notice = f"✓ Completed: {part}"

        t_key = _topic_key(language, topic)
        t_entry = items.setdefault(t_key, {"title": topic, "language": language, "solved": 0, "completed": False})
        t_entry["updated_at"] = now
        if topic_parts:
            all_done = all(items.get(_part_key(language, topic, p), {}).get("completed", False) for p in topic_parts)
            if all_done:
                t_entry["completed"] = True
                notice = f"✓ Completed topic: {topic}"

        history.append(
            {
                "timestamp": now,
                "language": language,
                "topic": topic,
                "part": part,
                "solved": p_entry["solved"],
                "event": "completed",
            }
        )
        data["history"] = history[-200:]

    save_progress(data)
    return notice


def annotate_options(
    step_index: int,
    options: list[dict],
    language: str,
    current_topic: str = "",
) -> list[dict]:
    """Attach local + page completion (`completed`, `in_progress`, `solved`) for Topics & Parts."""
    data = load_progress()
    items = data["items"]
    dirty = False
    enriched: list[dict] = []

    for opt in options:
        item = dict(opt)
        title = str(item.get("title", "")).strip()
        page_done = bool(item.get("page_completed", False))

        if step_index == 2 and title:
            key = _topic_key(language, title)
            entry = items.get(key, {})
            completed = bool(entry.get("completed", False))
            solved = int(entry.get("solved", 0))
            in_progress = (not completed) and (solved > 0 or bool(entry.get("in_progress", False)))
        elif step_index == 3 and title:
            key = _part_key(language, current_topic, title)
            entry = items.get(key, {})
            completed = page_done or bool(entry.get("completed", False))
            solved = int(entry.get("solved", 0))
            in_progress = (not completed) and (solved > 0 or bool(entry.get("in_progress", False)))
            if page_done and not entry.get("completed", False) and current_topic:
                items[key] = {
                    "title": title,
                    "topic": current_topic,
                    "language": language,
                    "solved": solved,
                    "completed": True,
                    "in_progress": False,
                    "updated_at": datetime.now().isoformat(timespec="seconds"),
                }
                dirty = True
        else:
            completed = page_done
            in_progress = False
            solved = 0

        item["completed"] = completed
        item["in_progress"] = in_progress
        item["solved"] = solved
        enriched.append(item)

    if dirty:
        save_progress(data)
    return enriched


def toggle_option_completed(
    step_index: int,
    title: str,
    language: str,
    current_topic: str = "",
) -> bool:
    """Toggle manual completion checkmark for a topic or part in bot_progress.json."""
    data = load_progress()
    items = data["items"]
    key = (
        _topic_key(language, title)
        if step_index == 2
        else _part_key(language, current_topic, title)
    )
    entry = items.setdefault(
        key,
        {"title": title, "language": language, "solved": 0, "completed": False},
    )
    if step_index == 3 and current_topic:
        entry["topic"] = current_topic
    new_state = not bool(entry.get("completed", False))
    entry["completed"] = new_state
    entry["updated_at"] = datetime.now().isoformat(timespec="seconds")
    save_progress(data)
    return new_state


def run_worker() -> None:
    """Worker entrypoint running UCL directly with queue/callback IPC over stdin/stdout."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
    os.environ.setdefault("NVIDIA_VISIBLE_DEVICES", "")
    os.environ.setdefault("PYTHONWARNINGS", "ignore")

    import logging
    import warnings

    warnings.filterwarnings("ignore")
    for logger_name in ("easyocr", "easyocr.easyocr"):
        logging.getLogger(logger_name).setLevel(logging.ERROR)

    os.chdir(str(PROJECT_DIR))
    if str(BUNDLE_DIR) not in sys.path:
        sys.path.insert(0, str(BUNDLE_DIR))

    import config
    import apicall
    from apicall import InvalidGroqKeyError
    from login import LoginFailedError

    login_id = os.environ.get("BOT_LOGIN_ID", "").strip()
    login_pw = os.environ.get("BOT_LOGIN_PASSWORD", "")
    groq_key = os.environ.get("BOT_GROQ_API_KEY", "").strip()
    groq_model = os.environ.get("BOT_GROQ_MODEL", "auto").strip()
    browser = os.environ.get("BOT_BROWSER", "auto").strip().lower()
    language_choice = os.environ.get("BOT_LANGUAGE_CHOICE", "manual").strip()

    if login_id:
        config.LOGIN_ID = login_id
    if login_pw:
        config.LOGIN_PASSWORD = login_pw

    nav_queue: queue.Queue[Any] = queue.Queue()
    stop_event = threading.Event()
    pause_event = threading.Event()
    skip_event = threading.Event()
    controller_holder: dict[str, Any] = {"ucl": None}

    def _iter_stdin_lines():
        if sys.stdin is None:
            return
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                import msvcrt

                handle = msvcrt.get_osfhandle(sys.stdin.fileno())
                if ctypes.windll.kernel32.GetFileType(handle) == 3:  # FILE_TYPE_PIPE
                    avail = wintypes.DWORD(0)
                    while not stop_event.is_set():
                        ok = ctypes.windll.kernel32.PeekNamedPipe(
                            handle, None, 0, None, ctypes.byref(avail), None
                        )
                        if not ok:
                            break
                        if avail.value > 0:
                            line = sys.stdin.readline()
                            if not line:
                                break
                            yield line
                        else:
                            stop_event.wait(0.05)
                    return
            except Exception:
                pass
        for line in sys.stdin:
            yield line

    def _stdin_command_loop() -> None:
        if sys.stdin is None:
            return
        try:
            for raw_line in _iter_stdin_lines():
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                cmd = msg.get("cmd")
                ucl_obj = controller_holder.get("ucl")
                if cmd == "nav_index":
                    try:
                        idx = int(msg.get("index"))
                        if idx >= 0:
                            nav_queue.put(idx)
                    except (TypeError, ValueError):
                        pass
                elif cmd == "nav":
                    key = str(msg.get("key", "")).strip().lower()
                    if key in VALID_NAV_KEYS:
                        nav_queue.put(key)
                elif cmd == "pause":
                    if ucl_obj is not None:
                        ucl_obj.request_pause()
                    else:
                        pause_event.set()
                elif cmd == "resume":
                    if ucl_obj is not None:
                        ucl_obj.request_resume()
                    else:
                        pause_event.clear()
                elif cmd == "skip":
                    if ucl_obj is not None:
                        ucl_obj.request_skip()
                    else:
                        skip_event.set()
                elif cmd == "stop":
                    stop_event.set()
                    pause_event.clear()
                    if ucl_obj is not None:
                        ucl_obj.request_stop()
                    break
        except Exception:
            pass

    _emit_ui_status("Opening browser...")
    print("[ZeroRack by GK-Builds] Preparing browser & verifying Groq key...", flush=True)
    exit_code = 0
    try:
        apicall.configure_client(api_key=groq_key or None, model_name=groq_model or "auto")
        groq_error_holder: list[BaseException] = []

        def _check_groq_key() -> None:
            try:
                apicall.get_best_model(force_refresh=True)
            except InvalidGroqKeyError as exc:
                groq_error_holder.append(exc)
            except Exception as precheck_exc:
                if apicall.is_invalid_groq_key_error(precheck_exc):
                    groq_error_holder.append(
                        InvalidGroqKeyError(
                            "Groq rejected your API key (401 Invalid API Key). Update it in the Account tab."
                        )
                    )
                else:
                    print(f"⚠️ Groq pre-check skipped ({precheck_exc}); continuing...", flush=True)

        groq_thread = threading.Thread(target=_check_groq_key, daemon=True)
        groq_thread.start()

        from test_main import UCL

        groq_thread.join()
        if groq_error_holder:
            raise groq_error_holder[0]

        print("[ZeroRack by GK-Builds] Launching browser...", flush=True)
        threading.Thread(target=_stdin_command_loop, daemon=True).start()

        ucl = UCL(
            nav_queue=nav_queue,
            status_callback=_emit_ui_status,
            options_callback=_emit_ui_options,
            stats_callback=_emit_ui_stats,
            progress_callback=_emit_ui_progress,
            auto_language=language_choice if language_choice != "manual" else None,
            headless_overlays=True,
            stop_event=stop_event,
            pause_event=pause_event,
            skip_event=skip_event,
            browser=browser,
        )
        controller_holder["ucl"] = ucl
        ucl.main_program()
    except LoginFailedError as exc:
        print(f"❌ {exc}", flush=True)
        _emit_ui_status("Invalid SkillRack Login")
        exit_code = 2
    except InvalidGroqKeyError as exc:
        print(f"❌ {exc}", flush=True)
        _emit_ui_status("Invalid Groq API Key")
        exit_code = 3
    except Exception as exc:
        if apicall.is_invalid_groq_key_error(exc):
            print(f"❌ {exc}", flush=True)
            _emit_ui_status("Invalid Groq API Key")
            exit_code = 3
        else:
            import traceback

            traceback.print_exc()
            _emit_ui_status("Worker Error — Check Log")
            exit_code = 1
    finally:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                try:
                    stream.flush()
                except Exception:
                    pass
        os._exit(exit_code)


def _resolve_worker_command() -> list[str]:
    """Return command vector for launching the worker in source or frozen .exe mode."""
    if IS_FROZEN:
        return [sys.executable, "--worker"]
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        console_exe = exe.with_name("python.exe")
        if console_exe.exists():
            return [str(console_exe), "-u", str(Path(__file__).resolve()), "--worker"]
    return [str(exe), "-u", str(Path(__file__).resolve()), "--worker"]


_NOISE_PATTERNS = (
    "neither cuda nor mps",
    "using cpu. note:",
    "torch.quantize_per_tensor",
    "w_ih = torch.quantize_per_tensor",
    "quantizer.cpp",
)


def _is_noisy_ml_log(line: str) -> bool:
    low = line.lower()
    return any(tok in low for tok in _NOISE_PATTERNS)


class BotProcessManager:
    """Manages the bot worker subprocess and direct stdin/stdout IPC."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._reader_thread: threading.Thread | None = None
        self.event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.solved_count = 0
        self.retried_count = 0
        self.current_language = ""
        self.current_topic = ""
        self._stop_requested = False

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(
        self,
        login_id: str,
        login_password: str,
        groq_api_key: str,
        language_choice: str = "1",
        groq_model: str = "auto",
        browser: str = "auto",
        level_choice: str = "1",
    ) -> None:
        if self.is_running:
            return

        self.solved_count = 0
        self.retried_count = 0
        self.current_language = dict(LANGUAGE_OPTIONS).get(language_choice, "")
        self.current_topic = ""
        self._stop_requested = False

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["BOT_LOGIN_ID"] = login_id
        env["BOT_LOGIN_PASSWORD"] = login_password
        env["BOT_GROQ_API_KEY"] = groq_api_key
        env["BOT_GROQ_MODEL"] = groq_model or "auto"
        env["BOT_BROWSER"] = browser or "auto"
        env["BOT_LEVEL_CHOICE"] = level_choice if level_choice in VALID_LEVEL_CHOICES else "1"
        env["BOT_LANGUAGE_CHOICE"] = language_choice
        env["CUDA_VISIBLE_DEVICES"] = ""
        env["NVIDIA_VISIBLE_DEVICES"] = ""
        env["PYTHONWARNINGS"] = "ignore"

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            _resolve_worker_command(),
            cwd=str(PROJECT_DIR),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creation_flags,
        )

        self._reader_thread = threading.Thread(target=self._read_output, daemon=True)
        self._reader_thread.start()

    def _send_command(self, payload: dict[str, Any]) -> bool:
        proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return False
        try:
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
            return True
        except Exception:
            return False

    def _read_output(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return

        try:
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                if not line:
                    continue

                if line.startswith("[UI_STATUS] "):
                    status_msg = line[len("[UI_STATUS] "):].strip()
                    self.event_queue.put(("status", status_msg))
                    self.event_queue.put(("log", f"[Status] {status_msg}"))
                    continue

                if line.startswith("[UI_STATS] "):
                    try:
                        data = json.loads(line[len("[UI_STATS] "):])
                        solved = int(data.get("solved", self.solved_count))
                        retried = int(data.get("retried", self.retried_count))
                        if solved > self.solved_count:
                            self.event_queue.put(("status", "Problem Solved!"))
                        self.solved_count = solved
                        self.retried_count = retried
                        self.event_queue.put(("stats", (solved, retried)))
                    except Exception:
                        pass
                    continue

                if line.startswith("[UI_PROGRESS] "):
                    try:
                        payload = json.loads(line[len("[UI_PROGRESS] "):])
                        if payload.get("language"):
                            self.current_language = str(payload["language"])
                        if payload.get("topic"):
                            self.current_topic = str(payload["topic"])
                        notice = record_progress_event(payload)
                        if notice:
                            self.event_queue.put(("log", f"[Progress] {notice}"))
                            self.event_queue.put(("status", notice))
                    except Exception:
                        pass
                    continue

                if line.startswith("[UI_OPTIONS] "):
                    try:
                        data = json.loads(line[len("[UI_OPTIONS] "):])
                        step = int(data.get("step", 0))
                        opts = annotate_options(
                            step,
                            data.get("options", []),
                            self.current_language,
                            self.current_topic,
                        )
                        self.event_queue.put(("options", (step, opts)))
                    except Exception:
                        pass
                    continue

                if _is_noisy_ml_log(line):
                    continue

                self.event_queue.put(("log", line))
                self._infer_status_from_log(line)
        except Exception as exc:
            self.event_queue.put(("log", f"[Bridge] Output reader error: {exc}"))
        finally:
            returncode = proc.wait()
            self.event_queue.put(("stopped", (returncode, self._stop_requested)))

    def _infer_status_from_log(self, line: str) -> None:
        """Derive concise Mini Bar status updates from backend log lines."""
        if "Launched " in line and "WebDriver" in line:
            self.event_queue.put(("browser_ready", line))
            self.event_queue.put(("status", "Opening SkillRack..."))
        elif "Logged in successfully" in line:
            self.event_queue.put(("status", "Logged In"))
        elif "Navigated to Language" in line:
            self.event_queue.put(("status", "Pick option (1-9)"))
        elif "Captcha" in line and ("Solved" in line or "solved" in line or "Proceed" in line):
            self.event_queue.put(("status", "Captcha Solved"))
        elif "Groq Ace Solution" in line:
            m = re.search(r"Attempt\s+(\d+/3)", line)
            if m:
                self.event_queue.put(("status", f"Typing Attempt {m.group(1)}"))
        elif "Clicking Run button" in line:
            self.event_queue.put(("status", "Running Code..."))
        elif "retrying" in line.lower():
            m = re.search(r"Attempt\s+(\d+/3)", line)
            self.event_queue.put(("status", f"Retrying {m.group(1)}" if m else "Retrying..."))
        elif "Restarting" in line:
            self.event_queue.put(("status", "Restarting Loop..."))

    def pause(self) -> None:
        self._send_command({"cmd": "pause"})

    def resume(self) -> None:
        self._send_command({"cmd": "resume"})

    def skip(self) -> None:
        self._send_command({"cmd": "skip"})

    def stop(self) -> None:
        self._stop_requested = True
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        self._send_command({"cmd": "stop"})
        try:
            proc.wait(timeout=2.5)
        except Exception:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def send_nav_index(self, zero_based_index: int) -> None:
        """Send an exact 0-based card index directly to UCL's nav_queue."""
        if zero_based_index >= 0:
            self._send_command({"cmd": "nav_index", "index": int(zero_based_index)})

    def send_nav_key(self, key_char: str) -> None:
        """Send a navigation key ('1'-'9' or 'a'-'g') directly to UCL's nav_queue."""
        key = str(key_char).strip().lower()
        if key in VALID_NAV_KEYS:
            self._send_command({"cmd": "nav", "key": key})


if __name__ == "__main__":
    if "--worker" in sys.argv:
        run_worker()
