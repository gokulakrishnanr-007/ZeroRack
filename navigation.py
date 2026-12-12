"""Navigation state and problem-solving orchestration for SkillRack."""

from __future__ import annotations

from dataclasses import dataclass

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from apicall import InvalidGroqKeyError
from solution_extractor import (
    AI_response,
    description_extraction,
    solution_extraction,
    top_bottom_code_extraction,
)
from type_code import (
    RuntimeControlInterrupted,
    check_runtime_controls,
    clicking_run_btn_once,
    extract_placeholder_body,
    find_single_placeholder,
    has_visible_proceed,
    read_ace_value,
    replace_ace_placeholder,
    smart_update_ace,
)

LANGUAGE_CONFIG: dict[int, tuple[str, str]] = {
    0: ("C", "div#solnC"),
    1: ("Java", "div#solnJava"),
    2: ("Python3", "div#solnPython3"),
    3: ("C++", "div#solnCPP"),
    4: ("SQL", "div#solnSql"),
    5: ("C", "div#solnC"),
}


@dataclass
class NavigationState:
    """Holds per-session DOM selector state across navigation levels."""

    first_container_button_class: str = ""
    solution_box_class: str = ""
    top_code_element_id: str = ""
    bottom_code_element_id: str = ""
    description_text_id: str = ""
    ai_response_language: str = ""


# Backward-compatible module default for standalone callers
default_state = NavigationState()


def _resolve_button_id(driver, candidate_ids: list[str], fallback_xpath: str, default_id: str) -> str:
    for elem_id in candidate_ids:
        if driver.find_elements(By.ID, elem_id):
            return elem_id
    try:
        matches = driver.find_elements(By.XPATH, fallback_xpath)
        for elem in matches:
            found_id = elem.get_attribute("id")
            if found_id:
                return found_id
    except Exception:
        pass
    return default_id


def navigate_code_editor(
    driver,
    navigate_choice: int,
    navigating_input_count: int,
    state: NavigationState | None = None,
):
    """Navigate through language (1), topic (2), and challenge container (3)."""
    st = state if state is not None else default_state
    print(f"🔄 Navigating to option {navigate_choice}...")

    try:
        if navigating_input_count == 1:
            WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable(
                    (By.CSS_SELECTOR, f"button[id^=pkglistform\\:cttbl\\:{navigate_choice}\\:]")
                )
            ).click()
            print(f"✔️ Navigated to language option {navigate_choice}.")

            lang_name, soln_selector = LANGUAGE_CONFIG.get(navigate_choice, ("", ""))
            st.ai_response_language = lang_name
            st.solution_box_class = soln_selector

        elif navigating_input_count == 2:
            WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable(
                    (By.CSS_SELECTOR, f"button[id^=pkglistform\\:][id*=\\:{navigate_choice}\\:]")
                )
            ).click()
            print(f"✔️ Navigated to InnerTopic option {navigate_choice}.")

            if navigate_choice == 0:
                st.top_code_element_id = "div#j_id_7a pre"
                st.bottom_code_element_id = "div#j_id_7g pre"
                st.description_text_id = "div#j_id_58"
            else:
                st.top_code_element_id = "div#j_id_8o pre"
                st.bottom_code_element_id = "div#j_id_8u pre"
                st.description_text_id = "div#j_id_6m"

        elif navigating_input_count == 3:
            if driver.find_elements(By.ID, f"j_id_4i:cttbl:{navigate_choice}:j_id_4q"):
                container_id = f"j_id_4i:cttbl:{navigate_choice}:j_id_4q"
            elif driver.find_elements(By.ID, f"cttbl:{navigate_choice}:j_id_4u"):
                container_id = f"cttbl:{navigate_choice}:j_id_4u"
            else:
                fallback = driver.find_elements(
                    By.CSS_SELECTOR,
                    f"button[id$='cttbl:{navigate_choice}:j_id_4q'], button[id*='cttbl:{navigate_choice}:']",
                )
                container_id = (
                    fallback[0].get_attribute("id")
                    if fallback
                    else f"j_id_4i:cttbl:{navigate_choice}:j_id_4q"
                )

            st.first_container_button_class = container_id

            first_container_button = WebDriverWait(driver, 5).until(
                EC.presence_of_element_located((By.ID, container_id))
            )
            driver.execute_script("arguments[0].click();", first_container_button)
            print("✔️ First Container button Clicked.")

    except TimeoutException as exc:
        print(f"❌ Invalid selection.{exc}")
        return exc
    except Exception as exc:
        print(f"❌ Unexpected error: {exc}")
        return exc


def _type_solution_smart(
    driver, overlay, target_code: str, status_msg: str, preserve_indent: bool = False
) -> None:
    """Type surgically into a placeholder or patch only changed starter lines via diff."""
    starter = read_ace_value(driver)
    placeholder = find_single_placeholder(starter)
    if placeholder is not None:
        snippet = extract_placeholder_body(
            starter, placeholder, target_code, preserve_indent=preserve_indent
        )
        if snippet:
            print(
                f"🔎 View Solution surgical mode: replacing '{placeholder['comment']}' at row {placeholder['row']}"
            )
            overlay.set_status(status_msg)
            if replace_ace_placeholder(
                driver,
                placeholder["row"],
                placeholder["start_col"],
                placeholder["end_col"],
                snippet,
                preserve_indent=preserve_indent,
            ):
                return
    overlay.set_status(status_msg)
    smart_update_ace(driver, target_code, preserve_indent=preserve_indent)


def scrape_navigation_options(driver, step_index: int) -> list[dict]:
    """Read visible SkillRack card titles and 0-based indices for the current step."""
    selector_map = {
        1: "button[id^='pkglistform:cttbl:']",
        2: "button[id^='pkglistform:']",
        3: "button[id^='j_id_4i:cttbl:'], button[id^='cttbl:'], button[id*=':cttbl:']",
    }
    css = selector_map.get(step_index)
    if not css:
        return []

    try:
        WebDriverWait(driver, 4).until(EC.presence_of_element_located((By.CSS_SELECTOR, css)))
    except Exception:
        return []

    try:
        raw = driver.execute_script(
            """
            let css = arguments[0];
            let stepIndex = arguments[1];
            let seen = new Set();
            let items = [];
            document.querySelectorAll(css).forEach(btn => {
                if (btn.getClientRects().length === 0) return;
                let id = btn.id || '';
                let m = id.match(/:(\\d+):/);
                if (!m) return;
                let idx = parseInt(m[1], 10);
                if (seen.has(idx)) return;
                seen.add(idx);

                let card = btn.closest('.ui-card, .card, tr, .ui-datagrid-column, .ui-panel, div[class*="card"]')
                    || btn.parentElement?.parentElement?.parentElement
                    || btn.parentElement;
                let title = '';
                let pageCompleted = false;
                let challengesCount = 0;
                if (card) {
                    let fullText = card.innerText || '';
                    if (stepIndex === 3) {
                        let hasPositiveCheck = /(?<!\\d)100\\s*%|\\u2713|\\u2714/.test(fullText)
                            || (/\\bcompleted\\b/i.test(fullText) && !/not\\s+completed|0\\s*%|0\\s*\\/\\s*\\d+/i.test(fullText));
                        if (hasPositiveCheck) {
                            pageCompleted = true;
                        }
                    }
                    let cm = fullText.match(/Challenges\\s*Count\\s*:?\\s*(\\d+)/i);
                    if (cm) challengesCount = parseInt(cm[1], 10);

                    let heading = card.querySelector('.ui-card-title, h1, h2, h3, h4');
                    if (heading && heading.innerText) {
                        title = heading.innerText.replace(/\\s+/g, ' ').trim();
                    }
                    if (!title || /^(show|view|standard|pro)$/i.test(title)) {
                        let lines = fullText
                            .split(/\\n+/)
                            .map(s => s.replace(/^<\\/>\\s*/, '').trim())
                            .filter(s => s && !/^(show|view|standard|pro|language\\s*:?|challenges\\s*count:?|\\d+)$/i.test(s) && !/^hands-on/i.test(s));
                        if (lines.length) title = lines[0];
                    }
                }
                title = (title || ('Option ' + (idx + 1))).replace(/\\s+(Standard|Pro)$/i, '').trim();
                items.push({
                    index: idx,
                    display: idx + 1,
                    title: title.slice(0, 48),
                    page_completed: pageCompleted,
                    challenges_count: challengesCount
                });
            });
            items.sort((a, b) => a.index - b.index);
            if (stepIndex === 3 && items.length > 0) {
                let seenTitles = new Set(items.map(i => i.title.toUpperCase()));
                let firstBtn = document.querySelector(css);
                let gridRoot = firstBtn?.closest('[id$="cttbl"], .ui-datagrid-content, .ui-datagrid') || document;
                let allCards = gridRoot.querySelectorAll('.ui-card, .card, .ui-datagrid-column, .ui-panel');
                let extraOrder = 1000;
                allCards.forEach(card => {
                    if (card.getClientRects().length === 0) return;
                    let fullText = card.innerText || '';
                    if (!/\\bcompleted\\b/i.test(fullText) && !/(?<!\\d)100\\s*%/.test(fullText)) return;
                    let heading = card.querySelector('.ui-card-title, h1, h2, h3, h4');
                    let title = heading && heading.innerText ? heading.innerText.replace(/\\s+/g, ' ').trim() : '';
                    if (!title || /^(show|view|standard|pro|completed)$/i.test(title)) {
                        let lines = fullText
                            .split(/\\n+/)
                            .map(s => s.replace(/^<\\/>\\s*/, '').trim())
                            .filter(s => s && !/^(show|view|standard|pro|completed|language\\s*:?|challenges\\s*count:?|\\d+)$/i.test(s) && !/^hands-on/i.test(s));
                        if (lines.length) title = lines[0];
                    }
                    title = (title || '').replace(/\\s+(Standard|Pro)$/i, '').trim().slice(0, 48);
                    if (!title || seenTitles.has(title.toUpperCase())) return;
                    seenTitles.add(title.toUpperCase());
                    let cm = fullText.match(/Challenges\\s*Count\\s*:?\\s*(\\d+)/i);
                    items.push({
                        index: -1,
                        display: extraOrder++,
                        title: title,
                        page_completed: true,
                        challenges_count: cm ? parseInt(cm[1], 10) : 0
                    });
                });
            }
            return items;
            """,
            css,
            step_index,
        )
        items = raw if isinstance(raw, list) else []
        if step_index == 2 and len(items) > 1:
            items = [item for item in items if int(item.get("index", 0)) != 0]
        for pos, item in enumerate(items, start=1):
            item["display"] = pos
        return items
    except Exception:
        return []


def program_solution_algorithm(
    driver,
    overlay,
    state: NavigationState | None = None,
    retry_callback=None,
):
    """Extract an official solution or solve via Groq AI and submit."""
    check_runtime_controls()
    from captcha_solver import monitor_Proceed_button_present

    st = state if state is not None else default_state
    print("🔍 Clicking the View Solution button...")
    overlay.set_status("🔍 Identifying Solution...")

    view_solution_button = driver.find_elements(By.ID, "showbtn") or driver.find_elements(
        By.XPATH, "//button[contains(.,'View Solution')]"
    )

    if driver.find_elements(By.ID, "j_id_a3"):
        run_button_id = "j_id_a3"
        proceed_button_id = _resolve_button_id(
            driver, ["j_id_85"], "//button[contains(.,'Proceed')]", "j_id_85"
        )
    elif driver.find_elements(By.ID, "j_id_bh"):
        run_button_id = "j_id_bh"
        proceed_button_id = _resolve_button_id(
            driver, ["j_id_9j"], "//button[contains(.,'Proceed')]", "j_id_9j"
        )
    else:
        run_button_id = _resolve_button_id(
            driver, ["j_id_bk"], "//button[contains(.,'Run')]", "j_id_bk"
        )
        proceed_button_id = _resolve_button_id(
            driver, ["j_id_9j", "j_id_85"], "//button[contains(.,'Proceed')]", "j_id_9j"
        )

    if view_solution_button:
        if driver.find_elements(By.ID, "showbtn"):
            WebDriverWait(driver, 5).until(EC.element_to_be_clickable((By.ID, "showbtn"))).click()
        else:
            WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable((By.XPATH, "//button[contains(.,'View Solution')]"))
            ).click()

        WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.XPATH, "//button[contains(@class, 'ui button orange')]"))
        ).click()

        is_python = "python" in (st.ai_response_language or "").lower()
        clean_code = solution_extraction(
            driver, st.solution_box_class, preserve_indent=is_python
        )

        if driver.find_elements(By.CSS_SELECTOR, st.top_code_element_id) or driver.find_elements(
            By.CSS_SELECTOR, st.bottom_code_element_id
        ):
            top, down = top_bottom_code_extraction(driver)
            description = description_extraction(driver, st.description_text_id)
            target_code = AI_response(
                description, top, down, clean_code, st.ai_response_language
            )
            status_msg = "🤖 Typing AI Solution..."
        else:
            target_code = clean_code
            status_msg = "⌨️ Typing Extracted Solution..."

        if (target_code or "").strip():
            try:
                _type_solution_smart(
                    driver, overlay, target_code, status_msg, preserve_indent=is_python
                )
                clicking_run_btn_once(driver, run_button_id)
            except WebDriverException:
                print("❌ Typing interrupted while submitting extracted solution.")

        if not has_visible_proceed(driver):
            from ace_solver import extract_execution_feedback, handle_ace

            err_snip = extract_execution_feedback(driver)
            if err_snip or not (target_code or "").strip():
                print("⚠️ View Solution incomplete or failed; starting 3-attempt Groq auto-fix...")
                if retry_callback is not None:
                    retry_callback()
                current_code = read_ace_value(driver)
                top, down = top_bottom_code_extraction(driver)
                description = description_extraction(driver, st.description_text_id)
                init_fb = (
                    f"Previous code:\n{current_code}\n\nExecution Result:\n{err_snip}"
                    if err_snip
                    else ""
                )
                handle_ace(
                    driver,
                    description,
                    top,
                    down,
                    current_code,
                    st.ai_response_language,
                    overlay,
                    run_button_id,
                    initial_feedback=init_fb,
                    retry_callback=retry_callback,
                )

        if not has_visible_proceed(driver):
            overlay.set_status("Fix & Run manually -> Proceed")
        monitor_Proceed_button_present(driver, "showbtn", proceed_button_id)
        return

    print("Direct Groq AI mode...")
    if [
        e
        for e in driver.find_elements(By.CSS_SELECTOR, "#multifibpanel input[type='text']")
        if e.is_displayed()
    ]:
        from mfib_solver import handle_mfib

        description = description_extraction(driver, st.description_text_id)
        handle_mfib(
            driver,
            description,
            st.ai_response_language,
            overlay,
            run_button_id,
            retry_callback=retry_callback,
        )
        monitor_Proceed_button_present(driver, run_button_id, proceed_button_id)
        return

    try:
        from ace_solver import handle_ace

        top, down = top_bottom_code_extraction(driver)
        starter = read_ace_value(driver)
        description = description_extraction(driver, st.description_text_id)
        handle_ace(
            driver,
            description,
            top,
            down,
            starter,
            st.ai_response_language,
            overlay,
            run_button_id,
            retry_callback=retry_callback,
        )
    except (RuntimeControlInterrupted, InvalidGroqKeyError):
        raise
    except Exception as exc:
        print(f"Groq AI error: {exc}")

    if not has_visible_proceed(driver):
        overlay.set_status("Fix & Run manually -> Proceed")
    monitor_Proceed_button_present(driver, run_button_id, proceed_button_id)
