@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0Lancer-VCam.ps1"
if errorlevel 1 (
    echo.
    echo Verifiez le message ci-dessus avant de relancer.
    pause
    exit /b 1
)
echo.
pause
