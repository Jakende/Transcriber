@echo off
setlocal
rem Use the interpreter selected by setup-python, even with newer launchers installed.
if defined pythonLocation (
    "%pythonLocation%\python.exe" -m venv .venv
) else (
    py -3.11 -m venv .venv
)
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -c "import sys; print(sys.version); sys.exit(0 if sys.version_info[:2] == (3, 11) and sys.maxsize > 2**32 else 1)"
exit /b %errorlevel%
