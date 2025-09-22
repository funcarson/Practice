import os
import json
import tempfile

import pytest

from app import app, DATA_FILE, save_tasks


@pytest.fixture(autouse=True)
def tmp_tasks_file(monkeypatch, tmp_path):
    # Redirect DATA_FILE to a temporary file for tests
    tmp = tmp_path / "tasks.json"
    tmp.write_text('[]')
    # set attribute directly on the imported app object for reliability
    monkeypatch.setattr(app, 'DATA_FILE', str(tmp))
    yield


def test_add_and_toggle(client):
    # Add a task
    resp = client.post('/add', data={'title': 'Test Task'}, follow_redirects=True)
    assert resp.status_code == 200
    # Ensure task saved
    with open(app.DATA_FILE, 'r', encoding='utf-8') as f:
        tasks = json.load(f)
    assert len(tasks) == 1
    assert tasks[0]['title'] == 'Test Task'
    assert tasks[0]['done'] is False

    # Toggle task
    task_id = tasks[0]['id']
    resp = client.post(f'/toggle/{task_id}', follow_redirects=True)
    assert resp.status_code == 200
    with open(app.DATA_FILE, 'r', encoding='utf-8') as f:
        tasks = json.load(f)
    assert tasks[0]['done'] is True


def test_delete_and_daily_reset(monkeypatch, tmp_path, client):
    # use a fresh tasks file
    tmp = tmp_path / "tasks.json"
    tmp.write_text('[]')
    monkeypatch.setattr(app, 'DATA_FILE', str(tmp))

    # create a one-time and a daily task
    client.post('/add', data={'title': 'One-time', 'type': 'one-time'}, follow_redirects=True)
    client.post('/add', data={'title': 'Daily', 'type': 'daily'}, follow_redirects=True)

    with open(app.DATA_FILE, 'r', encoding='utf-8') as f:
        tasks = json.load(f)
    assert len(tasks) == 2

    # toggle daily task to done at a time before reset (e.g., 8:00 AM MTN)
    from datetime import datetime, time, timezone
    now = datetime.now(timezone.utc)
    mtn_now = now.astimezone(app.MTN)
    before_reset = mtn_now.replace(hour=8, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    monkeypatch.setattr(app, 'now_utc', lambda: before_reset)

    daily = next(t for t in tasks if t['type'] == 'daily')
    client.post(f"/toggle/{daily['id']}", follow_redirects=True)
    with open(app.DATA_FILE, 'r', encoding='utf-8') as f:
        tasks = json.load(f)
    daily = next(t for t in tasks if t['type'] == 'daily')
    assert daily['done'] is True
    assert daily['last_done_at'] is not None

    # simulate time: set app.now_utc to return a time after 9:30 AM MTN on the same day (10:00 AM MTN)
    mtn = before_reset.astimezone(app.MTN)
    after_reset = mtn.replace(hour=10, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    monkeypatch.setattr(app, 'now_utc', lambda: after_reset)

    # Visiting index should trigger reset for daily tasks
    client.get('/')
    with open(app.DATA_FILE, 'r', encoding='utf-8') as f:
        tasks = json.load(f)
    daily = next(t for t in tasks if t['type'] == 'daily')
    one_time = next(t for t in tasks if t['type'] == 'one-time')
    assert daily['done'] is False
    # one-time task should stay as-is (not toggled)
    assert one_time['done'] is False

    # test delete: delete the one-time task
    client.post(f"/delete/{one_time['id']}", follow_redirects=True)
    with open(app.DATA_FILE, 'r', encoding='utf-8') as f:
        tasks = json.load(f)
    assert len(tasks) == 1


def test_delete_and_undo(monkeypatch, tmp_path, client):
    tmp = tmp_path / "tasks.json"
    tmp.write_text('[]')
    monkeypatch.setattr(app, 'DATA_FILE', str(tmp))
    # ensure deleted storage separate
    tmp_del = tmp_path / "deleted.json"
    tmp_del.write_text('[]')
    monkeypatch.setattr(app, 'DELETED_FILE', str(tmp_del))

    # add a task and delete it
    client.post('/add', data={'title': 'ToDelete', 'type': 'one-time'}, follow_redirects=True)
    with open(app.DATA_FILE, 'r', encoding='utf-8') as f:
        tasks = json.load(f)
    assert len(tasks) == 1
    tid = tasks[0]['id']
    client.post(f"/delete/{tid}", follow_redirects=True)
    with open(app.DATA_FILE, 'r', encoding='utf-8') as f:
        tasks = json.load(f)
    assert len(tasks) == 0

    # undo delete
    client.post('/undo-delete', follow_redirects=True)
    with open(app.DATA_FILE, 'r', encoding='utf-8') as f:
        tasks = json.load(f)
    assert len(tasks) == 1
    assert tasks[0]['title'] == 'ToDelete'


@pytest.fixture
def client():
    app.config['TESTING'] = True
    with app.test_client() as c:
        yield c
