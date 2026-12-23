@echo off
setlocal
cd /d "%~dp0"
set "PY=%USERPROFILE%\U1-SAM3\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Separate Python environment not found. Run Setup_SAM3_Windows.cmd first.
  pause
  exit /b 1
)
set /p "MODEL=Enter full local SAM 3 folder or model.safetensors path: "
"%PY%" -I "%~dp0check_sam3.py" "%MODEL%"
if errorlevel 1 (
  echo Check failed. See first error above.
) else (
  echo Check passed. This does not load model weights or run inference.
)
pause
