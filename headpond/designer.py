"""Versioned workflow edits over a host-owned deployment catalog."""

from copy import deepcopy
from hashlib import sha256
import hmac
import json
from threading import Lock

from .intake import AUTO
from .ledger import new_id
from .policy import identifier, parse_policy
from .router import RequestError, plan_routes


def preview(policy, name):
    """Explain the actual candidate order without dispatching or metering."""
    text = policy.workflows[name].sample

    def plan(alias, automatic):
        item = policy.workflows[alias]
        return {"workflow": alias, "routes": [
            {"deployment": deployment.id, "model": deployment.model, "reason": reason}
            for deployment, reason in plan_routes(item, automatic, len(text))
        ]}

    result = {"characters": len(text), "explicit": plan(name, False)}
    intake = policy.intake
    if intake and name in intake.examples:
        if intake.index is None:
            result["automatic"] = "classifier_required"
        else:
            match = intake.index.predict([{"role": "user", "content": text}], intake.minimum, intake.margin)
            result["automatic"] = plan(match, True) if match else "abstained"
    return result


class Designer:
    def __init__(self, seed, ledger, token=None, disabled=False):
        parse_policy(seed)
        self.seed = seed
        self.restricted = [name for name, w in seed["workflows"].items() if w["data_class"] == "restricted"]
        self.ledger = ledger
        self.token = token
        self.lock = Lock()
        self.key = sha256(json.dumps(seed, sort_keys=True).encode()).hexdigest()
        live = any(d["adapter"] != "demo" for d in seed["deployments"].values())
        self.disabled = disabled or (live and not token)
        with ledger.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS policy_versions (
                seq INTEGER PRIMARY KEY, seed TEXT NOT NULL, revision TEXT UNIQUE NOT NULL,
                change TEXT NOT NULL, document TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            row = db.execute("SELECT document FROM policy_versions WHERE seed=? ORDER BY seq DESC LIMIT 1",
                             (self.key,)).fetchone()
        self.document = json.loads(row[0]) if row else self.initial()
        self.active = self.compile(self.document)

    def initial(self):
        return {"revision": self.seed["revision"], "workflows": self.seed["workflows"],
                "intake": self.seed.get("intake") or {"examples": {}}}

    def compile(self, document):
        raw = dict(document, deployments=self.seed["deployments"])
        if not raw["intake"]["examples"]:
            raw["intake"] = None
        return parse_policy(raw)

    def authorize(self, authorization):
        if self.disabled:
            raise RequestError("disabled", "Editing is disabled. For provider catalogs, set HEADPOND_DESIGNER_TOKEN on the gateway.", 403)
        if self.token and not hmac.compare_digest(authorization.encode(), ("Bearer " + self.token).encode()):
            raise RequestError("locked", "Enter the operator's designer token.", 401)

    def catalog(self):
        with self.lock, self.ledger.connection() as db:
            rows = db.execute("""SELECT revision, change, created_at FROM policy_versions
                                 WHERE seed=? ORDER BY seq DESC LIMIT 20""", (self.key,))
            history = [dict(row) for row in rows]
            deployments = {name: {k: d.get(k) for k in (
                "model", "adapter", "boundary", "input_usd_per_million", "output_usd_per_million")}
                for name, d in self.seed["deployments"].items()}
            return dict(self.document, deployments=deployments, history=history,
                        original=self.seed["revision"], seed=self.key, restricted=self.restricted)

    def edit(self, body):
        allowed = {"seed", "revision", "id", "create", "workflow", "examples", "comparison", "minimum", "margin"}
        if set(body) != allowed or type(body["create"]) is not bool:
            raise ValueError("Supply one complete workflow change.")
        name = identifier(body["id"], "workflow ID")
        if name == AUTO:
            raise ValueError("headpond.auto is reserved for automatic intake.")
        if (name in self.active.workflows) == body["create"]:
            raise ValueError("This ID already exists or the selected workflow is missing.")
        item = body["workflow"]
        fields = {"label", "sample", "data_class", "allowed_boundaries", "routes",
                  "complexity_characters", "max_output_tokens", "validator"}
        if not isinstance(item, dict) or set(item) - fields:
            raise ValueError("Use only supported workflow fields.")
        if name in self.restricted and item.get("data_class") != "restricted":
            raise ValueError("The host policy requires restricted handling for this workflow.")
        if any(key not in self.seed["deployments"] for key in item["routes"]):
            raise ValueError("Select a registered deployment.")
        document = deepcopy(self.document)
        document["workflows"][name] = item
        intake = document["intake"]
        examples = body["examples"]
        if not isinstance(body["comparison"], str) or not isinstance(examples, list):
            raise ValueError("Provide a list of examples.")
        cases = intake.setdefault("comparison_cases", {})
        if examples:
            intake["examples"][name] = examples
            if "classifier_deployment" not in intake:
                intake.update(min_similarity=body["minimum"], min_margin=body["margin"])
        else:
            intake["examples"].pop(name, None)
        if examples and body["comparison"]:
            cases[name] = body["comparison"]
        else:
            cases.pop(name, None)
        return document, ("Created " if body["create"] else "Updated ") + name

    def restore(self, body):
        if set(body) != {"seed", "revision", "restore"}:
            raise ValueError("Select a saved revision.")
        target = identifier(body["restore"], "saved revision")
        if target == self.seed["revision"]:
            return self.initial(), "Restored " + target
        with self.ledger.connection() as db:
            row = db.execute("SELECT document FROM policy_versions WHERE seed=? AND revision=?",
                             (self.key, target)).fetchone()
        if not row:
            raise ValueError("Unknown policy revision.")
        return json.loads(row[0]), "Restored " + target

    def apply(self, action, body):
        with self.lock:
            if body.get("seed") != self.key or body.get("revision") != self.active.revision:
                raise RequestError("stale_policy", "The policy changed. Reload the designer before editing.", 409)
            try:
                document, change = self.restore(body) if action == "restore" else self.edit(body)
                document = dict(document, revision="ui-" + new_id()[:12])
                policy = self.compile(document)
                encoded = json.dumps(document, allow_nan=False, ensure_ascii=False)
                encoded.encode("utf-8")
            except (KeyError, TypeError, AttributeError, UnicodeError, OverflowError) as error:
                raise RequestError("invalid_policy", "Check the workflow fields, routes and examples.") from error
            except ValueError as error:
                raise RequestError("invalid_policy", str(error)) from error
            if action == "preview":
                return preview(policy, body["id"])
            with self.ledger.connection() as db:
                db.execute("INSERT INTO policy_versions(seed, revision, change, document) VALUES (?, ?, ?, ?)",
                           (self.key, policy.revision, change, encoded))
            self.document, self.active = document, policy
            return {"revision": policy.revision}
