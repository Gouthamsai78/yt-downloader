@echo off
rem Double-click on a Windows PC to build dist\YTDownloader.exe (needs Python 3.11+ installed with "Add python.exe to PATH")
cd /d "%~dp0"
python -m venv .venv-win || goto fail
.venv-win\Scripts\python -m pip install -r requirements.txt pyinstaller pillow || goto fail
.venv-win\Scripts\python build.py || goto fail
echo.
echo Done: dist\YTDownloader.exe
pause
exit /b 0
:fail
echo.
echo BUILD FAILED - copy the error text above and send it.
pause
exit /b 1
