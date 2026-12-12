"""SkillRack authentication and initial navigation to Code Tutor."""

from __future__ import annotations

import os

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

import config


class LoginFailedError(Exception):
    """Raised when SkillRack rejects credentials or login fails to reach the dashboard."""


def standard_navigation(driver, level: str | None = None) -> None:
    lvl = (level or os.environ.get("BOT_LEVEL_CHOICE", "1")).strip()
    if lvl not in {"1", "2", "3", "4", "5", "6"}:
        lvl = "1"

    WebDriverWait(driver, 8).until(
        EC.element_to_be_clickable((By.XPATH, "//a[@href='/faces/ui/profile.xhtml']"))
    ).click()
    WebDriverWait(driver, 8).until(
        EC.element_to_be_clickable((By.XPATH, "//a[@href='/faces/candidate/trackshome.xhtml']"))
    ).click()
    try:
        WebDriverWait(driver, 8).until(
            EC.element_to_be_clickable(
                (By.CSS_SELECTOR, f"a[href='/faces/candidate/lev{lvl}.xhtml'], a[href*='lev{lvl}.xhtml']")
            )
        ).click()
    except TimeoutException as exc:
        raise LoginFailedError(
            f"Level {lvl} is not available or unlocked on this SkillRack account."
        ) from exc
    WebDriverWait(driver, 8).until(
        EC.element_to_be_clickable(
            (By.XPATH, "//a[@href='/faces/candidate/codeprogramgroup.xhtml?gt=CODETUTOR']")
        )
    ).click()

    print(f"✅ Navigated to Level {lvl} Language page successfully.")


def login(driver, overlay) -> None:
    """Log into SkillRack with configured credentials and navigate to Code Tutor."""
    login_id = (config.LOGIN_ID or "").strip()
    login_password = config.LOGIN_PASSWORD or ""

    if not login_id or not login_password:
        raise LoginFailedError("SkillRack Login ID or Password is empty.")

    driver.get("https://www.skillrack.com/faces/candidate/tutorprogram.xhtml")
    overlay.set_status("⚡ Logging in Progress...")
    print("⚡ Logging in...")

    WebDriverWait(driver, 8).until(EC.presence_of_element_located((By.NAME, "j_username")))

    driver.find_element(By.NAME, "j_username").send_keys(login_id)
    driver.find_element(By.NAME, "j_password").send_keys(login_password)
    driver.find_element(By.CSS_SELECTOR, "input.ui.button.primary").click()

    try:
        WebDriverWait(driver, 8).until(
            EC.presence_of_element_located((By.XPATH, "//a[@href='/faces/ui/profile.xhtml']"))
        )
    except TimeoutException as exc:
        body_text = ""
        try:
            body_text = driver.find_element(By.TAG_NAME, "body").text
        except Exception:
            pass
        if "invalid" in body_text.lower() or driver.find_elements(By.NAME, "j_username"):
            overlay.set_status("❌ Invalid Login")
            raise LoginFailedError(
                "SkillRack login failed. Check your Login ID and Password in the Account tab."
            ) from exc
        raise

    print("🔥 Logged in successfully.")
    standard_navigation(driver)
