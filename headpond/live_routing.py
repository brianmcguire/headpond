"""Operator-controlled, paired evaluation for versioned real-model workflows.

Only a pilot's explicitly approved threshold can change. Persist decisions and
metering, never the comparison prompt or either response. Publish state and
policy in one SQLite transaction under the designer's publication lock.
"""

from copy import deepcopy
from dataclasses import replace
import hmac
import json
import unicodedata

from . import live_trials
from .ledger import new_id
from .preview import parse_limit
from .router import RequestError


SCHEMA = """
CREATE TABLE IF NOT EXISTS live_pairs (
    id TEXT PRIMARY KEY, pilot TEXT NOT NULL, sample_mac BLOB NOT NULL,
    local_id TEXT REFERENCES runs(id), baseline_id TEXT REFERENCES runs(id),
    reviewed INTEGER NOT NULL DEFAULT 0,
    UNIQUE(pilot, sample_mac)
);
CREATE TABLE IF NOT EXISTS live_events (
    seq INTEGER PRIMARY KEY, seed TEXT NOT NULL, workflow TEXT NOT NULL,
    pilot TEXT NOT NULL, revision TEXT NOT NULL, event TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS live_history ON live_events(seed,workflow,seq);
"""
FIELDS = {
    "enable": {"target", "min_pairs", "min_acceptance", "min_savings", "max_estimate_usd", "enabled"},
    "preview": {"text"}, "compare": {"text", "confirm"},
    "review": {"pair_id", "local", "baseline"}, "stop": set(), "rollback": set(),
}


def require(condition, message, code="invalid_pilot", status=409):
    if not condition:
        raise RequestError(code, message, status)


def settings(body, workflow):
    issue = live_trials.problem(workflow)
    require(not issue, issue, "ineligible_workflow")
    base = workflow.complexity_characters
    require(body["enabled"] is True, "Confirm authorization for one automatic policy change.")
    for key, low, high in (("target", base + 1, 32000), ("min_pairs", 10, 500),
                           ("min_acceptance", 90, 100), ("min_savings", 10, 100)):
        number = body[key]
        require(type(number) is int and low <= number <= high,
                f"Enter an integer from {low} to {high} for {key}.", "invalid_setting", 400)
    require(parse_limit(body["max_estimate_usd"]) > 0, "Enter a positive comparison estimate limit.")
    return dict({k: body[k] for k in FIELDS["enable"] if k != "enabled"},
                base=base, id=new_id(), mode="learning")


def metrics(db, pilot):
    """Accepted cost includes rejected outputs on the same reviewed pairs."""
    rows = db.execute("""
        SELECT l.outcome AS local, b.outcome AS baseline,
               la.cost_nano AS lc, ba.cost_nano AS bc
        FROM live_pairs p JOIN runs l ON l.id=p.local_id JOIN runs b ON b.id=p.baseline_id
        JOIN attempts la ON la.run_id=l.id AND la.number=1
        JOIN attempts ba ON ba.run_id=b.id AND ba.number=1
        WHERE p.pilot=? AND p.reviewed=1""", (pilot,)).fetchall()

    def arm(label, cost):
        accepted = sum(row[label] == "accepted" for row in rows)
        total = sum(row[cost] for row in rows) if rows and all(row[cost] is not None for row in rows) else None
        return dict(accepted=accepted, rate=round(100 * accepted / len(rows), 2) if rows else None,
                    total_nano=total, per_nano=total / accepted if accepted and total is not None else None)

    local, baseline = arm("local", "lc"), arm("baseline", "bc")
    savings = None
    if baseline["per_nano"] and local["per_nano"] is not None:
        savings = round(100 * (1 - local["per_nano"] / baseline["per_nano"]), 2)
    return dict(pairs=len(rows), local=local, baseline=baseline, savings=savings)


def hold(config, stats):
    """Use integer comparisons. Rounded display percentages never decide a promotion."""
    count = stats["pairs"]
    local, baseline = stats["local"], stats["baseline"]
    if count < config["min_pairs"]:
        return f"Review {config['min_pairs'] - count} more paired examples."
    if local["accepted"] * 100 < config["min_acceptance"] * count:
        return "The private model is below the acceptance requirement."
    if local["accepted"] < baseline["accepted"]:
        return "The private model must match or exceed baseline acceptance."
    if not baseline["accepted"] or not baseline["total_nano"] or local["total_nano"] is None:
        return "Both models need accepted results and a priced, positive baseline."
    if (100 * local["total_nano"] * baseline["accepted"] >
            (100 - config["min_savings"]) * baseline["total_nano"] * local["accepted"]):
        return "The private model has not met the required savings per accepted result."
    return None


class LiveRouting:
    def __init__(self, designer, operator_limit):
        self.designer = designer
        self.ledger = designer.ledger
        self.limit = operator_limit
        self.busy = set()
        with self.ledger.connection() as db:
            db.executescript(SCHEMA)
        self.recover()

    def pilots(self):
        return self.designer.document.get("routing_pilots", {})

    def event(self, db, name, pilot, message, revision=None):
        db.execute("""INSERT INTO live_events(seed,workflow,pilot,revision,event) VALUES (?,?,?,?,?)""",
                   (self.designer.key, name, pilot["id"], revision or self.designer.active.revision, message))

    def publish(self, db, name, pilot, mode, message):
        # Caller holds designer.lock. Commit the associated human decisions before
        # exposing this revision to HTTP handlers. No upstream calls under the lock.
        d = self.designer
        doc = deepcopy(d.document)
        configs = doc.setdefault("routing_pilots", {})
        if mode == "off":
            del configs[name]
        else:
            configs[name] = dict(pilot, mode=mode)
        doc["workflows"][name]["complexity_characters"] = pilot["target"] if mode == "active" else pilot["base"]
        doc["revision"] = "route-" + new_id()[:16]
        policy = d.compile(doc)
        self.event(db, name, pilot, message, policy.revision)
        d.record(db, policy.revision, f"{name} · {message}", json.dumps(doc, allow_nan=False))
        db.commit()
        d.document, d.active = doc, policy

    def recover(self):
        with self.designer.lock, self.ledger.connection() as db:
            for name, cfg in list(self.pilots().items()):
                w = self.designer.active.workflows[name]
                issue = live_trials.problem(replace(w, complexity_characters=cfg["base"]))
                if self.designer.disabled or not self.designer.token or issue:
                    self.publish(db, name, cfg, "off", "Restored the original rule. Check operator access and models.")
                elif cfg["mode"] == "active":
                    failed = db.execute("""
                        SELECT t.run_id FROM live_traffic t JOIN runs r ON r.id=t.run_id
                        LEFT JOIN attempts a ON a.run_id=t.run_id AND a.number=1
                        WHERE t.pilot=? AND (r.outcome='rejected' OR r.status!='validated'
                              OR a.status!='validated' OR a.cost_nano IS NULL) LIMIT 1""", (cfg["id"],)).fetchone()
                    if failed:
                        self.rollback(db, name, cfg, failed[0])
                elif cfg["mode"] == "learning" and self.pending(db, cfg):
                    self.publish(db, name, cfg, "paused", "Restart before review. Stop and restart the pilot.")

    @staticmethod
    def pending(db, cfg):
        return db.execute("SELECT 1 FROM live_pairs WHERE pilot=? AND reviewed=0 LIMIT 1",
                          (cfg["id"],)).fetchone() is not None

    def catalog(self):
        with self.designer.lock, self.ledger.connection() as db:
            return self.snapshot(db)

    def snapshot(self, db):
        d = self.designer
        items = []
        for name, w in d.active.workflows.items():
            cfg = self.pilots().get(name)
            mode = cfg["mode"] if cfg else "off"
            base = cfg["base"] if cfg else w.complexity_characters
            problem = live_trials.problem(replace(w, complexity_characters=base))
            history = [dict(row) for row in db.execute("""SELECT created_at,event,revision,pilot
                        FROM live_events WHERE seed=? AND workflow=? ORDER BY seq DESC LIMIT 30""",
                        (d.key, name))]
            stats = metrics(db, cfg["id"] if cfg else history[0]["pilot"] if history else None)
            pending = mode == "learning" and self.pending(db, cfg)
            reason = history[0]["event"] if history else "No automatic changes enabled."
            if mode == "learning":
                reason = ("Comparison running." if name in self.busy else
                          "Review both outputs together." if pending else hold(cfg, stats))
            if mode == "active":
                reason = "Monitoring the expanded local route. A failure or rejection restores the prior cutoff."
            items.append(dict(id=name, label=w.label, data_class=w.data_class, validator=w.validator,
                              sample=w.sample, threshold=w.complexity_characters, base=base,
                              routes=[dict(deployment=r.id, model=r.model, boundary=r.boundary) for r in w.routes],
                              mode=mode, problem=problem, pending=pending, reason=reason, history=history, stats=stats,
                              target=cfg["target"] if cfg else None, min_pairs=cfg["min_pairs"] if cfg else 10,
                              min_savings=cfg["min_savings"] if cfg else 10,
                              min_acceptance=cfg["min_acceptance"] if cfg else 90,
                              max_estimate_usd=cfg["max_estimate_usd"] if cfg else "0.01"))
        return dict(seed=d.key, revision=d.active.revision, workflows=items)

    def act(self, action, body):
        require(action in FIELDS and set(body) == FIELDS[action] | {"workflow", "revision", "seed"},
                "Supply the required fields for this operation.", "invalid_operation", 400)
        d, name = self.designer, body["workflow"]
        with d.lock, self.ledger.connection() as db:
            d.check_revision(body)
            policy = d.active
            require(isinstance(name, str) and name in policy.workflows, "Choose a workflow.", "unknown_workflow", 404)
            cfg = self.pilots().get(name)
            require(name not in self.busy, "A comparison is already running.", "busy")
            if action == "enable":
                require(not cfg, "Stop or roll back the current pilot before starting another.")
                cfg = settings(body, policy.workflows[name])
                message = (f"Enabled one change from {cfg['base']} to {cfg['target']} characters after "
                           f"{cfg['min_pairs']} pairs, {cfg['min_acceptance']}% acceptance and {cfg['min_savings']}% savings.")
                self.publish(db, name, cfg, "learning", message)
                return self.snapshot(db)
            require(cfg is not None, "Enable this workflow first.")
            mode = cfg["mode"]
            if action in ("stop", "rollback"):
                require((action == "rollback") == (mode == "active"), "Refresh to check the current route.")
                self.publish(db, name, cfg, "off", "Operator restored the original cutoff." if mode == "active"
                             else "Operator stopped the pilot.")
                return self.snapshot(db)
            require(mode == "learning", "This workflow is not collecting comparisons.")
            if action == "review":
                self.review(db, name, cfg, body)
                return self.snapshot(db)
            require(not self.pending(db, cfg), "Review the pending comparison first.", "review_pending")
            args = (name, body["text"], cfg["target"], parse_limit(cfg["max_estimate_usd"]), self.limit)
            plan = live_trials.quote(policy, *args)
            if action == "preview":
                return plan
            require(body["confirm"] is True, "Confirm both potentially billable calls.", "confirm_required", 400)
            sample = " ".join(unicodedata.normalize("NFKC", body["text"]).casefold().split())
            mac = hmac.digest(d.token.encode(), (cfg["id"] + sample).encode(), "sha256")
            require(not db.execute("SELECT 1 FROM live_pairs WHERE pilot=? AND sample_mac=?",
                                   (cfg["id"], mac)).fetchone(), "Use a different example.", "duplicate_sample")
            pair = new_id()
            db.execute("INSERT INTO live_pairs(id,pilot,sample_mac) VALUES (?,?,?)", (pair, cfg["id"], mac))
            db.commit()
            self.busy.add(name)
        try:
            result = live_trials.execute(policy, self.ledger, *args)
            with d.lock, self.ledger.connection() as db:
                local, baseline = result["local"], result["baseline"]
                db.execute("UPDATE live_pairs SET local_id=?,baseline_id=? WHERE id=?",
                           (local["run_id"], baseline["run_id"], pair))
                failed = any(arm["error"] or arm["receipt"]["cost_nano"] is None for arm in (local, baseline))
                if failed:
                    self.publish(db, name, cfg, "paused", "Comparison failed validation or metering. Check receipts and stop the pilot.")
                else:
                    self.event(db, name, cfg, f"Comparison {pair[:8]} ready for review.")
                return dict(result, pair_id=pair, paused=failed, revision=d.active.revision)
        finally:
            with d.lock:
                self.busy.discard(name)

    def review(self, db, name, cfg, body):
        require(isinstance(body["pair_id"], str) and
                all(body[arm] in ("accepted", "rejected") for arm in ("local", "baseline")),
                "Review both outputs.", "invalid_review", 400)
        db.execute("BEGIN IMMEDIATE")
        pair = db.execute("SELECT * FROM live_pairs WHERE id=? AND pilot=? AND reviewed=0",
                          (body["pair_id"], cfg["id"])).fetchone()
        require(pair and pair["local_id"] and pair["baseline_id"], "This comparison is unavailable or already reviewed.")
        for arm in ("local", "baseline"):
            updated = db.execute("""UPDATE runs SET outcome=? WHERE id=? AND outcome IS NULL AND status='validated'
                                  AND EXISTS(SELECT 1 FROM routing_context c WHERE c.run_id=runs.id AND c.strategy=?)""",
                                 (body[arm], pair[arm + "_id"], "trial_" + arm))
            require(updated.rowcount == 1, "Only a validated, unreviewed pair can be accepted.")
        db.execute("UPDATE live_pairs SET reviewed=1 WHERE id=?", (pair["id"],))
        stats = metrics(db, cfg["id"])
        self.event(db, name, cfg, f"Pair {stats['pairs']} reviewed · private {body['local']}, baseline {body['baseline']}.")
        if not hold(cfg, stats):
            self.publish(db, name, cfg, "active", f"Automatically raised cutoff from {cfg['base']} to {cfg['target']} "
                         f"after {stats['pairs']} pairs at {stats['savings']}% lower cost per accepted result.")

    def rollback(self, db, name, cfg, run_id):
        self.publish(db, name, cfg, "off",
                     f"Automatic rollback to {cfg['base']} characters after run {run_id}.")

    def monitor(self, run_id):
        """Guard only work whose first route changed in this specific pilot."""
        if not self.pilots():
            return
        with self.designer.lock, self.ledger.connection() as db:
            row = db.execute("""
                SELECT r.workflow,t.pilot FROM live_traffic t JOIN runs r ON r.id=t.run_id
                LEFT JOIN attempts a ON a.run_id=t.run_id AND a.number=1
                WHERE t.run_id=? AND (r.outcome='rejected' OR r.status!='validated'
                      OR a.status!='validated' OR a.cost_nano IS NULL)""", (run_id,)).fetchone()
            if row:
                cfg = self.pilots().get(row["workflow"])
                if cfg and cfg["id"] == row["pilot"] and cfg["mode"] == "active":
                    self.rollback(db, row["workflow"], cfg, run_id)
