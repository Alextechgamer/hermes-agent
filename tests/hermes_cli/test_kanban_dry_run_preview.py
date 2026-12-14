"""A kanban dispatch dry run is a preview: it must not signal live workers
or change task state (R012).

Before the fix, ``dispatch_once(dry_run=True)`` ran the full maintenance
pass (reclaim, orphan reconciliation, crash detection, max-runtime
enforcement, promotion) before reaching the dry-run branch, so previewing
a dispatch could SIGTERM an overdue worker and requeue its task.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


def _snapshot(conn):
    return {
        table: [tuple(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]
        for table in ("tasks", "task_runs", "task_events")
    }


def _overdue_running_task(conn) -> str:
    tid = kb.create_task(
        conn, title="long job", assignee="worker", max_runtime_seconds=1,
    )
    kb.claim_task(conn, tid)
    kb._set_worker_pid(conn, tid, os.getpid())
    old_started = int(time.time()) - 30
    with kb.write_txn(conn):
        conn.execute("UPDATE tasks SET started_at = ? WHERE id = ?", (old_started, tid))
        conn.execute(
            "UPDATE task_runs SET started_at = ? "
            "WHERE id = (SELECT current_run_id FROM tasks WHERE id = ?)",
            (old_started, tid),
        )
    return tid


def test_dry_run_reports_timeout_without_signalling_or_writing(kanban_home, monkeypatch):
    signals: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: signals.append((pid, sig)))
    # If anything did try to terminate the worker, don't wait on it.
    monkeypatch.setattr(kb, "_pid_alive", lambda pid: False)

    conn = kb.connect()
    try:
        tid = _overdue_running_task(conn)
        before = _snapshot(conn)

        result = kb.dispatch_once(
            conn, spawn_fn=lambda *a, **k: pytest.fail("dry run spawned"),
            dry_run=True,
        )

        assert result.timed_out == [tid]
        assert signals == []
        assert _snapshot(conn) == before
        assert kb.get_task(conn, tid).status == "running"
    finally:
        conn.close()


def test_real_tick_still_enforces_max_runtime(kanban_home, monkeypatch):
    signals: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: signals.append((pid, sig)))
    # Worker counts as alive (so crash detection leaves it alone) until it
    # has been signalled, then as gone (so the SIGTERM grace poll ends).
    monkeypatch.setattr(kb, "_pid_alive", lambda pid: not signals)

    conn = kb.connect()
    try:
        tid = _overdue_running_task(conn)

        # max_spawn=0: run the maintenance pass but spawn nothing.
        result = kb.dispatch_once(
            conn, spawn_fn=lambda *a, **k: None, max_spawn=0,
        )

        assert result.timed_out == [tid]
        assert signals and signals[0][0] == os.getpid()
        assert kb.get_task(conn, tid).status != "running"
        assert any(e.kind == "timed_out" for e in kb.list_events(conn, tid))
    finally:
        conn.close()
