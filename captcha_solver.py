import time
import re
import numpy as np
import easyocr
from PIL import Image
from io import BytesIO
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException



import threading

reader = None
_reader_lock = threading.Lock()


def warmup(status_callback=None):
    """Initialize the EasyOCR reader on CPU on the main thread with progress."""
    return _get_reader(status_callback=status_callback)


def _get_reader(status_callback=None):
    global reader
    if reader is None:
        with _reader_lock:
            if reader is None:
                import os
                from pathlib import Path

                os.environ.setdefault("OMP_NUM_THREADS", "2")
                os.environ.setdefault("MKL_NUM_THREADS", "2")
                model_dir = Path(os.environ.get("EASYOCR_MODULE_PATH") or (Path.home() / ".EasyOCR")) / "model"
                has_models = (model_dir / "craft_mlt_25k.pth").exists() and (model_dir / "english_g2.pth").exists()
                if has_models:
                    if status_callback:
                        status_callback("Loading OCR models (50%)...")
                    print("[OCR 2/3] Loading cached EasyOCR models...", flush=True)
                else:
                    if status_callback:
                        status_callback("Downloading OCR models (first run)...")
                    print("[OCR 2/3] Downloading EasyOCR models (~98 MB, first run only)...", flush=True)
                reader = easyocr.Reader(
                    ["en"],
                    gpu=False,
                    verbose=not has_models,
                    download_enabled=not has_models,
                )
                if status_callback:
                    status_callback("OCR ready (100%)")
                print("[OCR 3/3] OCR engine ready.", flush=True)
    return reader


def _parse_equation(raw_text: str):
    cleaned = (
        raw_text.replace("×", "*")
        .replace("x", "*")
        .replace("X", "*")
        .replace("÷", "/")
        .replace("—", "-")
        .replace("–", "-")
        .replace("O", "0")
        .replace("o", "0")
        .replace("l", "1")
        .replace("I", "1")
    )
    return re.search(r"(\d+)\s*([\+\-\*/])\s*(\d+)", cleaned)


def solve_captcha(driver, img_element_id):
    """Solves the CAPTCHA automatically using EasyOCR."""
    print("🔐 Waiting for CAPTCHA...", flush=True)
    WebDriverWait(driver, 10).until(EC.presence_of_element_located((By.ID, "capval")))
    imgs = driver.find_elements(By.ID, img_element_id) or driver.find_elements(
        By.XPATH, "//input[@id='capval']/preceding::img"
    )
    if not imgs:
        raise RuntimeError("CAPTCHA image element not found on page.")
    img_element = imgs[-1]

    # Wait briefly for the CAPTCHA image to finish rendering instead of a blind sleep
    try:
        WebDriverWait(driver, 3).until(
            lambda d: d.execute_script(
                "return arguments[0].complete && arguments[0].naturalWidth > 0;", img_element
            )
        )
    except Exception:
        time.sleep(0.5)

    img_bytes = img_element.screenshot_as_png
    image = Image.open(BytesIO(img_bytes))

    print("🔍 Reading CAPTCHA...", flush=True)
    ocr_reader = _get_reader()
    image_np = np.array(image)
    extracted_text = " ".join(ocr_reader.readtext(image_np, detail=0)).strip()
    print("💨 Extracted Text:", extracted_text, flush=True)

    match = _parse_equation(extracted_text)
    if not match and image.width > 0 and image.height > 0:
        # Retry once with 2x upscaled grayscale for small/faint CAPTCHAs
        upscaled = image.convert("L").resize(
            (image.width * 2, image.height * 2), Image.Resampling.LANCZOS
        )
        extracted_text = " ".join(ocr_reader.readtext(np.array(upscaled), detail=0)).strip()
        print("💨 Retried Text:", extracted_text, flush=True)
        match = _parse_equation(extracted_text)

    if match:
        num1, operator, num2 = map(str.strip, match.groups())
        result = eval(f"{int(num1)} {operator} {int(num2)}")

        input_field = driver.find_element(By.ID, "capval")
        input_field.clear()
        input_field.send_keys(str(result))
        driver.find_element(By.ID, "proceedbtn").click()
        print("🎯 CAPTCHA solved successfully.", flush=True)
    else:
        raise RuntimeError(f"Could not extract a valid CAPTCHA equation from: {extracted_text!r}")


def monitor_Proceed_button_present(driver, element_checking_id, proceed_button_id):
    """Continuously checks if a specific div (element_id) exists every second.
    - If present, waits for `proceed_button_id`.
    - If suddenly disappears, throws an error.
    - Respects runtime Pause / Skip / Stop controls.
    """
    from type_code import RuntimeControlInterrupted, check_runtime_controls

    print("⏳ Waiting for proceed button appear...")
    while True:
        check_runtime_controls()
        try:
            # **Check if the element is present**
            element_checking = driver.find_elements(By.ID, element_checking_id) or driver.find_elements(By.XPATH, "//button[contains(.,'Run')]")

            if element_checking:
                try:
                    # **Wait briefly for the proceed button so Skip/Stop/Pause stay responsive**
                    proceed_button = WebDriverWait(driver, 1).until(EC.element_to_be_clickable((By.XPATH, f"//button[@id='{proceed_button_id}' or contains(.,'Proceed')]")))
                    print("🎉 Proceed button found,\n🎊 Program Completed Successfully...\n\n")
                    proceed_button.click()
                    break

                except TimeoutException:
                    continue
                
            else:
                print(f"❌ Element '{element_checking_id}' disappeared unexpectedly. Exiting...")
                raise RuntimeError(f"Element '{element_checking_id}' was expected but is no longer found.")

        except RuntimeControlInterrupted:
            raise
        except NoSuchElementException:
            print(f"⛔ Element '{element_checking_id}' not found. Retrying...")


