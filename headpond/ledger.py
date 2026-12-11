"""SQLite attempt and outcome storage. Request and response bodies stay in memory."""

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    workflow TEXT NOT NULL,
    policy_revision TEXT NOT NULL,
    data_class TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    outcome TEXT
);
CREATE TABLE IF NOT EXISTS attempts (
    run_id TEXT NOT NULL REFERENCES runs(id),
    number INTEGER NOT NULL,
    deployment TEXT NOT NULL,
    model TEXT NOT NULL,
    boundary TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL,
    latency_ms INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cached_input_tokens INTEGER,
    usage_source TEXT,
    cost_nano INTEGER,
    input_rate TEXT,
    output_rate TEXT,
    provider_id TEXT,
    PRIMARY KEY (run_id, number)
);
CREATE INDEX IF NOT EXISTS runs_workflow_created ON runs (workflow, created_at DESC);
"""


def new_id():
    return uuid4().hex


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            db.execute("UPDATE attempts SET status = 'interrupted' WHERE status = 'dispatching'")
            db.execute("UPDATE runs SET status = 'interrupted' WHERE status = 'running'")

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def begin(self, workflow, revision):
        run_id = new_id()
        with self.connection() as db:
            db.execute(
                """INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, 'running', NULL)""",
                (run_id, datetime.now(UTC).isoformat(timespec="milliseconds"), workflow.id, revision,
                 workflow.data_class, workflow.routes[0].adapter),
            )
        return run_id

    def attempt(self, run_id, number, deployment, reason):
        with self.connection() as db:
            db.execute(
                """INSERT INTO attempts
                (run_id, number, deployment, model, boundary, reason, status, input_rate, output_rate)
                VALUES (?, ?, ?, ?, ?, ?, 'dispatching', ?, ?)""",
                (run_id, number, deployment.id, deployment.model, deployment.boundary, reason,
                 str(deployment.input_rate) if deployment.input_rate is not None else None,
                 str(deployment.output_rate) if deployment.output_rate is not None else None),
            )

    def settle(self, run_id, number, status, latency_ms, deployment, completion=None):
        usage = completion.usage if completion else None
        with self.connection() as db:
            db.execute(
                """UPDATE attempts SET status=?, latency_ms=?, input_tokens=?, output_tokens=?,
                cached_input_tokens=?, usage_source=?, cost_nano=?, provider_id=?,
                model=coalesce(?, model)
                WHERE run_id=? AND number=?""",
                (status, latency_ms, usage.input_tokens if usage else None, usage.output_tokens if usage else None,
                 usage.cached_input_tokens if usage else None,
                 ("simulated" if deployment.adapter == "demo" else "provider_reported") if usage else None,
                 usage.cost_nano(deployment) if usage else None, completion.provider_id if completion else None,
                 completion.provider_model if completion else None, run_id, number),
            )

    def finish(self, run_id, status):
        with self.connection() as db:
            db.execute("UPDATE runs SET status=? WHERE id=?", (status, run_id))

    def outcome(self, run_id, outcome):
        with self.connection() as db:
            updated = db.execute(
                """UPDATE runs SET outcome=? WHERE id=? AND status='validated'
                AND (outcome IS NULL OR outcome=?)""", (outcome, run_id, outcome),
            )
            if updated.rowcount:
                return "saved"
            existing = db.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone()
            return "conflict" if existing else "missing"

    def dashboard(self, workflow=None, mode=None):
        where = "WHERE (r.workflow=? OR ? IS NULL) AND (r.mode=? OR ? IS NULL)"
        args = (workflow, workflow, mode, mode)
        with self.connection() as db:
            db.execute("BEGIN")
            runs = db.execute(f"""
                SELECT count(*) AS runs, count(CASE WHEN r.status='validated' THEN 1 END) AS validated,
                count(CASE WHEN r.outcome='accepted' THEN 1 END) AS accepted,
                count(CASE WHEN r.outcome='rejected' THEN 1 END) AS rejected
                FROM runs r {where}
            """, args).fetchone()
            attempts = db.execute(f"""
                SELECT count(*) AS attempts, count(a.input_tokens) AS measured, count(a.cost_nano) AS priced,
                sum(a.input_tokens) AS input_tokens, sum(a.output_tokens) AS output_tokens,
                sum(a.cached_input_tokens) AS cached_input_tokens, sum(a.cost_nano) AS cost_nano
                FROM attempts a JOIN runs r ON r.id=a.run_id {where}
            """, args).fetchone()
            mix = db.execute(f"""
                SELECT a.deployment, count(*) AS attempts, sum(a.cost_nano) AS cost_nano
                FROM attempts a JOIN runs r ON r.id=a.run_id {where}
                GROUP BY a.deployment ORDER BY attempts DESC, deployment
            """, args).fetchall()
            history = db.execute(f"""
                SELECT r.* FROM runs r {where} ORDER BY created_at DESC, id DESC LIMIT 40
            """, args).fetchall()
            recent_attempts = db.execute(f"""
                SELECT a.* FROM attempts a JOIN (
                    SELECT id FROM runs r {where} ORDER BY created_at DESC, id DESC LIMIT 40
                ) recent ON recent.id=a.run_id ORDER BY a.number
            """, args).fetchall()
        by_run = {}
        for attempt in recent_attempts:
            by_run.setdefault(attempt["run_id"], []).append(dict(attempt))
        return {
            "totals": dict(runs) | dict(attempts), "mix": [dict(row) for row in mix],
            "runs": [dict(row) | {"attempts": by_run.get(row["id"], [])} for row in history],
        }
