"""Bounded policy experiments for the public, simulated intake workflow."""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json

from . import providers, vendor
from .ledger import new_id
from .router import RequestError, plan_routes
from .vendor import PUBLIC
from .vendor_routing import LOCAL_FIRST, fixtures

BASE, TARGET = 400, 1200
MIN_REVIEWS, FLOOR, GAIN = 10, 90, 10
LOCAL, CLOUD = LOCAL_FIRST
PACKET = fixtures()["complex"]


def score(rows):
    """Charge all attempts to the first route. Never substitute zero for missing data."""
    accepted = sum(row["outcome"] == "accepted" for row in rows)
    complete = all(row["cost"] is not None and row["cost"] >= 0 for row in rows)
    spend = sum(row["cost"] for row in rows) if complete else None
    return dict(n=len(rows), accepted=accepted, total_nano=spend,
                per_nano=round(spend / accepted, 3) if complete and accepted else None,
                rate=round(100 * accepted / len(rows), 2) if rows else None)


def recommend(local, cloud):
    """Compare unrounded prices and acceptance rates at the threshold."""
    if min(local["n"], cloud["n"]) < MIN_REVIEWS:
        return f"Collect at least {MIN_REVIEWS} reviewed runs per route."
    if any(arm["per_nano"] is None for arm in (local, cloud)):
        return "Prices or accepted outcomes are missing."
    if 100 * local["accepted"] < FLOOR * local["n"]:
        return f"Local acceptance is below the {FLOOR}% floor."
    if (not cloud["total_nano"] or 100 * local["total_nano"] * cloud["accepted"] >
            (100 - GAIN) * cloud["total_nano"] * local["accepted"]):
        return f"The local route needs at least a {GAIN}% cost advantage."
    return None


def simulate(workflow, deployment, text, fault=False):
    """Direct simulator comparison, without ledger writes, network or fallback."""
    if (deployment.adapter != "demo" or deployment.input_rate is None
            or deployment.output_rate is None):
        raise RequestError("unsafe_simulation", "Both simulated routes need prices.", 409)
    messages = [{"role": "user", "content": text}]
    expected = vendor.parse_packet(messages)
    reply = providers.demo_complete(deployment, workflow, messages, workflow.max_output_tokens)
    if fault and reply.content:
        reply = replace(reply, content=reply.content.replace("VEN-001", "VEN-999"))
    valid = vendor.candidate_valid(reply, expected)
    cost = reply.usage.cost_nano(deployment) if reply.usage else None
    return dict(valid=valid, cost=cost, result="invalid citation" if not valid else
                "review" if expected["operations_signoff_ref"] else "request evidence")


def trial(workflow, fault=False):
    packets = fixtures()
    unsigned = packets["needs-evidence"] + PACKET[len(packets["ready"]):]
    cases = []
    for label, text in (("Signed", PACKET), ("Missing signoff", unsigned)):
        arms = {d.boundary: simulate(workflow, d, text, fault and d.boundary == "private")
                for d in workflow.routes}
        cases.append(dict(case=label, characters=len(text), **arms))
    passed = all(
        row["private"]["valid"] and row["hosted"]["valid"]
        and row["private"]["result"] == row["hosted"]["result"]
        and row["private"]["cost"] is not None and row["hosted"]["cost"]
        and row["private"]["cost"] * 100 <= row["hosted"]["cost"] * (100 - GAIN)
        for row in cases
    )
    return dict(cases=cases, passed=passed)


class Controller:
    """Serialized by Spend.guard. Each seed has separate evidence and policy history."""

    def __init__(self, gate):
        self.gate = gate
        self.designer = gate.designer
        self.ledger = gate.ledger
        self.seed = self.designer.key
        with self.ledger.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS adaptive_events (
                seq INTEGER PRIMARY KEY, seed TEXT NOT NULL,
                stamp TEXT DEFAULT CURRENT_TIMESTAMP, event TEXT, state TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS adaptive_cases (
                run_id TEXT PRIMARY KEY REFERENCES runs(id), seed TEXT NOT NULL)""")
            previous = db.execute("SELECT state FROM adaptive_events WHERE seed=? "
                                  "ORDER BY seq DESC LIMIT 1", (self.seed,)).fetchone()
        self.state = json.loads(previous[0]) if previous else self.fresh()
        self.sync()
        if self.state["mode"] in ("armed", "watch"):
            self.record("Restart • automatic promotion disarmed", self.fresh(self.state["source"]))
        self.monitor()

    def fresh(self, source="ledger"):
        return dict(mode="manual", source=source, revision=self.designer.active.revision,
                    trial=None, dismissed=False, token=new_id(), baseline=None)

    def write_event(self, db, event, state):
        db.execute("INSERT INTO adaptive_events(seed,event,state) VALUES(?,?,?)",
                   (self.seed, event, json.dumps(state)))

    def record(self, event, state):
        updated = dict(state, token=new_id())
        with self.ledger.connection() as db:
            self.write_event(db, event, updated)
        self.state = updated

    def sync(self):
        if self.state["revision"] != self.designer.active.revision:
            self.record("Operator policy changed • evaluation reset", self.fresh())

    def eligible(self, threshold=BASE):
        policy = self.designer.active
        workflow = policy.workflows.get(PUBLIC)
        return bool(policy.demo and workflow and not self.designer.disabled
                    and not self.designer.token and not self.designer.registry
                    and workflow.validator == "vendor_intake" and workflow.data_class == "general"
                    and tuple(d.id for d in workflow.routes) == LOCAL_FIRST
                    and [d.boundary for d in workflow.routes] == ["private", "hosted"]
                    and workflow.max_output_tokens == 512 and workflow.complexity_characters == threshold
                    and all(d.input_rate is not None and d.output_rate is not None for d in workflow.routes))

    def tag(self, key, body, messages, cap):
        # Only the exact, signed packet under comparable policies. Persist no body.
        if (body.get("model") == PUBLIC and messages == [{"role": "user", "content": PACKET}]
                and cap == 512 and self.eligible(self.designer.active.workflows[PUBLIC].complexity_characters)):
            with self.ledger.connection() as db:
                db.execute("INSERT OR IGNORE INTO adaptive_cases(run_id,seed) VALUES (?,?)", (key, self.seed))

    def history(self):
        with self.ledger.connection() as db:
            rows = db.execute("""
                SELECT r.id, r.outcome, r.policy_revision, first.deployment AS arm, count(*) AS attempts,
                       CASE WHEN count(a.cost_nano)=count(*) THEN sum(a.cost_nano) END AS cost
                FROM runs r JOIN adaptive_cases v ON v.run_id=r.id
                JOIN routing_context c ON c.run_id=r.id AND c.strategy='explicit'
                JOIN attempts first ON first.run_id=r.id AND first.number=1
                JOIN attempts a ON a.run_id=r.id
                WHERE v.seed=? AND r.workflow=? AND r.mode='demo' AND r.data_class='general'
                AND ((r.status='validated' AND r.outcome IN ('accepted','rejected'))
                  OR r.status IN ('validation_failed','provider_error','interrupted'))
                AND first.deployment IN (?,?) GROUP BY r.id ORDER BY r.created_at, r.id""",
                (self.seed, PUBLIC, LOCAL, CLOUD)).fetchall()
        return [dict(row) for row in rows]

    def evidence(self):
        if self.state["source"] == "example":
            # Demonstration only. No fixture labels are written as human outcomes.
            rows = []
            workflow = self.designer.active.workflows[PUBLIC]
            for deployment in workflow.routes:
                cost = simulate(workflow, deployment, PACKET)["cost"]
                for i in range(20):
                    rows.append(dict(arm=deployment.id, cost=cost, outcome="accepted" if i < 19 else "rejected"))
        else:
            rows = self.history()
        local, cloud = [score([r for r in rows if r["arm"] == arm]) for arm in LOCAL_FIRST]
        return dict(local=local, cloud=cloud, hold=recommend(local, cloud),
                    digest=sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(),
                    ids=[r["id"] for r in rows if "id" in r])

    def switch(self, event, *, restore=False):
        # Commit the audit trail and threshold together. Publish in memory only after commit.
        with self.designer.lock:
            if (self.state["revision"] != self.designer.active.revision
                    or not self.eligible(TARGET if restore else BASE)):
                raise RequestError("stale", "Routing policy changed. Refresh before deciding.", 409)
            doc = deepcopy(self.designer.document)
            doc["workflows"][PUBLIC]["complexity_characters"] = BASE if restore else TARGET
            doc["revision"] = "adaptive-" + new_id()[:12]
            policy = self.designer.compile(doc)
            updated = dict(self.state, token=new_id(), revision=policy.revision,
                           mode="manual" if restore else "monitor", dismissed=restore,
                           baseline=None if restore else self.state["revision"],
                           trial=None if restore else self.state["trial"])
            with self.ledger.connection() as db:
                self.designer.record(db, policy.revision, event, json.dumps(doc))
                self.write_event(db, event, updated)
            self.designer.document, self.designer.active = doc, policy
            self.state = updated
        self.gate.sweep()

    def evaluate(self, evidence, *, automatic=False, fault=False):
        result = trial(self.designer.active.workflows[PUBLIC], fault)
        result["digest"] = evidence["digest"]
        updated = dict(self.state, trial=result, mode="manual")
        updated.pop("armed_digest", None)
        self.record("Paired check passed" if result["passed"] else "Blocked • paired check failed", updated)
        if automatic and result["passed"]:
            self.switch("Automatic promotion • 400 → 1,200 characters")

    def monitor(self):
        self.sync()
        if self.state["mode"] == "watch" and self.eligible():
            evidence = self.evidence()
            if not evidence["hold"]:
                self.evaluate(evidence, automatic=True)
        if self.state["mode"] != "monitor":
            return
        if self.state["source"] == "ledger":
            hold = self.evidence()["hold"]
            if hold:
                self.switch("Automatic rollback • " + hold, restore=True)
                return
        with self.ledger.connection() as db:
            bad = db.execute("""SELECT r.id FROM runs r JOIN attempts a ON a.run_id=r.id
                WHERE r.policy_revision=? AND r.workflow=? AND a.deployment=?
                AND (r.outcome='rejected' OR a.status!='validated' OR a.cost_nano IS NULL)
                LIMIT 1""", (self.state["revision"], PUBLIC, LOCAL)).fetchone()
        if bad:
            self.switch("Automatic rollback • failed or rejected local run " + bad[0][:8], restore=True)

    def view(self):
        self.sync()
        workflow = self.designer.active.workflows[PUBLIC]
        eligible = self.eligible()
        evidence = self.evidence() if eligible or self.state["mode"] == "monitor" else None
        with self.ledger.connection() as db:
            events = [dict(row) for row in db.execute("""
                SELECT seq,stamp,event,json_extract(state,'$.revision') AS revision
                FROM adaptive_events WHERE seed=? ORDER BY seq DESC LIMIT 12""", (self.seed,))]
        boundary = plan_routes(workflow, False, len(PACKET))[0][0].boundary
        return dict(self.state, eligible=eligible, evidence=evidence, events=events,
                    threshold=workflow.complexity_characters, preview=boundary,
                    limit=str(self.gate.limit), workflow=PUBLIC, simulated=True)

    def action(self, body):
        self.sync()
        state = self.state
        if set(body) != {"action", "token"} or not isinstance(body.get("action"), str):
            raise RequestError("invalid_action", "Choose one bounded action.")
        if body["token"] != state["token"]:
            raise RequestError("stale", "Refresh before deciding.", 409)
        action = body["action"]
        reset = {"example": "Synthetic review history selected", "ledger": "Lab reviews selected",
                 "dismiss": "Recommendation dismissed", "manual": "Automatic promotion off"}
        if action == "restore" and state["mode"] == "monitor":
            self.switch("Operator restored 400 characters", restore=True)
        elif not self.eligible():
            raise RequestError("out_of_scope", "Requires the original simulated public route.", 409)
        elif action in reset:
            updated = self.fresh(action if action in ("example", "ledger") else state["source"])
            updated["dismissed"] = action == "dismiss"
            self.record(reset[action], updated)
        else:
            evidence = self.evidence()
            if action == "watch" and state["source"] == "ledger" and evidence["hold"]:
                self.record("Operator enabled one decision on qualifying reviews", dict(self.fresh(), mode="watch"))
            elif state["dismissed"] or evidence["hold"]:
                raise RequestError("hold", evidence["hold"] or "Select an evidence source to restart.", 409)
            elif action == "arm":
                self.record("Operator enabled one automatic decision",
                            dict(state, mode="armed", trial=None, armed_digest=evidence["digest"]))
            elif action in ("evaluate", "fault"):
                automatic = state["mode"] == "armed" and state["armed_digest"] == evidence["digest"]
                self.evaluate(evidence, automatic=automatic, fault=action == "fault")
            elif (action == "apply" and state["trial"] and state["trial"]["passed"]
                  and state["trial"]["digest"] == evidence["digest"]):
                self.switch("Operator applied 400 → 1,200 characters")
            else:
                raise RequestError("no_evaluation", "A current passing comparison is required.", 409)
        return self.view()
