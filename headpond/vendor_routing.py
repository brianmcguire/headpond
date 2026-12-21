"""Explain a fictional evidence route and make bounded changes in the keyless demo."""

from decimal import Decimal

from .providers import inference_messages, token_estimate
from .router import RequestError, plan_routes
from .vendor import PUBLIC, SOURCES, WORKFLOWS, review

LOCAL_FIRST = ("public-local-simulated", "hosted-economy-simulated")
STANDARD = "private-standard-simulated"
ECONOMY_POOL = {"private-simulated", STANDARD, "hosted-economy-simulated"}


def fixtures():
    base = "Vendor: FROST-001 (fictional)\nSource: VEN-001 | " + SOURCES["VEN-001"] + "\n"
    ready = base + "Operations signoff: OPS-001 | " + SOURCES["OPS-001"] + "\n"
    return {"needs-evidence": base, "ready": ready,
            "complex": ready + "Source: APP-001 | " + SOURCES["APP-001"] + "\n"}


def intake_workflow(policy, name):
    if isinstance(name, str) and name in WORKFLOWS:
        workflow = policy.workflows.get(name)
        if workflow and workflow.validator == "vendor_intake":
            return workflow
    raise RequestError("unknown_workflow", "Choose a configured vendor intake workflow.", 404)


def strategy(workflow):
    if tuple(d.id for d in workflow.routes) == LOCAL_FIRST:
        return "local-first"
    return "economy" if len(workflow.routes) > 1 else "standard"


def explain(policy, name, text, designer=None, *, automatic=False, max_tokens=None):
    """Use the dispatch planner, including the private-only filter for inferred work."""
    workflow = intake_workflow(policy, name)
    planned = plan_routes(workflow, automatic, len(text))
    if not planned:
        raise RequestError("policy_denied", "No eligible private deployment.", 403)
    selected, reason = planned[0]
    messages = [{"role": "user", "content": text}]
    cap = max_tokens or workflow.max_output_tokens
    candidates = []
    configured = {route.id for route in workflow.routes}
    for dep in policy.deployment_catalog.values():
        # Do not advertise other registered provider models in a synthetic fixture.
        if dep.id not in configured and (dep.adapter != "demo" or dep.id not in ECONOMY_POOL | set(LOCAL_FIRST)):
            continue
        if dep.boundary not in workflow.allowed_boundaries or (automatic and dep.boundary != "private"):
            status = "excluded: privacy boundary"
        elif dep.id == selected.id:
            status = "selected"
        elif dep.id in configured:
            status = "eligible: configured fallback or alternate"
        else:
            status = "eligible, not configured for this workflow"
        cost = None
        if dep.input_rate is not None and dep.output_rate is not None:
            sent = inference_messages(dep, workflow, messages)
            count = sum(token_estimate(m["content"]) + 4 for m in sent) + 2
            cost = str((count * dep.input_rate + cap * dep.output_rate) / Decimal(1_000_000))
        candidates.append({
            "deployment": dep.id, "model": dep.model, "boundary": dep.boundary, "status": status,
            "input_usd_per_million": str(dep.input_rate) if dep.input_rate is not None else None,
            "output_usd_per_million": str(dep.output_rate) if dep.output_rate is not None else None,
            "estimated_max_request_usd": cost,
        })
    if automatic:
        explanation = "Automatic intake uses only private deployments, including any validation retry."
    elif strategy(workflow) == "local-first":
        explanation = ("The public packet meets the threshold for a hosted estimate."
                       if reason == "input_threshold" else
                       "Start locally. A failed validation can trigger a hosted estimate.")
    elif reason == "input_threshold":
        explanation = "The input meets the character threshold for the second approved deployment."
    else:
        explanation = "Start with the primary deployment in the active policy."
    return {
        "decision_by": "Headpond applies the operator's routing policy.",
        "workflow": name, "policy_revision": policy.revision, "data_class": workflow.data_class,
        "characters": len(text), "complexity_threshold": workflow.complexity_characters,
        "complexity_measure": "The threshold uses character count.",
        "selected_deployment": selected.id, "selected_model": selected.model, "reason": reason,
        "explanation": explanation,
        "fallback": ("One approved retry after a validation failure." if len(planned) > 1 else
                     "No second attempt configured for this request."),
        "candidates": candidates,
        "pricing_notice": "Estimates use configured rates and the output cap. See the run receipt for usage.",
    }


def evidence_review(policy, workflow, messages, expected, automatic, cap, deployment, reason):
    result = review(messages, expected, deployment.adapter == "demo")
    details = explain(policy, workflow.id, messages[0]["content"], automatic=automatic, max_tokens=cap)
    details.update(served_deployment=deployment.id, actual_reason=reason)
    if reason == "validation_escalation":
        for row in details["candidates"]:
            if row["deployment"] == deployment.id:
                row["status"] = "served after output validation failed"
            elif row["status"] == "selected":
                row["status"] = "planned primary, output validation failed"
    return dict(result, routing=details)


def read_only(policy, designer):
    return not policy.demo or designer is None or designer.disabled or bool(designer.token)


def catalog(policy, designer):
    return {
        "read_only": read_only(policy, designer), "simulated": policy.demo,
        "workflows": [
            {"id": w.id, "data_class": w.data_class, "routes": [d.id for d in w.routes],
             "threshold": w.complexity_characters, "strategy": strategy(w)}
            for w in policy.workflows.values() if w.validator == "vendor_intake"
        ],
        "who_decides": {
            "operator": "Approves data boundaries, deployments and routing rules.",
            "headpond": "Selects an eligible deployment, validates evidence and tracks every attempt.",
            "openclaw": "Sends approved requests to Headpond and presents the result.",
            "llm": "Extracts fields from packets. A reviewer decides whether to accept the result.",
        },
    }


def configure(policy, designer, body):
    if read_only(policy, designer):
        raise RequestError("lab_read_only", "The bounded editor requires the unlocked simulated demo.", 403)
    if not isinstance(body, dict) or set(body) != {"workflow", "strategy", "threshold"}:
        raise RequestError("invalid_rules", "Supply workflow, strategy and threshold.")
    name, mode, threshold = body["workflow"], body["strategy"], body["threshold"]
    if not isinstance(name, str) or name not in WORKFLOWS or mode not in ("economy", "standard", "local-first"):
        raise RequestError("invalid_rules", "Choose a known workflow and strategy.")
    if type(threshold) is not int or not 1 <= threshold <= 32000:
        raise RequestError("invalid_rules", "Threshold must be an integer from 1 to 32000.")
    designer.authorize("")
    current = designer.catalog()
    if current["revision"] != policy.revision:
        raise RequestError("stale_policy", "The catalog changed. Reload before editing.", 409)
    workflow = intake_workflow(policy, name)
    eligible = {d.id: d for d in policy.deployment_catalog.values()
                if d.adapter == "demo" and d.boundary in workflow.allowed_boundaries}
    if mode == "local-first":
        if (name != PUBLIC or workflow.data_class != "general"
                or any(key not in eligible or eligible[key].boundary != boundary
                       for key, boundary in zip(LOCAL_FIRST, ("private", "hosted")))):
            raise RequestError("invalid_rules", "Local first requires the approved public demo routes.")
        routes = list(LOCAL_FIRST)
    else:
        if STANDARD not in eligible or eligible[STANDARD].boundary != "private":
            raise RequestError("missing_model", "The standard private simulator is unavailable.")
        routes = [STANDARD]
        if mode == "economy":
            pool = [dep for key, dep in eligible.items() if key in ECONOMY_POOL]
            if any(d.input_rate is None or d.output_rate is None for d in pool):
                raise RequestError("unknown_prices", "Economy ordering requires known rates.")
            primary = min(pool, key=lambda d: d.input_rate + d.output_rate)
            if primary.id != STANDARD:
                routes.insert(0, primary.id)

    intake = current["intake"]
    item = dict(current["workflows"][name], routes=routes,
                complexity_characters=threshold if len(routes) == 2 else None)
    designer.apply("publish", {
        "seed": current["seed"], "revision": current["revision"], "id": name, "create": False,
        "workflow": item, "examples": intake["examples"].get(name, []),
        "comparison": intake.get("comparison_cases", {}).get(name, ""),
        "minimum": intake.get("min_similarity", 0.2), "margin": intake.get("min_margin", 0.05),
    })
    return catalog(designer.active, designer)
