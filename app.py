from flask import Flask, render_template, request, redirect, url_for
import json
import threading
import os
from datetime import datetime, time, timezone, timedelta
try:
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger
    _have_aps = True
except Exception:
    BackgroundScheduler = None
    CronTrigger = None
    _have_aps = False

# ZoneInfo may require the 'tzdata' package on some systems (Windows). Try to
# construct the real zone and fall back to a fixed-offset timezone if it's not
# available so tests and runtime don't crash.
try:
    from zoneinfo import ZoneInfo  # type: ignore
    _use_zoneinfo = True
except Exception:
    ZoneInfo = None
    _use_zoneinfo = False

# storage
DATA_FILE = os.path.join(os.path.dirname(__file__), 'tasks.json')
DELETED_FILE = os.path.join(os.path.dirname(__file__), 'tasks_deleted.json')
lock = threading.Lock()
app = Flask(__name__)
app.DATA_FILE = DATA_FILE
app.DELETED_FILE = DELETED_FILE

# helper to allow deterministic tests by monkeypatching app.now_utc
def now_utc():
    return datetime.now(timezone.utc)
app.now_utc = now_utc


# Mountain time zone (handles standard/daylight automatically)
if _use_zoneinfo:
    try:
        MTN = ZoneInfo('America/Denver')
    except Exception:
        # fallback to fixed offset of -7 hours (approx Mountain time)
        MTN = timezone(timedelta(hours=-7))
else:
    MTN = timezone(timedelta(hours=-7))

# expose MTN on app for tests
app.MTN = MTN

def _data_file_path():
    # prefer app attribute (tests may override), fall back to module constant
    return getattr(app, 'DATA_FILE', DATA_FILE)


def _deleted_file_path():
    return getattr(app, 'DELETED_FILE', DELETED_FILE)

def _data_file_path():
    # prefer app attribute (tests may override), fall back to module constant
    return getattr(app, 'DATA_FILE', DATA_FILE)


def load_tasks():
    path = _data_file_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return []

def save_tasks(tasks):
    path = _data_file_path()
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(tasks, f, indent=2, ensure_ascii=False)


def load_deleted():
    path = _deleted_file_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return []


def save_deleted(deleted):
    path = _deleted_file_path()
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(deleted, f, indent=2, ensure_ascii=False)


def push_deleted(task):
    deleted = load_deleted()
    deleted.append(task)
    save_deleted(deleted)


def pop_deleted():
    deleted = load_deleted()
    if not deleted:
        return None
    item = deleted.pop()
    save_deleted(deleted)
    return item


def reset_daily_tasks_if_needed(tasks):
    """Reset 'done' on daily tasks if current MTN time is after 9:30 AM

    We store 'last_done_at' as ISO UTC when a task was marked done. If the
    last_done_at is before today's reset time and now is after reset time,
    we clear done for daily tasks.
    """
    # determine current MTN date/time
    now = app.now_utc()
    now_mtn = now.astimezone(MTN)
    reset_time_mtn = datetime.combine(now_mtn.date(), time(9, 30), tzinfo=MTN)

    # If it's before reset time, nothing to do
    if now_mtn < reset_time_mtn:
        return tasks

    # For each daily task, if last_done_at is before today's reset time, clear it
    for t in tasks:
        if t.get('type') == 'daily' and t.get('done'):
            last_done = t.get('last_done_at')
            if not last_done:
                # If no timestamp, conservatively clear
                t['done'] = False
            else:
                try:
                    last_done_dt = datetime.fromisoformat(last_done)
                    # if last_done_dt in MTN is before reset_time_mtn, then clear
                    if last_done_dt.astimezone(MTN) < reset_time_mtn:
                        t['done'] = False
                except Exception:
                    t['done'] = False
    return tasks

def next_id(tasks):
    if not tasks:
        return 1
    return max(t.get('id', 0) for t in tasks) + 1


@app.route('/', methods=['GET'])
def index():
    tasks = load_tasks()
    tasks = reset_daily_tasks_if_needed(tasks)
    save_tasks(tasks)
    return render_template('index.html', tasks=tasks)


@app.route('/add', methods=['POST'])
def add():
    title = request.form.get('title', '').strip()
    task_type = request.form.get('type', 'one-time')
    if title:
        with lock:
            tasks = load_tasks()
            tasks.append({
                'id': next_id(tasks),
                'title': title,
                'done': False,
                'type': task_type,
                'last_done_at': None,
            })
            save_tasks(tasks)
    return redirect(url_for('index'))


@app.route('/toggle/<int:task_id>', methods=['POST'])
def toggle(task_id):
    with lock:
        tasks = load_tasks()
        for t in tasks:
            if t.get('id') == task_id:
                new_state = not t.get('done', False)
                t['done'] = new_state
                if new_state:
                    # record timestamp in ISO UTC
                    t['last_done_at'] = app.now_utc().isoformat()
                else:
                    t['last_done_at'] = None
                break
        save_tasks(tasks)
    return redirect(url_for('index'))


@app.route('/delete/<int:task_id>', methods=['POST'])
def delete(task_id):
    with lock:
        tasks = load_tasks()
        to_keep = []
        deleted_item = None
        for t in tasks:
            if t.get('id') == task_id:
                deleted_item = t
            else:
                to_keep.append(t)
        if deleted_item:
            push_deleted(deleted_item)
        save_tasks(to_keep)
    # If request is AJAX (fetch) it may expect JSON; simple redirect otherwise
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return ('', 204)
    return redirect(url_for('index'))


@app.route('/undo-delete', methods=['POST'])
def undo_delete():
    with lock:
        item = pop_deleted()
        if not item:
            return ('', 204)
        tasks = load_tasks()
        # ensure unique id
        item['id'] = next_id(tasks)
        tasks.append(item)
        save_tasks(tasks)
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return ('', 204)
    return redirect(url_for('index'))


def reset_daily_tasks():
    """Load tasks, apply reset logic, and save."""
    with lock:
        tasks = load_tasks()
        tasks = reset_daily_tasks_if_needed(tasks)
        save_tasks(tasks)


@app.route('/reset-now', methods=['POST'])
def reset_now():
    # manual endpoint to trigger reset immediately
    reset_daily_tasks()
    return ('', 204)


if __name__ == '__main__':
    # If APScheduler is available, schedule daily reset at 9:30 AM MTN.
    scheduler = None
    if _have_aps and not app.testing:
        try:
            scheduler = BackgroundScheduler()
            trigger = CronTrigger(hour=9, minute=30, timezone=MTN)
            scheduler.add_job(reset_daily_tasks, trigger, id='daily-reset')
            scheduler.start()
            print('Scheduler started: daily reset at 9:30 AM MTN')
        except Exception as e:
            print('Failed to start scheduler:', e)
    try:
        app.run(debug=True)
    finally:
        if scheduler:
            scheduler.shutdown(wait=False)
