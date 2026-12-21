"""Inspect the active route and estimate attempt costs without inference or ledger writes."""

from decimal import Decimal
import re

from .providers import Usage, inference_messages
from .router import RequestError, plan_routes, validate_request


def preview(policy, body):
    workflow, messages, length, requested = validate_request(policy, body)
    automatic = workflow is None
    if automatic:
        intake = policy.intake
        if intake.index is None:
            raise RequestError("explicit_required",
                               "Choose a workflow ID to preview without calling the classifier.", 422)
        alias = intake.index.predict(messages, intake.minimum, intake.margin)
        if alias not in intake.examples:
            raise RequestError("abstained", "Choose an explicit workflow for this request.", 422)
        workflow = policy.workflows[alias]
        if requested is not None and requested > workflow.max_output_tokens:
            raise RequestError("invalid_token_limit", "The requested output limit exceeds the inferred workflow cap.")

    candidates = plan_routes(workflow, automatic, length)
    if not candidates:
        raise RequestError("policy_denied", "No eligible private deployment.", 403)

    # Tokenizers and chat templates vary. Budget for the output cap on every
    # possible attempt, including a retry that only happens if validation fails.
    messages = inference_messages(candidates[0][0], workflow, messages)
    try:
        byte_count = sum(len(message["content"].encode("utf-8")) for message in messages)
    except UnicodeEncodeError:
        raise RequestError("invalid_messages", "Use valid UTF-8 message content.") from None
    usage = Usage((byte_count + 3) // 4 + 4 * len(messages) + 3, requested or workflow.max_output_tokens)
    routes = [
        {"deployment": deployment.id, "model": deployment.model, "boundary": deployment.boundary,
         "reason": reason, "estimated_cost_nano": usage.cost_nano(deployment)}
        for deployment, reason in candidates
    ]
    costs = [route["estimated_cost_nano"] for route in routes]
    return {
        "workflow": workflow.id, "strategy": "automatic" if automatic else "explicit",
        "revision": policy.revision, "mode": workflow.routes[0].adapter, "data_class": workflow.data_class,
        "max_output_tokens": usage.output_tokens, "estimated_input_tokens": usage.input_tokens,
        "routes": routes, "estimated_cost_nano": sum(costs) if None not in costs else None,
    }


def parse_limit(value):
    """A USD string avoids binary rounding and lets callers specify zero."""
    if not isinstance(value, str) or not re.fullmatch(r"(0|[1-9][0-9]{0,5})(\.[0-9]{1,9})?", value):
        raise RequestError("invalid_estimate_limit", "Enter a USD amount below 1000000 with up to nine decimal places.")
    return int(Decimal(value) * 1_000_000_000)


def preflight(policy, request, operator_limit=None, *, inspect=False):
    """Gate a single request, including every eligible retry, before any model call."""
    body = request.copy()
    revision = body.pop("headpond_policy_revision", policy.revision)
    if revision != policy.revision:
        raise RequestError("policy_changed", "Routing rules changed. Preview again before sending.", 409)
    limit = operator_limit
    if "headpond_max_estimate_usd" in body:
        user_limit = parse_limit(body.pop("headpond_max_estimate_usd"))
        limit = user_limit if limit is None else min(limit, user_limit)
    if limit is None and not inspect:
        return body

    plan = preview(policy, body)
    cost = plan["estimated_cost_nano"]
    decision = "no_limit"
    if limit is not None:
        decision = "unpriced" if cost is None else "over_limit" if cost > limit else "within_limit"
    if inspect:
        return dict(plan, limit_nano=limit, decision=decision)
    if decision == "unpriced":
        raise RequestError("unpriced", "No call made. Configure prices for every possible attempt first.", 409)
    if decision == "over_limit":
        raise RequestError("over_limit", "No call made. The estimate exceeds the limit including eligible retries.", 409)
    return body
