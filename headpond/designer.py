"""Versioned workflow edits over a host-owned deployment catalog."""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import hmac
import json
from threading import Lock

from . import discovery, models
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
            self.registry = models.load(db, self.key, token)
            if self.registry and not token:
                self.disabled = True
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

    def deployments(self, registry=None):
        if registry is None:
            registry = self.registry
        return self.seed["deployments"] | {k: v.entry for k, v in registry.items()}

    def compile(self, document, registry=None):
        if registry is None:
            registry = self.registry
        raw = dict(document, deployments=self.deployments(registry))
        if not raw["intake"]["examples"]:
            raw["intake"] = None
        policy = parse_policy(raw, models.credentials(registry))
        for name, settings in document.get("routing_pilots", {}).items():
            if settings["mode"] == "active":
                policy.workflows[name] = replace(policy.workflows[name], pilot_id=settings["id"],
                                                 previous_cutoff=settings["base"])
        return policy

    def check_pilot(self, *, workflow=None, deployment=None, restore=False):
        for name in self.document.get("routing_pilots", {}):
            if restore or name == workflow or deployment in self.document["workflows"][name]["routes"]:
                raise RequestError("pilot_locked",
                                   f"Stop or roll back Adaptive routing for {name} before editing.", 409)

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
                for name, d in self.deployments().items()}
            return dict(self.document, deployments=deployments, history=history,
                        original=self.seed["revision"], seed=self.key, restricted=self.restricted)

    def edit(self, body):
        allowed = {"seed", "revision", "id", "create", "workflow", "examples", "comparison", "minimum", "margin"}
        if set(body) - {"switch_intake"} != allowed or type(body["create"]) is not bool:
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
        if (self.seed["workflows"].get(name, {}).get("validator") == "vendor_intake"
                and item.get("validator") != "vendor_intake"):
            raise ValueError("The host policy requires vendor evidence checks for this workflow.")
        if any(key not in self.deployments() for key in item["routes"]):
            raise ValueError("Select a registered deployment.")
        document = deepcopy(self.document)
        document["workflows"][name] = item
        intake = document["intake"]
        examples = body["examples"]
        if not isinstance(body["comparison"], str) or not isinstance(examples, list):
            raise ValueError("Provide a list of examples.")
        cases = intake.setdefault("comparison_cases", {})
        if examples and body.get("switch_intake") is True:
            # Explicit opt-in when moving from the demo catalog to real inference.
            target = self.deployments()[item["routes"][0]]["adapter"]
            if target != "openai":
                raise ValueError("Only provider workflows can replace demo matching.")
            for alias in list(intake["examples"]):
                if self.active.workflows[alias].routes[0].adapter == "demo":
                    intake["examples"].pop(alias)
                    cases.pop(alias, None)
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
        saved = json.loads(row[0])
        # A history restore cannot replay consent, evidence or a promoted cutoff.
        for name, pilot in saved.pop("routing_pilots", {}).items():
            saved["workflows"][name]["complexity_characters"] = pilot["base"]
        return saved, "Restored " + target

    def apply(self, action, body):
        with self.lock:
            self.check_revision(body)
            if action != "preview":
                self.check_pilot(workflow=body.get("id"), restore=action == "restore")
            try:
                document, change = self.restore(body) if action == "restore" else self.edit(body)
                document = dict(document, revision="ui-" + new_id()[:12])
                policy = self.compile(document)
                encoded = json.dumps(document, allow_nan=False, ensure_ascii=False)
                encoded.encode("utf-8")
            except KeyError as error:
                if action == "restore":
                    raise RequestError("missing_model", "This revision needs a model that is no longer registered.") from error
                raise RequestError("invalid_policy", "Check the workflow fields, routes and examples.") from error
            except (TypeError, AttributeError, UnicodeError, OverflowError, IndexError) as error:
                raise RequestError("invalid_policy", "Check the workflow fields, routes and examples.") from error
            except ValueError as error:
                raise RequestError("invalid_policy", str(error)) from error
            if action == "preview":
                return preview(policy, body["id"])
            with self.ledger.connection() as db:
                self.record(db, policy.revision, change, encoded)
            self.document, self.active = document, policy
            return {"revision": policy.revision}

    def record(self, db, revision, change, encoded):
        db.execute("INSERT INTO policy_versions(seed, revision, change, document) VALUES (?, ?, ?, ?)",
                   (self.key, revision, change, encoded))

    def check_revision(self, body):
        if body.get("seed") != self.key or body.get("revision") != self.active.revision:
            raise RequestError("stale_policy", "The catalog changed. Reload this page before editing.", 409)

    def model_catalog(self):
        with self.lock:
            entries = []
            for name, item in self.deployments().items():
                registration = self.registry.get(name)
                visible = {k: item.get(k) for k in ("boundary", "model", "adapter",
                           "input_usd_per_million", "output_usd_per_million")}
                entries.append(dict(visible, id=name, managed=bool(registration),
                                    endpoint=item["endpoint"] if registration else None,
                                    credential=registration.status if registration else "host",
                                    workflows=self.users(name)))
            return {"seed": self.key, "revision": self.active.revision, "models": entries,
                    "encryption": models.AESGCM is not None}

    def users(self, name):
        return [key for key, w in self.document["workflows"].items() if name in w["routes"]]

    def model_action(self, action, body):
        if not self.token or self.disabled:
            raise RequestError("disabled", "Enable operator access before registering models.", 403)
        with self.lock:
            self.check_revision(body)
            try:
                name = body.get("id")
                if action != "discover" or name != "":
                    identifier(name, "deployment ID")
                if name in self.seed["deployments"]:
                    raise ValueError("Host deployments are read-only. Choose a new ID.")
                previous = self.registry.get(name)
                if action in ("remove", "test"):
                    if not previous or set(body) != {"id", "seed", "revision"}:
                        raise ValueError("Choose a saved dashboard deployment.")
                if action == "discover":
                    secret = discovery.authorize(body, self.token, previous)
                elif action == "test":
                    registration = previous
                else:
                    return self.change_model(action, name, body, previous)
            except (TypeError, KeyError, UnicodeError, OverflowError) as error:
                raise RequestError("invalid_model", "Check the model settings and active workflows.") from error
            except ValueError as error:
                raise RequestError("invalid_model", str(error)) from error
        # Never hold the publication lock during network I/O.
        if action == "discover":
            return discovery.discover(body["endpoint"], body["boundary"], secret)
        return models.test_connection(name, registration)

    def change_model(self, action, name, body, previous):
        self.check_pilot(deployment=name)
        registry = self.registry.copy()
        if action == "remove":
            if self.users(name):
                raise ValueError("Reassign the workflows that use this deployment before removing it.")
            del registry[name]
            change = "Removed model "
        else:
            registry[name] = models.prepare(self.key, self.token, name, body, previous)
            change = "Updated model " if previous else "Registered model "
        document = dict(self.document, revision="ui-" + new_id()[:12])
        policy = self.compile(document, registry)
        with self.ledger.connection() as db:
            if action == "remove":
                db.execute("DELETE FROM registered_models WHERE seed=? AND name=?", (self.key, name))
            else:
                item = registry[name]
                db.execute("INSERT OR REPLACE INTO registered_models VALUES (?,?,?,?)",
                           (self.key, name, json.dumps(item.entry), item.sealed))
            self.record(db, policy.revision, change + name, json.dumps(document))
        self.registry, self.document, self.active = registry, document, policy
        return {"revision": policy.revision}
