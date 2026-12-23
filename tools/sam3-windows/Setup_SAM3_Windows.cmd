@echo off
setlocal
cd /d "%~dp0"
echo DCPS 2.3.2 - optional local SAM 3 Transformers environment
echo.
echo This ONLY installs Python libraries in a separate U1-SAM3 environment.
echo Model weights will NOT be downloaded or copied.
echo ComfyUI will NOT be changed.
echo Requires installed Python 3.12 x64 and a compatible NVIDIA driver.
echo Downloads may be several GB.
choice /C YN /M "Proceed with library installation"
if errorlevel 2 goto cancel
set "ROOT=%USERPROFILE%\U1-SAM3"
set "ENV=%ROOT%\.venv"
set "PY=%ENV%\Scripts\python.exe"
if not exist "%PY%" (
  py -3.12 -c "import struct; assert struct.calcsize('P')==8"
  if errorlevel 1 goto pythonmissing
  py -3.12 -m venv "%ENV%"
  if errorlevel 1 goto fail
)
"%PY%" -c "import sys,struct; assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8; print(sys.version)"
if errorlevel 1 goto fail
"%PY%" -m pip install --upgrade pip
if errorlevel 1 goto fail
"%PY%" -m pip install torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu128
if errorlevel 1 goto fail
"%PY%" -m pip install "transformers==5.3.0" "numpy>=1.26,<3" "pillow>=10" safetensors
if errorlevel 1 goto fail
"%PY%" -I "%~dp0check_sam3.py" --runtime-only
if errorlevel 1 goto fail
echo.
echo SUCCESS. In Blender, set Python for SAM 3 to:
echo %PY%
echo Set SAM 3 model folder to your existing model directory.
echo To check local model files, run Check_SAM3.cmd.
pause
exit /b 0
:pythonmissing
echo Python 3.12 x64 is missing. Install it from python.org or WinGet and retry.
goto fail
:cancel
echo Cancelled. No changes were made by this script.
pause
exit /b 0
:fail
echo.
echo Setup stopped. Check the first error above. No model weights were downloaded.
pause
exit /b 1
