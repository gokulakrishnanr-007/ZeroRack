"""Groq-powered Ace editor solver with surgical placeholder mode and output self-correction."""

from __future__ import annotations

import re

from selenium.webdriver.common.by import By

import apicall
from type_code import (
    check_runtime_controls,
    clicking_run_btn_once,
    find_single_placeholder,
    has_visible_proceed,
    replace_ace_placeholder,
    smart_update_ace,
)


def _strip_code_fences(raw: str, preserve_indent: bool = False) -> str:
    m = re.search(r"<CODE>(?:\s*```\w*\n)?(.*?)(?:\n\s*```)?\s*</CODE>", raw, re.S)
    if m:
        code = m.group(1).strip("\r\n")
    else:
        code = re.sub(r"</?CODE>", "", raw).strip()
    lines = [
        (line.expandtabs(4).rstrip() if preserve_indent else line.lstrip())
        for line in code.splitlines()
        if not line.strip().startswith("```")
    ]
    return "\n".join(lines).strip()


def _looks_like_full_starter_rewrite(starter: str, code: str, placeholder: dict) -> bool:
    """Detect if the model ignored snippet-only mode and returned the whole starter."""
    surrounding = starter[: placeholder["start_idx"]] + starter[placeholder["end_idx"] :]
    for sig in ("public class ", "int main(", "void main(", "def main(", "#include "):
        if sig in surrounding and sig in code:
            return True
    return False


def extract_execution_feedback(driver) -> str | None:
    """Extract structured compiler error or Input / Your Output / Expected Output details."""
    try:
        structured = driver.execute_script(
            """
            let parts = [];
            let errEl = document.getElementById('errormsg_content');
            if (errEl && errEl.innerText && errEl.innerText.trim()) {
                let errTxt = errEl.innerText
                    .split(/\\r?\\n/)
                    .map(s => s.trim())
                    .filter(s => s && s !== 'ui-button')
                    .join('\\n');
                if (errTxt) parts.push('Error Banner:\\n' + errTxt);
            }
            document.querySelectorAll('.ui-messages-error, .ui-message-error').forEach(el => {
                let t = (el.innerText || '').trim();
                if (t && t !== 'ui-button' && !parts.includes(t)) parts.push(t);
            });
            document.querySelectorAll('table').forEach(tbl => {
                let txt = (tbl.innerText || '');
                if (/run with a custom test case/i.test(txt) && !/expected\\s*output|your\\s*output|actual\\s*output/i.test(txt)) {
                    return;
                }
                if (/expected\\s*output|your\\s*output|actual\\s*output|input/i.test(txt)) {
                    let rows = Array.from(tbl.querySelectorAll('tr')).map(tr =>
                        Array.from(tr.querySelectorAll('th,td'))
                            .map(cell => (cell.innerText || '').replace(/\\s+/g, ' ').trim())
                            .filter(c => c && c !== 'ui-button' && !/^run with a custom test case/i.test(c))
                            .join(' | ')
                    ).filter(Boolean);
                    if (rows.length) parts.push('Test Case Output:\\n' + rows.join('\\n'));
                }
            });
            if (parts.length) return parts.join('\\n\\n').slice(0, 2200);
            return '';
            """
        )
        if structured and structured.strip():
            return structured.strip()
    except Exception:
        pass

    try:
        body_text = driver.find_element(By.TAG_NAME, "body").text
    except Exception:
        return None

    low = body_text.lower()
    markers = (
        "code did not pass",
        "expected output",
        "your program output",
        "your output",
        "compilation error",
        "time limit",
        "runtime error",
        "exception",
        "error:",
    )
    for marker in markers:
        pos = low.find(marker)
        if pos != -1:
            return body_text[pos : pos + 2000].strip()

    if "error" in low or "wrong" in low:
        return body_text[-1200:].strip()

    return None


def handle_ace(
    driver,
    description: str,
    top: str,
    down: str,
    starter: str,
    language: str,
    overlay,
    run_button_id: str,
    initial_feedback: str = "",
    retry_callback=None,
) -> None:
    """Solve an Ace editor challenge via Groq with up to 3 feedback-guided attempts."""
    best = apicall.get_best_model()
    feedback = initial_feedback
    is_python = "python" in (language or "").lower()
    placeholder = find_single_placeholder(starter or "")

    for attempt in range(3):
        check_runtime_controls()
        if attempt > 0 and retry_callback is not None:
            retry_callback()
        overlay.set_status(f"Solving via Groq (Attempt {attempt + 1}/3)...")
        has_boilerplate = bool((top or "").strip() or (down or "").strip())
        has_starter = bool((starter or "").strip())
        surgical_mode = placeholder is not None and attempt == 0 and not feedback

        if surgical_mode:
            rule = (
                f"The editor starter code already has surrounding boilerplate and a placeholder comment `{placeholder['comment']}`. "
                "Output ONLY the code lines that replace that placeholder comment (do NOT repeat the surrounding starter code)."
            )
        elif has_boilerplate:
            rule = "Top and/or Bottom locked sections exist. Output ONLY the editable middle lines that go between Top and Bottom."
        elif has_starter:
            rule = (
                "The editor already contains starter code (possibly with a bug or missing line). "
                "Preserve all unchanged lines from the starter code verbatim, make minimal targeted fixes, "
                "and output the complete corrected code."
            )
        else:
            rule = f"Top and Bottom are empty. Output the COMPLETE standalone runnable {language} program (for Java, include imports and public class Hello {{ public static void main(String[] args) {{ ... }} }})."

        py_note = (
            " Use consistent 4-space indentation and omit inline comments so lines stay clean."
            if is_python
            else ""
        )
        sys_msg = (
            f"You are an expert {language} programmer. Check pre/post-increment (++N vs N++), data types, edge cases, and exact output formatting briefly. "
            f"{rule}{py_note} "
            "Wrap your final code EXACTLY inside <CODE>...</CODE> tags with NO markdown backticks inside <CODE>."
        )
        usr_msg = (
            f"Problem:\n{description}\n\n"
            f"Top locked section:\n{top}\n\n"
            f"Bottom locked section:\n{down}\n\n"
            f"Current editor starter code:\n{starter}"
        )
        if feedback:
            low_fb = feedback.lower()
            if "private" in low_fb or "hidden" in low_fb:
                usr_msg += (
                    f"\n\nPREVIOUS ATTEMPT FAILED!\n{feedback}\n\n"
                    "A PRIVATE/HIDDEN test case failed with no Input/Expected Output shown. "
                    "Re-read EVERY sentence and constraint in the Problem statement word-for-word — "
                    "do NOT assume a standard textbook variant (check directional restrictions, allowed operations, "
                    "tie-breakers, boundary values, edge cases, integer overflow, and exact output formatting), "
                    "fix the logic, and output the full corrected code inside <CODE>...</CODE>!"
                )
            else:
                usr_msg += (
                    f"\n\nPREVIOUS ATTEMPT FAILED!\n{feedback}\n\n"
                    "Analyze the compiler error or compare Your Output vs Expected Output carefully "
                    "(check spacing, newlines, edge cases, integer overflow, and loop bounds), "
                    "fix the bug, and output the full corrected code inside <CODE>...</CODE>!"
                )

        resp = apicall.chat_completion(
            model=best,
            messages=[
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": usr_msg},
            ],
            temperature=0.15 if feedback else 0,
            max_completion_tokens=4096,
        )
        raw = (resp.choices[0].message.content or "").strip()
        code = _strip_code_fences(raw, preserve_indent=is_python)
        if not code.strip():
            print(f"⚠️ Groq returned empty code on Attempt {attempt + 1}/3; keeping existing editor code.")
            if attempt + 1 < 3:
                feedback = (feedback + "\n\n" if feedback else "") + "Previous response was empty. Output complete runnable code inside <CODE>...</CODE>."
            continue
        print(f"Groq Ace Solution (Attempt {attempt + 1}/3):\n", code)
        overlay.set_status(f"Typing Attempt {attempt + 1}/3...")

        full_code_for_feedback = code
        if surgical_mode:
            norm_starter = placeholder["starter"]
            if not _looks_like_full_starter_rewrite(norm_starter, code, placeholder):
                print(
                    f"🔎 Surgical placeholder mode: replacing '{placeholder['comment']}' at row {placeholder['row']}"
                )
                full_code_for_feedback = (
                    norm_starter[: placeholder["start_idx"]]
                    + code
                    + norm_starter[placeholder["end_idx"] :]
                )
                ok = replace_ace_placeholder(
                    driver,
                    placeholder["row"],
                    placeholder["start_col"],
                    placeholder["end_col"],
                    code,
                    preserve_indent=is_python,
                )
                if not ok:
                    print("⚠️ Surgical replacement failed, falling back to diff/full editor update.")
                    smart_update_ace(driver, full_code_for_feedback, preserve_indent=is_python)
            else:
                print("ℹ️ Model returned full starter code; applying smart diff update.")
                smart_update_ace(driver, code, preserve_indent=is_python)
        else:
            smart_update_ace(driver, code, preserve_indent=is_python)

        clicked = clicking_run_btn_once(driver, run_button_id)
        if not clicked:
            clicked = clicking_run_btn_once(driver, run_button_id)
        if has_visible_proceed(driver):
            print("Ace Problem Passed!")
            return

        if not clicked:
            feedback = f"Previous code:\n{full_code_for_feedback}\n\nExecution Result:\nCould not click Run button."
            if attempt + 1 < 3:
                print(f"Attempt {attempt + 1}/3 failed (Run button unclickable), retrying...")
            else:
                print("Attempt 3/3 failed (Run button unclickable), switching to manual Proceed wait.")
            continue

        err_snip = extract_execution_feedback(driver)
        if err_snip:
            feedback = f"Previous code:\n{full_code_for_feedback}\n\nExecution Result:\n{err_snip}"
            short_err = err_snip.replace("\n", " | ")[:220]
            if attempt + 1 < 3:
                print(f"Attempt {attempt + 1}/3 failed ({short_err}), retrying with output/expected feedback...")
            else:
                print(f"Attempt 3/3 failed ({short_err}), switching to manual Proceed wait.")
        else:
            break
