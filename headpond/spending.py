"""One-time spending decisions for the isolated Headpond simulator.

The hard request limit is checked first. A quote is for one hosted attempt.
Only pending requests live in memory and none of their text enters SQLite.
"""

from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
import re
from threading import RLock
import time

from .adaptive import Controller, PUBLIC
from .ledger import new_id
from .preview import parse_limit, preflight
from .providers import token_estimate
from .router import RequestError, route
from .vendor_routing import fixtures

MAX_PENDING = 50
RECENT = 50


def money(value):
    parse_limit(value)
    return Decimal(value)


def fingerprint(body):
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    return sha256(encoded).hexdigest()


class Spend:
    """All gateway requests share the same lock in this single-process demo."""

    def __init__(self, ledger, designer, config, *, estimate_limit=None):
        self.ledger = ledger
        self.designer = designer
        self.limit = money(config["threshold_usd"])
        self.ttl = config["expires_seconds"]
        self.estimate_limit = estimate_limit
        if type(self.ttl) is not int or not 1 <= self.ttl <= 3600:
            raise ValueError("Approval expiry must be 1 to 3,600 seconds.")
        if (not designer.active.demo or designer.registry or
                any(d["adapter"] != "demo" for d in designer.deployments().values())):
            raise ValueError("The routing lab requires simulated deployments only.")
        self.lock = RLock()
        self.rows = {}
        self.waiting = {}
        with ledger.connection() as db:
            db.execute("UPDATE runs SET status='approval_expired' WHERE status='awaiting_approval'")
        self.controller = Controller(self)

    @contextmanager
    def guard(self):
        """Keep policy selection, dispatch, outcome changes and monitoring in order."""
        with self.lock:
            self.sweep()
            self.controller.monitor()
            try:
                yield
            finally:
                self.sweep()
                self.controller.monitor()

    def sweep(self):
        now = time.monotonic()
        for key, (_, deadline, policy) in list(self.waiting.items()):
            if deadline <= now:
                self.close(key, "expired")
            elif policy is not self.designer.active:
                self.close(key, "policy_changed")

    def close(self, key, state):
        self.waiting.pop(key)
        self.rows[key]["state"] = state
        self.ledger.finish(key, "approval_" + state)

    def configure(self, value):
        limit = money(value)
        with self.lock:
            if limit != self.limit:
                for key in list(self.waiting):
                    self.close(key, "policy_changed")
                self.limit = limit

    def before(self, policy, key, body, messages, number, deployment, cap, reason, resume):
        """Called immediately before each attempt, including validation retries."""
        with self.lock:
            if policy is not self.designer.active or deployment.adapter != "demo":
                self.ledger.finish(key, "policy_denied")
                raise RequestError("policy_denied", "Use the current simulated policy.", 403, key)
            if number == 1 and not resume:
                self.controller.tag(key, body, messages, cap)
            if deployment.boundary == "private":
                return
            rates = (deployment.input_rate, deployment.output_rate)
            if deployment.boundary != "hosted" or any(
                    x is None or not x.is_finite() or x < 0 for x in rates):
                self.ledger.finish(key, "pricing_unavailable")
                raise RequestError("pricing_unavailable", "Missing hosted price. No dispatch.", 409, key)

            # Match the simulator's input metering. The separate hard limit uses
            # the gateway's full-route estimate including every possible retry.
            inputs = 2 + sum(token_estimate(m["content"]) + 4 for m in messages)
            cost = (inputs * rates[0] + cap * rates[1]) / Decimal(1_000_000)
            item = {
                "run_id": key, "workflow": body["model"], "attempt": number,
                "deployment": deployment.id, "model": deployment.model, "reason": reason,
                "input_tokens": inputs, "output_cap": cap,
                "input_rate": str(rates[0]), "output_rate": str(rates[1]),
                "estimated_usd": format(cost, "f"), "threshold_usd": format(self.limit, "f"),
                "request_hash": fingerprint(body), "policy": policy.revision, "simulated": True,
            }
            if resume and number == resume["attempt"]:
                if any(resume.get(k) != v for k, v in item.items()):
                    self.ledger.finish(key, "approval_changed")
                    raise RequestError("approval_changed", "Request or policy changed. Start again.", 409, key)
                return

            self.sweep()
            if cost > self.limit and len(self.waiting) >= MAX_PENDING:
                self.ledger.finish(key, "approval_queue_full")
                raise RequestError("approval_queue_full", "Review existing quotes first.", 429, key)
            previous = self.rows.pop(key, None)
            self.rows[key] = item
            # Pending quotes must remain visible even under continuous traffic.
            for old in list(self.rows)[:-RECENT]:
                if old not in self.waiting:
                    del self.rows[old]
            if cost <= self.limit:
                item["state"] = "automatic"
                return
            question = ("Estimated $" + format(cost, "f") + f" for {deployment.model} exceeds the "
                        "$" + format(self.limit, "f") + " limit. Approve one simulated hosted call or decline?")
            item.update(state="pending", quote_id=new_id(), expires_at=int(time.time()) + self.ttl,
                        require_quote_id=previous is not None and "quote_id" in previous, question=question)
            self.waiting[key] = (deepcopy(body), time.monotonic() + self.ttl, policy)
            self.ledger.finish(key, "awaiting_approval")
            raise RequestError("approval_required", question + " Open /spend for review.", 402, key)

    def decide(self, key, decision, quote_id=None):
        with self.lock:
            self.sweep()
            if key not in self.waiting:
                raise RequestError("not_pending", "Expired, changed or already decided.", 409)
            item = self.rows[key]
            if (item["require_quote_id"] or quote_id is not None) and quote_id != item["quote_id"]:
                raise RequestError("quote_changed", "Review the current attempt first.", 409)
            if decision == "decline":
                self.close(key, "declined")
                return
            if decision != "approve":
                raise RequestError("invalid_decision", "Choose approve or decline.")
            body, _, policy = self.waiting.pop(key)
            item["state"] = "approved_once"
            try:
                # The body is the already validated snapshot. Never accept edits on resume.
                preflight(policy, body, self.estimate_limit)
                route(policy, self.ledger, body, resume=dict(item))
            except Exception:
                if self.rows.get(key) is item:
                    item["state"] = "dispatch_failed"
                    with self.ledger.connection() as db:
                        db.execute("UPDATE runs SET status='approval_failed' WHERE id=? "
                                   "AND status='awaiting_approval'", (key,))
                raise

    def view(self, key=None):
        with self.lock:
            self.sweep()
            keys = [key] if key else reversed(self.rows)
            rows = []
            with self.ledger.connection() as db:
                for run_id in keys:
                    if run_id not in self.rows:
                        continue
                    item = self.rows[run_id]
                    run = db.execute("""
                        SELECT r.status, r.outcome, a.number, a.cost_nano
                        FROM runs r LEFT JOIN attempts a ON a.run_id=r.id AND a.number=?
                        WHERE r.id=?""", (item["attempt"], run_id)).fetchone()
                    actual = run["cost_nano"]
                    rows.append(dict(item, status=run["status"], outcome=run["outcome"],
                                     dispatched=run["number"] is not None,
                                     actual_usd=format(Decimal(actual) / 1_000_000_000, "f")
                                     if actual is not None else None))
            return {"threshold_usd": format(self.limit, "f"), "ttl": self.ttl, "rows": rows}

    def request(self, data):
        if (set(data) != {"fixture", "access"} or data["access"] not in ("restricted", "public")
                or data["fixture"] not in ("ready", "needs-evidence", "complex")):
            raise RequestError("bad_request", "Use one bundled case and its data boundary.")
        workflow = PUBLIC if data["access"] == "public" else "vendor.intake"
        text = fixtures()[data["fixture"]]
        body = {"model": workflow, "messages": [{"role": "user", "content": text}]}
        policy = self.designer.active
        try:
            key, answer = route(policy, self.ledger, preflight(policy, body, self.estimate_limit))
        except RequestError as error:
            if error.code != "approval_required":
                raise
            return self.view(error.run_id)["rows"][0]
        rows = self.view(key)["rows"]
        if rows:
            return rows[0]
        return {"run_id": key, "state": "local", "workflow": workflow,
                "model": answer["model"], "simulated": True}

    def dispatch(self, method, path, read_body, browser):
        """The handler verifies localhost and same origin before calling this method."""
        if method == "GET":
            if path == "/api/adaptive":
                return self.controller.view()
            if path == "/api/spend":
                return self.view()
            if re.fullmatch(r"/api/spend/[0-9a-f]{32}", path):
                return self.view(path.rsplit("/", 1)[1])
        if method == "POST":
            if path == "/api/spend/request":
                return self.request(read_body())
            if not browser:
                raise RequestError("browser_only", "Use the local human review page.", 403)
            if path == "/api/adaptive":
                return self.controller.action(read_body())
            if path == "/api/spend/limit":
                body = read_body()
                if set(body) != {"threshold_usd"}:
                    raise RequestError("invalid_limit", "Supply only the spending threshold.")
                self.configure(body["threshold_usd"])
                return self.view()
            if path == "/api/spend/decision":
                body = read_body()
                if (set(body) - {"quote_id"} != {"run_id", "decision"}
                        or not isinstance(body["run_id"], str)
                        or body["decision"] not in ("approve", "decline")):
                    raise RequestError("invalid_decision", "Choose one decision. No request edits.")
                self.decide(body["run_id"], body["decision"], body.get("quote_id"))
                return self.view()
        raise RequestError("unknown_path", "Unknown operation.", 404)
