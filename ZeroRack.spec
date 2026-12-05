# -*- mode: python ; coding: utf-8 -*-
import glob
import os
import torchvision
from PyInstaller.utils.hooks import collect_all

datas = [("zerorack.ico", "."), ("config.py", "."), ("apicall.py", "."), ("ui", "ui")]
binaries = []
_tv_dir = os.path.dirname(torchvision.__file__)
for _pattern in ("*.pyd", "*.dll"):
    for _path in glob.glob(os.path.join(_tv_dir, _pattern)):
        binaries.append((_path, "torchvision"))
hiddenimports = [
    "bot_bridge",
    "test_main",
    "login",
    "navigation",
    "solution_extractor",
    "ace_solver",
    "mfib_solver",
    "type_code",
    "captcha_solver",
    "apicall",
    "config",
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    # Selenium webdriver submodules (PyInstaller hook misses these)
    "selenium.webdriver",
    "selenium.webdriver.chrome",
    "selenium.webdriver.chrome.webdriver",
    "selenium.webdriver.chrome.options",
    "selenium.webdriver.chrome.service",
    "selenium.webdriver.edge",
    "selenium.webdriver.edge.webdriver",
    "selenium.webdriver.edge.options",
    "selenium.webdriver.edge.service",
    "selenium.webdriver.firefox",
    "selenium.webdriver.firefox.webdriver",
    "selenium.webdriver.firefox.options",
    "selenium.webdriver.firefox.service",
    "selenium.webdriver.remote",
    "selenium.webdriver.remote.webdriver",
    "selenium.webdriver.common",
    "selenium.webdriver.common.by",
    "selenium.webdriver.common.keys",
    "selenium.webdriver.common.action_chains",
    "selenium.webdriver.support",
    "selenium.webdriver.support.ui",
    "selenium.webdriver.support.expected_conditions",
    "selenium.webdriver.support.wait",
]

for pkg in ("webview", "easyocr"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["frontend.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pyarrow", "pandas", "matplotlib", "tkinter",
        "pygame", "IPython", "jupyter", "notebook",
        "tensorboard",
    ],
    noarchive=False,
)
# Python 3.12.0 code.replace() in PYZ corrupts module-level locals in PEP 709 modules;
# hook-torch already copies torch/_numpy/_ufuncs.py onto disk in _internal/torch/_numpy/.
a.pure = [x for x in a.pure if x[0] != "torch._numpy._ufuncs"]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ZeroRack",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="zerorack.ico",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ZeroRack",
)
