cd /d %~dp0
call .venv\Scripts\activate.bat
start "" /b ".venv\Scripts\pythonw.exe" main.py >> log\d2.log 2>&1