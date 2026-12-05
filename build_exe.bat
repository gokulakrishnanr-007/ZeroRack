@echo off
cd /d "%~dp0"
echo Installing/checking PyInstaller...
python -m pip install pyinstaller
if errorlevel 1 (
    echo Failed to install PyInstaller.
    pause
    exit /b 1
)
echo Building ZeroRack bundle...
python -m PyInstaller --noconfirm --clean ZeroRack.spec
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
echo.
echo App bundle complete: dist\ZeroRack\ZeroRack.exe

set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
where iscc >nul 2>&1 && for /f "delims=" %%I in ('where iscc') do set "ISCC=%%I"

if defined ISCC (
    echo Building 1-click installer ZeroRack-Setup.exe...
    "%ISCC%" ZeroRackSetup.iss
    if errorlevel 1 (
        echo Installer build failed.
        pause
        exit /b 1
    )
    echo Installer complete: dist\ZeroRack-Setup.exe
) else (
    echo Inno Setup 6 not found; skipping ZeroRack-Setup.exe compilation.
)
pause
