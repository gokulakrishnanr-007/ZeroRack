"""Groq-powered Multi-Fill-in-the-Blanks (MFIB) solver with output self-correction."""

from __future__ import annotations

import json
import re
import time

from selenium.webdriver.common.by import By

import apicall
from ace_solver import extract_execution_feedback
from type_code import (
    check_runtime_controls,
    clicking_run_btn_once,
    has_visible_proceed,
)


def parse_mfib_answers(raw: str, expected_count: int) -> list[str]:
    """Extract the AnswerJSON string array cleanly, supporting nested brackets."""
    decoder = json.JSONDecoder()
    candidates: list[list[str]] = []

    for match in re.finditer(r"AnswerJSON:\s*", raw):
        start = raw.find("[", match.end())
        if start == -1:
            continue
        try:
            parsed, _ = decoder.raw_decode(raw, start)
            if isinstance(parsed, list):
                candidates.append([str(item).strip() for item in parsed])
        except Exception:
            continue

    if candidates:
        return candidates[-1]

    for match in re.finditer(r"\[", raw):
        try:
            parsed, _ = decoder.raw_decode(raw, match.start())
            if isinstance(parsed, list) and parsed:
                candidates.append([str(item).strip() for item in parsed])
        except Exception:
            continue

    if candidates:
        return candidates[-1]

    lines = [
        ln.strip()
        for ln in raw.splitlines()
        if ln.strip() and not ln.strip().startswith("```") and "AnswerJSON" not in ln
    ]
    return lines[-expected_count:] if expected_count > 0 else []


def solve_once(driver, description: str, language: str, overlay, run_button_id: str, feedback: str = "") -> list[str]:
    """Query Groq for blank values, fill each MFIB input, and click Run."""
    panel = driver.find_element(By.ID, "multifibpanel")
    inputs = panel.find_elements(By.CSS_SELECTOR, 'input[type="text"]')
    js = """
    let c = document.getElementById('multifibpanel').cloneNode(true);
    c.querySelectorAll('input[type="text"]').forEach((e, i) => {
        let s = document.createElement('span');
        s.textContent = ' ___BLANK_' + (i + 1) + '___ ';
        e.replaceWith(s);
    });
    return c.innerText;
    """
    template = driver.execute_script(js)
    overlay.set_status(f"Solving {len(inputs)} Blanks via Groq...")
    best = apicall.get_best_model()
    sys_msg = (
        f"You are an expert {language} programmer solving a Fill-in-the-Blanks problem with {len(inputs)} blanks "
        f"(___BLANK_1___ to ___BLANK_{len(inputs)}___). "
        "Think carefully step-by-step about math equations, operator precedence, pre/post-increment (++x vs x++), and exact expected output. "
        f"At the very end of your response, output a JSON array of strings after AnswerJSON: containing EXACTLY {len(inputs)} strings, "
        'for example: AnswerJSON: ["5", "N"] '
        "Do NOT include semicolons or parentheses that already appear outside the blank."
    )
    usr_msg = f"Problem:\n{description}\n\nCode with blanks:\n{template}"
    if feedback:
        usr_msg += (
            f"\n\nPREVIOUS ATTEMPT FAILED! Compiler/Output Feedback:\n{feedback}\n"
            "Recalculate carefully and fix your values so the output matches Expected Output!"
        )
    resp = apicall.chat_completion(
        model=best,
        messages=[
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": usr_msg},
        ],
        temperature=0.1 if feedback else 0,
    )
    raw = resp.choices[0].message.content.strip()
    print("Groq MFIB Reasoning & Output:\n", raw)

    ans = parse_mfib_answers(raw, len(inputs))
    print("Parsed MFIB Answers:", ans)
    for i, inp in enumerate(inputs):
        check_runtime_controls()
        val = ans[i] if i < len(ans) else ""
        driver.execute_script('arguments[0].scrollIntoView({block:"center"});', inp)
        inp.click()
        inp.clear()
        driver.execute_script('arguments[0].value = "";', inp)
        for ch in val:
            inp.send_keys(ch)
            time.sleep(0.04)
    clicking_run_btn_once(driver, run_button_id)
    return ans


def handle_mfib(driver, description: str, language: str, overlay, run_button_id: str, retry_callback=None) -> None:
    """Solve an MFIB challenge with up to 3 feedback-guided retries."""
    feedback = ""
    for attempt in range(3):
        check_runtime_controls()
        if attempt > 0 and retry_callback is not None:
            retry_callback()
        ans = solve_once(driver, description, language, overlay, run_button_id, feedback)
        if has_visible_proceed(driver):
            print("MFIB Passed!")
            return
        err_snip = extract_execution_feedback(driver)
        if err_snip:
            feedback = (
                f"Previous answers {ans} failed!\n"
                f"Execution Result (compare Your Output vs Expected Output):\n{err_snip}"
            )
            print(f"Attempt {attempt + 1}/3 failed, retrying with output/expected feedback...")
        else:
            break
