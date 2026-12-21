"""SQLite attempt and outcome storage. Request and response bodies stay in memory."""

import json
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
CREATE TABLE IF NOT EXISTS routing_context (
    run_id TEXT PRIMARY KEY REFERENCES runs(id),
    strategy TEXT NOT NULL,
    pair_id TEXT,
    expected TEXT
);
CREATE TABLE IF NOT EXISTS vendor_reviews (
    run_id TEXT PRIMARY KEY REFERENCES runs(id),
    review_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS live_traffic (
    run_id TEXT PRIMARY KEY REFERENCES runs(id),
    pilot TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS traffic_pilot ON live_traffic(pilot);
CREATE UNIQUE INDEX IF NOT EXISTS pair_arm ON routing_context(pair_id, strategy);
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

    def begin_run(self, alias, data_class, mode, revision, strategy, pair=None, expected=None):
        run_id = new_id()
        with self.connection() as db:
            db.execute(
                """INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, 'running', NULL)""",
                (run_id, datetime.now(UTC).isoformat(timespec="milliseconds"), alias, revision,
                 data_class, mode),
            )
            db.execute("INSERT INTO routing_context VALUES (?, ?, ?, ?)", (run_id, strategy, pair, expected))
        return run_id

    def assign(self, run_id, workflow):
        with self.connection() as db:
            db.execute("UPDATE runs SET workflow=?, data_class=? WHERE id=?", (workflow.id, workflow.data_class, run_id))

    def track_adaptive(self, run_id, pilot):
        with self.connection() as db:
            db.execute("INSERT INTO live_traffic VALUES (?,?)", (run_id, pilot))

    def attempt(self, run_id, number, deployment, reason):
        with self.connection() as db:
            db.execute("UPDATE runs SET status='running' WHERE id=? AND status='awaiting_approval'", (run_id,))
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
                 {"demo": "simulated", "openai": "provider_reported", "embedded": "local_cpu"}[deployment.adapter] if usage else None,
                 usage.cost_nano(deployment) if usage else None, completion.provider_id if completion else None,
                 completion.provider_model if completion else None, run_id, number),
            )

    def finish(self, run_id, status, *, review=None):
        with self.connection() as db:
            if review is not None:
                # Publish the validated state and its evidence together. Neither
                # the packet nor the provider's raw response goes into SQLite.
                db.execute("INSERT INTO vendor_reviews VALUES (?, ?)", (run_id, json.dumps(review)))
            db.execute("UPDATE runs SET status=? WHERE id=?", (status, run_id))
        if getattr(self, "live", None):
            self.live.monitor(run_id)

    def receipt(self, run_id):
        """Return one run's metering and review state without provider or message payloads."""
        with self.connection() as db:
            db.execute("BEGIN")
            run = db.execute("""
                SELECT r.id AS run_id, r.workflow, coalesce(c.strategy, 'explicit') AS strategy,
                       r.policy_revision AS revision, r.status, r.outcome, r.mode
                FROM runs r LEFT JOIN routing_context c ON c.run_id=r.id
                WHERE r.id=?
            """, (run_id,)).fetchone()
            if run is None:
                return None
            attempts = [dict(row) for row in db.execute("""
                SELECT number, deployment, model, boundary, reason, status, usage_source,
                       input_tokens, output_tokens, cost_nano
                FROM attempts WHERE run_id=? ORDER BY number
            """, (run_id,))]

        # A known subtotal is not a total. A missing price need not hide token counts.
        receipt = dict(run, attempts=attempts)
        complete = attempts and run["status"] not in ("running", "interrupted", "awaiting_approval")
        for field in ("input_tokens", "output_tokens", "cost_nano"):
            values = [attempt[field] for attempt in attempts]
            receipt[field] = sum(values) if complete and None not in values else None
        return receipt

    def outcome(self, run_id, outcome, *, evidence_checked=False):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            run = db.execute("""SELECT r.status, r.outcome, v.review_json FROM runs r
                               LEFT JOIN vendor_reviews v ON v.run_id=r.id WHERE r.id=?""", (run_id,)).fetchone()
            if run is None:
                return "missing"
            if db.execute("""SELECT 1 FROM routing_context WHERE run_id=?
                          AND strategy IN ('trial_local','trial_baseline')""", (run_id,)).fetchone():
                return "trial_review"
            if run["status"] != "validated" or outcome not in ("accepted", "rejected"):
                return "conflict"
            if run["outcome"] is not None:
                return "saved" if run["outcome"] == outcome else "conflict"
            # A validated evidence run always receives its review in the same
            # transaction. A pre-existing custom workflow can share its name.
            if outcome == "accepted" and run["review_json"] is not None:
                review = json.loads(run["review_json"])
                if review.get("evidence_status") != "ready_for_human_review":
                    return "evidence_missing"
                if evidence_checked is not True:
                    return "evidence_unchecked"
            db.execute("UPDATE runs SET outcome=? WHERE id=?", (outcome, run_id))
        if outcome == "rejected" and getattr(self, "live", None):
            self.live.monitor(run_id)
        return "saved"

    def dashboard(self, workflow=None, mode=None):
        where = "WHERE (r.workflow=? OR ? IS NULL) AND (r.mode=? OR ? IS NULL)"
        args = (workflow, workflow, mode, mode)
        with self.connection() as db:
            db.execute("BEGIN")
            # Trials are billable experiments, not two completed business tasks.
            # Retain them in history and expose their spend separately.
            regular = where + """ AND NOT EXISTS (SELECT 1 FROM routing_context tc
                WHERE tc.run_id=r.id AND tc.strategy IN ('trial_local','trial_baseline'))"""
            trials = db.execute(f"""
                SELECT count(*) AS attempts, count(a.cost_nano) AS priced, sum(a.cost_nano) AS cost_nano
                FROM runs r JOIN routing_context c ON c.run_id=r.id JOIN attempts a ON a.run_id=r.id
                {where} AND c.strategy IN ('trial_local','trial_baseline')
            """, args).fetchone()
            runs = db.execute(f"""
                SELECT count(*) AS runs, count(CASE WHEN r.status='validated' THEN 1 END) AS validated,
                count(CASE WHEN r.outcome='accepted' THEN 1 END) AS accepted,
                count(CASE WHEN r.outcome='rejected' THEN 1 END) AS rejected
                FROM runs r {regular}
            """, args).fetchone()
            attempts = db.execute(f"""
                SELECT count(*) AS attempts, count(a.input_tokens) AS measured, count(a.cost_nano) AS priced,
                sum(a.input_tokens) AS input_tokens, sum(a.output_tokens) AS output_tokens,
                sum(a.cached_input_tokens) AS cached_input_tokens, sum(a.cost_nano) AS cost_nano
                FROM attempts a JOIN runs r ON r.id=a.run_id {regular}
            """, args).fetchone()
            mix = db.execute(f"""
                SELECT a.deployment, count(*) AS attempts, sum(a.cost_nano) AS cost_nano
                FROM attempts a JOIN runs r ON r.id=a.run_id {regular}
                GROUP BY a.deployment ORDER BY attempts DESC, deployment
            """, args).fetchall()
            history = db.execute(f"""
                SELECT r.*, coalesce(c.strategy, 'explicit') AS strategy, c.pair_id FROM runs r
                LEFT JOIN routing_context c ON c.run_id=r.id {where} ORDER BY created_at DESC, id DESC LIMIT 40
            """, args).fetchall()
            recent_attempts = db.execute(f"""
                SELECT a.* FROM attempts a JOIN (
                    SELECT id FROM runs r {where} ORDER BY created_at DESC, id DESC LIMIT 40
                ) recent ON recent.id=a.run_id ORDER BY a.number
            """, args).fetchall()
            pairs = db.execute("""
                WITH recent AS (
                    SELECT c.pair_id, max(r.created_at) AS newest
                    FROM routing_context c JOIN runs r ON r.id=c.run_id
                    WHERE c.pair_id IS NOT NULL AND (? IS NULL OR c.expected=?) AND (? IS NULL OR r.mode=?)
                    GROUP BY c.pair_id ORDER BY newest DESC LIMIT 20
                )
                SELECT c.pair_id, c.expected, c.strategy, r.id, r.workflow, r.status, r.outcome,
                       r.policy_revision, r.created_at, count(a.number) AS calls,
                       CASE WHEN count(a.cost_nano)=count(a.number) AND count(a.number)>0
                            THEN sum(a.cost_nano) END AS cost_nano,
                       CASE WHEN count(a.input_tokens)=count(a.number) AND count(a.number)>0
                            THEN sum(a.input_tokens+a.output_tokens) END AS tokens,
                       CASE WHEN count(CASE WHEN a.number>0 THEN 1 END)>0
                             AND count(CASE WHEN a.number>0 THEN a.cost_nano END)=count(CASE WHEN a.number>0 THEN 1 END)
                            THEN sum(CASE WHEN a.number>0 THEN a.cost_nano END) END AS execution_cost_nano,
                       sum(a.latency_ms) AS dispatch_ms,
                       sum(CASE WHEN a.reason='workflow_classification' THEN a.cost_nano END) AS classifier_cost_nano,
                       group_concat(CASE WHEN a.number>0 THEN a.deployment END, ', ') AS deployments
                FROM recent JOIN routing_context c USING(pair_id) JOIN runs r ON r.id=c.run_id
                LEFT JOIN attempts a ON a.run_id=r.id
                GROUP BY c.run_id ORDER BY recent.newest DESC, c.pair_id, c.strategy
            """, (workflow, workflow, mode, mode)).fetchall()
        comparisons = {}
        for arm in pairs:
            pair = comparisons.setdefault(arm["pair_id"], {"id": arm["pair_id"], "expected": arm["expected"]})
            pair[arm["strategy"]] = dict(arm)
        by_run = {}
        for attempt in recent_attempts:
            by_run.setdefault(attempt["run_id"], []).append(dict(attempt))
        return {
            "comparisons": list(comparisons.values()),
            "trials": dict(trials),
            "totals": dict(runs) | dict(attempts), "mix": [dict(row) for row in mix],
            "runs": [dict(row) | {"attempts": by_run.get(row["id"], [])} for row in history],
        }
