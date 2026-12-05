@echo off
cd /d "%~dp0"
echo Installing ZeroRack dependencies...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo Installation failed. Make sure Python 3.10+ is installed and added to PATH.
    pause
    exit /b 1
)
echo.
echo Installation complete! Starting ZeroRack...
start "" pythonw frontend.py
