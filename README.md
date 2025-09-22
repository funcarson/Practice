# Daily Task Tracker

Simple Flask app to create daily work tasks and check them off.

Requirements
- Python 3.8+
- Install dependencies from `requirements.txt`.

Setup (PowerShell)
```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Run
```powershell
# from the repo root
$env:FLASK_APP = 'app.py'; flask run
```

Run tests
```powershell
# ensure virtualenv activated
pip install -r requirements.txt
pytest -q
```# Practice

Scheduler and manual reset
- The app can run a background job that resets daily tasks at 9:30 AM Mountain Time (MTN) every day.
- The scheduler uses APScheduler; it starts automatically when you run `python app.py` (not when running tests).
- You can trigger a reset manually by making a POST request to `/reset-now` (returns 204 on success).

Example manual reset (PowerShell):
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5000/reset-now
```