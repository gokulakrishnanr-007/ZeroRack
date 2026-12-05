"""DOM extraction helpers for SkillRack problem descriptions, boilerplate, and solutions."""

from __future__ import annotations

import time

from bs4 import BeautifulSoup
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from apicall import InvalidGroqKeyError, generate_code


def _close_solution_dialog(driver) -> None:
    """Close the PrimeFaces solution dialog modal if it is currently visible."""
    try:
        solution_dialog = WebDriverWait(driver, 5).until(
            EC.visibility_of_element_located((By.ID, "solutionDialog"))
        )
        close_button = driver.find_element(By.CLASS_NAME, "ui-dialog-titlebar-close")
        try:
            close_button.click()
            WebDriverWait(driver, 5).until(
                EC.invisibility_of_element_located((By.ID, "solutionDialog"))
            )
        except Exception:
            driver.execute_script("arguments[0].style.display = 'none';", solution_dialog)
        print("✅ Solution section closed successfully!")
    except Exception:
        print("⛔ Solution section is not open or already closed.")


def solution_extraction(driver, solution_extraction_class: str, preserve_indent: bool = False) -> str:
    """Wait for and extract official SkillRack solution text from the given CSS container."""
    print("⏳ Waiting for solution to appear...")
    time.sleep(3)
    print("📋 Extracting solution code...")

    clean_code = ""
    try:
        solution_code_element = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, solution_extraction_class))
        )
        solution_code_raw_html = solution_code_element.get_attribute("outerHTML")
        soup = BeautifulSoup(solution_code_raw_html, "html.parser")
        elements = soup.select(f"{solution_extraction_class} pre,{solution_extraction_class} p")
        texts = [element.get_text(strip=False) for element in elements]
        clean_code = "\n".join(texts).replace("&amp;", "&")
        if preserve_indent:
            clean_code = "\n".join(line.expandtabs(4).rstrip() for line in clean_code.split("\n"))
        else:
            clean_code = "\n".join(line.lstrip() for line in clean_code.split("\n"))
        print(f"\n📌 Solution Code Extracted:\n{clean_code}")
    except Exception as exc:
        print(f"❌ Failed to extract solution code: {exc}")

    if solution_extraction_class == "div#solutionDialog_content":
        print("🔍Clicking solution close button..")
        _close_solution_dialog(driver)

    return clean_code


def top_bottom_code_extraction(driver) -> tuple[str, str]:
    """Extract read-only Top and Bottom boilerplate snippets surrounding the Ace editor."""
    top_els = driver.find_elements(
        By.XPATH,
        "//div[contains(@class,'ace_editor')]/preceding-sibling::div//pre"
        " | //div[contains(@class,'ace_editor')]/../preceding-sibling::div//pre",
    )
    bot_els = driver.find_elements(
        By.XPATH,
        "//div[contains(@class,'ace_editor')]/following-sibling::div//pre"
        " | //div[contains(@class,'ace_editor')]/../following-sibling::div//pre",
    )
    top_clean_code = top_els[-1].text if top_els else ""
    bottom_clean_code = bot_els[0].text if bot_els else ""
    if top_clean_code:
        print("Top Section Extracted:\n", top_clean_code)
    if bottom_clean_code:
        print("Bottom Section Extracted:\n", bottom_clean_code)
    return top_clean_code, bottom_clean_code


def description_extraction(driver, description_text_id: str) -> str:
    """Extract cleaned problem statement and sample I/O text from the challenge card."""
    description_text_clean_code = ""
    try:
        els = driver.find_elements(By.CSS_SELECTOR, description_text_id) or driver.find_elements(
            By.XPATH, "//div[contains(@class,'ui-card-content')][.//p or .//pre]"
        )
        if not els:
            return ""
        raw_html = els[0].get_attribute("outerHTML")
        soup = BeautifulSoup(raw_html, "html.parser")

        if description_text_id == "div#j_id_58":
            elements = soup.select(
                f"{description_text_id} #j_id_5a div, {description_text_id} #j_id_5a pre,"
                f"{description_text_id} #j_id_5a p, {description_text_id} .ui-card-content p,"
                f" {description_text_id} ul"
            )
        else:
            elements = soup.select("p, pre, li, div.ui-card-content")

        all_texts = [element.get_text(strip=True) for element in elements]
        description_text_clean_code = (
            "\n".join(all_texts)
            .replace("&amp;", "&")
            .split("ui-button")[0]
            .split("Ambiance")[0]
        )
        print(f"\n🔷 Description Extracted:\n{description_text_clean_code}\n")
    except Exception as exc:
        print(f"❌ Failed to extract Description code: {exc}")

    return description_text_clean_code


def AI_response(
    description_text_clean_code: str,
    top_clean_code: str,
    bottom_clean_code: str,
    solution: str,
    ai_response_language: str,
) -> str:
    """Request Groq boilerplate completion for an extracted View Solution."""
    try:
        ai_generated_output = generate_code(
            description_text_clean_code,
            top_clean_code,
            bottom_clean_code,
            solution,
            ai_response_language,
        )
        print(f"\n🤖 AI Response:\n{ai_generated_output}\n")
        return ai_generated_output or ""
    except InvalidGroqKeyError:
        raise
    except Exception as exc:
        print(f"Failed to Generate solution by AI: {exc}")
        return ""
