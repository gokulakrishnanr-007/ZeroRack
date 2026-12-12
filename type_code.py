"""Ace editor typing, surgical placeholder replacement, and runtime control helpers."""

from __future__ import annotations

import difflib
import random
import re
import threading
import time

from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

_runtime_pause_event: threading.Event | None = None
_runtime_stop_event: threading.Event | None = None
_runtime_skip_event: threading.Event | None = None

_VISIBLE_ACE_EDITOR_JS = """
let eds = Array.from(document.querySelectorAll('.ace_editor'));
let el = eds.find(e => e.offsetParent !== null) || eds[0];
let ed = (el && el.env && el.env.editor) ? el.env.editor : (window.ace && el ? ace.edit(el) : null);
"""

_PLACEHOLDER_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<comment>"
    r"(?://|#)\s*(?:write\s+|type\s+|enter\s+|add\s+|put\s+|insert\s+)?(?:your\s+)?code\s+(?:goes\s+)?here\b.*"
    r"|/\*\s*(?:write\s+|type\s+|enter\s+|add\s+|put\s+|insert\s+)?(?:your\s+)?code\s+(?:goes\s+)?here\b.*?\*/"
    r"|(?://|#)\s*todo\b.*"
    r")$",
    re.IGNORECASE | re.MULTILINE,
)


class RuntimeControlInterrupted(Exception):
    """Raised when typing/solving is interrupted by Stop or Skip."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def set_runtime_controls(
    pause_event: threading.Event | None,
    stop_event: threading.Event | None,
    skip_event: threading.Event | None,
) -> None:
    """Register shared pause/stop/skip events for responsive mid-typing control."""
    global _runtime_pause_event, _runtime_stop_event, _runtime_skip_event
    _runtime_pause_event = pause_event
    _runtime_stop_event = stop_event
    _runtime_skip_event = skip_event


def check_runtime_controls() -> None:
    """Block while paused and raise immediately if stop or skip is requested."""
    if _runtime_stop_event is not None and _runtime_stop_event.is_set():
        raise RuntimeControlInterrupted("stop")
    if _runtime_skip_event is not None and _runtime_skip_event.is_set():
        raise RuntimeControlInterrupted("skip")
    while _runtime_pause_event is not None and _runtime_pause_event.is_set():
        if _runtime_stop_event is not None and _runtime_stop_event.is_set():
            raise RuntimeControlInterrupted("stop")
        if _runtime_skip_event is not None and _runtime_skip_event.is_set():
            raise RuntimeControlInterrupted("skip")
        time.sleep(0.1)


def interruptible_sleep(seconds: float, chunk: float = 0.25) -> None:
    """Sleep in short increments while honoring pause, skip, and stop signals."""
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        check_runtime_controls()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(chunk, remaining))


def has_visible_proceed(driver) -> bool:
    """Return True if a SkillRack Proceed button is currently visible on page."""
    try:
        proceed = driver.find_elements(By.XPATH, "//button[contains(.,'Proceed')]")
        return any(btn.is_displayed() for btn in proceed)
    except Exception:
        return False


def clear_visible_ace(driver) -> None:
    """Clear the visible Ace editor buffer via its JS API when available."""
    try:
        driver.execute_script(
            _VISIBLE_ACE_EDITOR_JS + "if (ed) { ed.setValue(''); }"
        )
    except Exception:
        pass


def wait_for_execution_result(driver, timeout: float = 22.0) -> None:
    """Poll until SkillRack finishes evaluating the submitted code (Proceed or feedback)."""
    interruptible_sleep(1.5)
    start = time.monotonic()
    deadline = start + max(3.0, timeout)

    while time.monotonic() < deadline:
        if has_visible_proceed(driver):
            return
        try:
            state = driver.execute_script(
                """
                let body = (document.body && document.body.innerText) ? document.body.innerText.toLowerCase() : '';
                let err = document.getElementById('errormsg_content');
                let hasErrBanner = !!(err && err.innerText && err.innerText.trim());
                let waitVisible = body.includes('please wait while we run');
                let hasFeedback = hasErrBanner
                    || body.includes('code did not pass')
                    || body.includes('expected output')
                    || body.includes('your program output')
                    || body.includes('your output')
                    || body.includes('compilation error')
                    || body.includes('runtime error')
                    || body.includes('time limit');
                return { waiting: waitVisible, done: hasFeedback };
                """
            )
            if isinstance(state, dict):
                if state.get("done") and not state.get("waiting"):
                    interruptible_sleep(0.25)
                    return
                if not state.get("waiting") and (time.monotonic() - start) >= 5.0:
                    return
        except Exception:
            if (time.monotonic() - start) >= 7.0:
                return
        interruptible_sleep(0.45)


def _find_visible_run_button(driver, run_button_id: str):
    """Return the first displayed & enabled Run button matching ID or label."""
    locators = []
    if run_button_id:
        locators.append((By.ID, run_button_id))
    locators.append((By.XPATH, "//button[contains(.,'Run')]"))
    for by, sel in locators:
        try:
            for btn in driver.find_elements(by, sel):
                if btn.is_displayed() and btn.is_enabled():
                    return btn
        except Exception:
            continue
    return None


def clicking_run_btn_once(driver, run_button_id: str) -> bool:
    """Scroll to and click the Run button once, then wait for evaluation to finish."""
    print("🔁 Clicking Run button ")
    try:
        run_button = None
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            check_runtime_controls()
            run_button = _find_visible_run_button(driver, run_button_id)
            if run_button is not None:
                break
            interruptible_sleep(0.25)

        if run_button is None:
            print("❌ Failed to click Run button one time: Run button not found or not clickable.")
            return False

        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", run_button)
        interruptible_sleep(0.2)
        try:
            run_button.click()
        except Exception:
            driver.execute_script("arguments[0].click();", run_button)
        print("🚀 Run button clicked successfully one time.")
        wait_for_execution_result(driver)
        return True
    except RuntimeControlInterrupted:
        raise
    except Exception as exc:
        print(f"❌ Failed to click Run button one time: {exc}")
        return False


def select_until_end(driver) -> None:
    """Select from cursor to end of Ace editor and delete auto-generated trailing braces."""
    actions = ActionChains(driver)
    actions.key_down(Keys.CONTROL).key_down(Keys.SHIFT).send_keys(Keys.END).key_up(
        Keys.SHIFT
    ).key_up(Keys.CONTROL).perform()
    time.sleep(0.08)
    actions.send_keys(Keys.DELETE).perform()
    print("♻️ The auto-created braces and brackets generated by the editor are cleared.")


def auto_type_extracted_code(clean_code: str, driver, preserve_indent: bool = False) -> None:
    """Focus the Ace editor, clear existing text, and human-type the given code."""
    behaviours_disabled = False
    try:
        print("📝 Typing extracted code into editor...")
        editor = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CLASS_NAME, "ace_editor"))
        )
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", editor)
        time.sleep(1)

        actions = ActionChains(driver)
        actions.move_to_element(editor).click().perform()
        time.sleep(1)

        if preserve_indent:
            try:
                driver.execute_script(_VISIBLE_ACE_EDITOR_JS + "if (ed) ed.setBehavioursEnabled(false);")
                behaviours_disabled = True
            except Exception:
                pass

        actions.key_down(Keys.CONTROL).send_keys("a").key_up(Keys.CONTROL).perform()
        time.sleep(0.2)
        actions.send_keys(Keys.DELETE).perform()
        time.sleep(0.5)

        human_typing(
            driver,
            clean_code,
            actions,
            trim_trailing=not preserve_indent,
            preserve_indent=preserve_indent,
        )
        print("✅ Extracted code typed successfully.")
    except WebDriverException as exc:
        print(f"❌ Error detected while typing: {exc}")
    finally:
        if behaviours_disabled:
            try:
                driver.execute_script(_VISIBLE_ACE_EDITOR_JS + "if (ed) ed.setBehavioursEnabled(true);")
            except Exception:
                pass


def read_ace_raw_value(driver) -> str:
    """Return raw normalized text directly from the visible Ace editor buffer."""
    try:
        raw = (
            driver.execute_script(
                _VISIBLE_ACE_EDITOR_JS + "return ed ? ed.getValue() : '';"
            )
            or ""
        )
    except Exception:
        raw = ""
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def read_ace_value(driver) -> str:
    """Return full normalized text from the visible Ace editor."""
    starter = read_ace_raw_value(driver)

    if not starter.strip():
        ed = driver.find_elements(By.CLASS_NAME, "ace_content")
        visible = next((e for e in ed if e.is_displayed()), ed[0] if ed else None)
        starter = (visible.text.strip() if visible else "").replace("\r\n", "\n").replace("\r", "\n")

    return "" if "hello world" in starter.lower() else starter.strip("\n")


def find_single_placeholder(starter: str) -> dict | None:
    """Locate a unique '// your code here' placeholder line and its Ace coordinates."""
    if not starter or not starter.strip():
        return None
    normalized = starter.replace("\r\n", "\n").replace("\r", "\n")
    matches = list(_PLACEHOLDER_RE.finditer(normalized))
    if len(matches) != 1:
        return None

    m = matches[0]
    start_idx = m.start("comment")
    end_idx = m.end("comment")
    row = normalized[:start_idx].count("\n")
    line_start = normalized.rfind("\n", 0, start_idx) + 1
    return {
        "row": row,
        "start_col": start_idx - line_start,
        "end_col": end_idx - line_start,
        "start_idx": start_idx,
        "end_idx": end_idx,
        "starter": normalized,
        "comment": m.group("comment").strip(),
    }


def extract_placeholder_body(
    starter: str, placeholder: dict, full_code: str, preserve_indent: bool = False
) -> str | None:
    """Extract only the middle lines from full_code when prefix/suffix match starter."""
    prefix = placeholder["starter"][: placeholder["start_idx"]]
    suffix = placeholder["starter"][placeholder["end_idx"] :]

    prefix_compact = "".join(prefix.split())
    suffix_compact = "".join(suffix.split())

    code_lines = [ln for ln in full_code.replace("\r\n", "\n").splitlines() if ln.strip()]
    if not code_lines:
        return None

    # Allow starter `import java.util.*;` to satisfy `import java.util.<Class>;` in full_code
    prefix_lines = [ln for ln in prefix.splitlines() if ln.strip()]
    if any(ln.strip() == "import java.util.*;" for ln in prefix_lines):
        normalized_prefix = [
            re.sub(r"import\s+java\.util\.\*;", "", ln) for ln in prefix_lines
        ]
        prefix_compact = "".join("".join(ln.split()) for ln in normalized_prefix)
        filtered_code_lines = [
            ln
            for ln in code_lines
            if not re.match(r"^\s*import\s+java\.util\.\w+\s*;\s*$", ln)
            and ln.strip() != "import java.util.*;"
        ]
        if filtered_code_lines:
            code_lines = filtered_code_lines

    line_compacts = ["".join(ln.split()) for ln in code_lines]
    acc = ""
    start_line = None
    if not prefix_compact:
        start_line = 0
    else:
        for idx, lc in enumerate(line_compacts):
            acc += lc
            if acc == prefix_compact:
                start_line = idx + 1
                break
            if not prefix_compact.startswith(acc):
                return None

    if start_line is None:
        return None

    acc_end = ""
    end_line = None
    if not suffix_compact:
        end_line = len(code_lines)
    else:
        for idx in range(len(line_compacts) - 1, start_line - 1, -1):
            acc_end = line_compacts[idx] + acc_end
            if acc_end == suffix_compact:
                end_line = idx
                break
            if not suffix_compact.endswith(acc_end):
                return None

    if end_line is None or end_line <= start_line:
        return None

    body_lines = code_lines[start_line:end_line]
    if preserve_indent:
        first_raw = body_lines[0].expandtabs(4).rstrip()
        rest = [ln.expandtabs(4).rstrip() for ln in body_lines[1:]]
        return "\n".join([first_raw.lstrip()] + rest)
    return "\n".join(line.lstrip() for line in body_lines)


def _split_indent(line: str) -> tuple[str, str]:
    stripped = line.lstrip(" \t")
    indent = line[: len(line) - len(stripped)]
    return indent, stripped.rstrip()


def _line_span_edit(old_line: str, new_text: str, raw_indent: bool = False) -> tuple[int, int, str]:
    """Compute minimal character span (c1, c2, insert_text) inside a single line."""
    if raw_indent:
        old_trim = old_line.expandtabs(4).rstrip()
        new_trim = new_text.expandtabs(4).rstrip()
        indent_len = 0
    else:
        indent, old_trim = _split_indent(old_line)
        new_trim = new_text.strip()
        indent_len = len(indent)

    if old_trim == new_trim:
        return 0, 0, ""

    p = 0
    limit = min(len(old_trim), len(new_trim))
    while p < limit and old_trim[p] == new_trim[p]:
        p += 1

    rem_old = old_trim[p:]
    rem_new = new_trim[p:]
    s = 0
    s_limit = min(len(rem_old), len(rem_new))
    while s < s_limit and rem_old[len(rem_old) - 1 - s] == rem_new[len(rem_new) - 1 - s]:
        s += 1

    c1 = indent_len + p
    c2 = indent_len + len(old_trim) - s
    insert_text = rem_new[: len(rem_new) - s]
    return c1, c2, insert_text


def compute_ace_diff_ops(
    old_text: str, new_text: str, preserve_indent: bool = False
) -> list[dict] | None:
    """Compute bottom-to-top surgical Ace range operations, or None if full replace is safer."""
    norm_old = old_text.replace("\r\n", "\n").replace("\r", "\n")
    norm_new = new_text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not norm_old.strip() or not norm_new.strip() or "hello world" in norm_old.lower():
        return None

    old_lines = norm_old.split("\n")
    while len(old_lines) > 1 and not old_lines[-1].strip():
        old_lines.pop()
    new_lines = norm_new.split("\n")

    norm_line = (lambda ln: ln.expandtabs(4).rstrip()) if preserve_indent else (lambda ln: ln.strip())
    old_key = [norm_line(ln) for ln in old_lines]
    new_key = [norm_line(ln) for ln in new_lines]

    opcodes = difflib.SequenceMatcher(None, old_key, new_key, autojunk=False).get_opcodes()
    changed = [op for op in opcodes if op[0] != "equal"]
    if not changed:
        return []

    equal_nonempty = sum(
        1 for tag, i1, i2, _j1, _j2 in opcodes if tag == "equal" for k in range(i1, i2) if old_key[k]
    )
    total_old_nonempty = max(1, sum(1 for k in old_key if k))
    if equal_nonempty < 2 or (equal_nonempty / total_old_nonempty) < 0.45:
        return None

    fmt_line = (lambda ln: ln.expandtabs(4).rstrip()) if preserve_indent else (lambda ln: ln.lstrip())
    ops: list[dict] = []
    for tag, i1, i2, j1, j2 in reversed(changed):
        if tag == "replace" and (i2 - i1) == (j2 - j1):
            for offset in range((i2 - i1) - 1, -1, -1):
                row = i1 + offset
                c1, c2, ins = _line_span_edit(old_lines[row], new_key[j1 + offset], raw_indent=preserve_indent)
                if c1 != c2 or ins:
                    ops.append({"r1": row, "c1": c1, "r2": row, "c2": c2, "text": ins})
        elif tag == "replace":
            if preserve_indent:
                c1 = 0
            else:
                indent, _ = _split_indent(old_lines[i1])
                c1 = len(indent) if old_key[i1] else 0
            block = "\n".join(fmt_line(ln) for ln in new_lines[j1:j2])
            ops.append({"r1": i1, "c1": c1, "r2": i2 - 1, "c2": len(old_lines[i2 - 1]), "text": block})
        elif tag == "delete":
            if i1 > 0:
                ops.append(
                    {"r1": i1 - 1, "c1": len(old_lines[i1 - 1]), "r2": i2 - 1, "c2": len(old_lines[i2 - 1]), "text": ""}
                )
            elif i2 < len(old_lines):
                ops.append({"r1": 0, "c1": 0, "r2": i2, "c2": 0, "text": ""})
            else:
                return None
        elif tag == "insert":
            block = "\n".join(fmt_line(ln) for ln in new_lines[j1:j2])
            if i1 > 0:
                ops.append(
                    {"r1": i1 - 1, "c1": len(old_lines[i1 - 1]), "r2": i1 - 1, "c2": len(old_lines[i1 - 1]), "text": "\n" + block}
                )
            else:
                ops.append({"r1": 0, "c1": 0, "r2": 0, "c2": 0, "text": block + "\n"})

    return ops


def _apply_ace_ops(
    driver,
    ops: list[dict],
    require_nonempty_selection: bool = False,
    preserve_indent: bool = False,
) -> bool:
    """Apply normalized range edit operations sequentially inside the visible Ace editor."""
    behaviours_disabled = False
    try:
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CLASS_NAME, "ace_editor"))
        )
        editors = driver.find_elements(By.CLASS_NAME, "ace_editor")
        editor = next((e for e in editors if e.is_displayed()), editors[0])
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", editor)
        time.sleep(0.4)

        actions = ActionChains(driver)
        actions.move_to_element(editor).click().perform()
        time.sleep(0.25)

        driver.execute_script(_VISIBLE_ACE_EDITOR_JS + "if (ed) ed.setBehavioursEnabled(false);")
        behaviours_disabled = True

        for op in ops:
            check_runtime_controls()
            r1, c1, r2, c2 = int(op["r1"]), int(op["c1"]), int(op["r2"]), int(op["c2"])
            has_selection = (r1 != r2) or (c1 != c2)
            ok = driver.execute_script(
                _VISIBLE_ACE_EDITOR_JS
                + """
                if (!ed) return false;
                let r1 = arguments[0], c1 = arguments[1], r2 = arguments[2], c2 = arguments[3], needSel = arguments[4];
                ed.focus();
                if (typeof ed.scrollToLine === 'function') {
                    ed.scrollToLine(r1, true, true, function(){});
                }
                ed.clearSelection();
                ed.moveCursorTo(r1, c1);
                if (needSel) {
                    if (typeof ed.selection.setSelectionAnchor === 'function') {
                        ed.selection.setSelectionAnchor(r1, c1);
                    }
                    ed.selection.selectTo(r2, c2);
                    return ed.getSelectedText().length > 0;
                }
                return true;
                """,
                r1,
                c1,
                r2,
                c2,
                has_selection,
            )
            if not ok and (has_selection or require_nonempty_selection):
                return False

            time.sleep(0.1)
            if has_selection:
                actions.send_keys(Keys.BACKSPACE).perform()
                time.sleep(0.15)
            text = op.get("text", "")
            if text:
                human_typing(
                    driver,
                    text,
                    actions,
                    trim_trailing=False,
                    lstrip_lines=False,
                    preserve_indent=preserve_indent,
                )

        return True
    except WebDriverException as exc:
        print(f"❌ Error detected while applying Ace edit: {exc}")
        return False
    finally:
        if behaviours_disabled:
            try:
                driver.execute_script(
                    _VISIBLE_ACE_EDITOR_JS + "if (ed) ed.setBehavioursEnabled(true);"
                )
            except Exception:
                pass


def replace_ace_placeholder(
    driver,
    row: int,
    start_col: int,
    end_col: int,
    code: str,
    preserve_indent: bool = False,
) -> bool:
    """Replace only a placeholder comment in Ace editor without clearing starter code."""
    print("📝 Replacing placeholder comment in starter code...")
    if preserve_indent:
        raw_lines = code.splitlines()
        if raw_lines:
            cleaned = "\n".join([raw_lines[0].lstrip()] + [ln.expandtabs(4).rstrip() for ln in raw_lines[1:]])
        else:
            cleaned = ""
    else:
        cleaned = "\n".join(ln.lstrip() for ln in code.splitlines())
    ok = _apply_ace_ops(
        driver,
        [{"r1": row, "c1": start_col, "r2": row, "c2": end_col, "text": cleaned}],
        require_nonempty_selection=True,
        preserve_indent=preserve_indent,
    )
    if ok:
        print("✅ Placeholder code typed successfully.")
    else:
        print("⚠️ Could not select placeholder range in Ace editor; falling back.")
    return ok


def smart_update_ace(driver, target_code: str, preserve_indent: bool = False) -> None:
    """Surgically patch changed lines in Ace editor when starter overlaps; else full retype."""
    current = read_ace_raw_value(driver)
    ops = compute_ace_diff_ops(current, target_code, preserve_indent=preserve_indent)

    if ops is not None:
        if not ops:
            print("✅ Editor already matches target solution; skipping retype.")
            return
        print(f"🔎 Surgical diff mode: applying {len(ops)} targeted edit(s) without erasing starter code...")
        if _apply_ace_ops(driver, ops, preserve_indent=preserve_indent):
            after = read_ace_raw_value(driver)
            norm = (lambda ln: ln.expandtabs(4).rstrip()) if preserve_indent else (lambda ln: ln.strip())
            actual_lines = [norm(ln) for ln in after.splitlines() if ln.strip()]
            expected_lines = [norm(ln) for ln in target_code.splitlines() if ln.strip()]
            if actual_lines == expected_lines:
                print("✅ Surgical diff edit verified cleanly.")
                return
            print("⚠️ Post-diff verification mismatch; falling back to full editor replace.")
        else:
            print("⚠️ Surgical diff edit failed; falling back to full editor replace.")

    clear_visible_ace(driver)
    auto_type_extracted_code(target_code, driver, preserve_indent=preserve_indent)


def _keystroke_delay(char: str) -> float:
    """Return a human-like inter-key delay (~90-120 WPM) shaped by key type."""
    if char == "\n":
        delay = random.triangular(0.12, 0.30, 0.18)
    elif char.isspace():
        delay = random.triangular(0.035, 0.095, 0.055)
    elif char.isupper() or not char.isalnum():
        delay = random.triangular(0.045, 0.115, 0.070)
    else:
        delay = random.triangular(0.022, 0.075, 0.038)

    if random.random() < 0.025:
        delay += random.uniform(0.14, 0.28)
    return delay


def human_typing(
    driver,
    text: str,
    actions,
    trim_trailing: bool = True,
    lstrip_lines: bool = True,
    preserve_indent: bool = False,
) -> None:
    """Type normalized text character-by-character with occasional typo simulation."""
    try:
        if lstrip_lines:
            if preserve_indent:
                text = "\n".join(line.expandtabs(4).rstrip() for line in text.splitlines())
            else:
                text = "\n".join(line.lstrip() for line in text.splitlines())
        typo_chance = 0.015

        for char in text:
            check_runtime_controls()
            if random.random() < typo_chance and char.isalnum():
                wrong_char = random.choice("abcdefghijklmnopqrstuvwxyz0123456789")
                actions.send_keys(wrong_char)
                actions.perform()
                time.sleep(random.uniform(0.08, 0.16))

                actions.send_keys(Keys.BACKSPACE)
                actions.perform()
                time.sleep(random.uniform(0.04, 0.09))

            check_runtime_controls()
            actions.send_keys(char)
            actions.perform()
            time.sleep(_keystroke_delay(char))

            if preserve_indent and char == "\n":
                try:
                    driver.execute_script(
                        _VISIBLE_ACE_EDITOR_JS
                        + """
                        if (ed) {
                            let p = ed.getCursorPosition();
                            if (p.column > 0 && !ed.session.getLine(p.row).trim()) {
                                ed.session.getDocument().removeInLine(p.row, 0, p.column);
                            }
                        }
                        """
                    )
                except Exception:
                    pass

        if trim_trailing:
            select_until_end(driver)
    except WebDriverException as exc:
        print(f"❌ Error detected while typing as human typing: {exc}")
