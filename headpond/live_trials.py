"""Operator-initiated comparisons on the two real deployments in one workflow.

Each arm uses the gateway's regular metering and validator. A trial has no
classifier or fallback: a retry on the other model would hide a failed arm.
"""

from dataclasses import replace
import os
import re
from urllib.parse import urlsplit

from .models import validate_endpoint
from .preview import preflight
from .router import RequestError, route


def problem(workflow):
    """Describe the first eligibility problem without exposing URLs or keys."""
    if workflow is None or workflow.id == "headpond.auto":
        return "Select an explicit business workflow."
    if workflow.validator == "vendor_intake":
        return "Use a business workflow outside the vendor evidence lab."
    if len(workflow.routes) != 2:
        return "Select a private primary model and a second approved model in Workflow designer."
    if any(d.adapter != "openai" for d in workflow.routes):
        return "Select two real OpenAI-compatible deployments instead of simulated models."
    if workflow.routes[0].boundary != "private":
        return "Put the private model first in Workflow designer."
    if any(d.boundary not in workflow.allowed_boundaries or
           (workflow.data_class == "restricted" and d.boundary != "private") for d in workflow.routes):
        return "Both deployments must satisfy the workflow’s data boundary."
    if not workflow.complexity_characters or workflow.complexity_characters >= 32000:
        return "Set an input threshold between 1 and 31,999 characters in Workflow designer."

    targets = set()
    for d in workflow.routes:
        if d.input_rate is None or d.output_rate is None:
            return "Set both input and output prices for each deployment in Models."
        try:
            local = validate_endpoint(d.endpoint, d.boundary)
        except ValueError:
            return "Check both model endpoints in Models."
        url = urlsplit(d.endpoint)
        port = url.port or (443 if url.scheme == "https" else 80)
        targets.add((url.scheme, url.hostname, port, url.path, d.model))
        key = d.api_key or (os.environ.get(d.token_env) if d.token_env else None)
        if d.locked or (d.token_env and not key) or (key and not re.fullmatch(r"[!-~]+", key)):
            return "Unlock the saved credentials or configure the required provider key."
        if key and url.scheme == "http" and not local:
            return "Use HTTPS when sending a provider key beyond the local host."
    if len(targets) != 2:
        return "Select different models or endpoints for a meaningful comparison."
    return None


def _plan(policy, workflow_id, text, target, cap_nano, operator_limit):
    """Check both arms and their combined estimate before either can run."""
    workflow = policy.workflows.get(workflow_id) if isinstance(workflow_id, str) else None
    issue = problem(workflow)
    if issue:
        raise RequestError("ineligible_workflow", issue, 409)
    base = workflow.complexity_characters
    if type(target) is not int or not base < target <= 32000:
        raise RequestError("invalid_target", "Raise the cutoff above the current value, up to 32,000.")
    if not isinstance(text, str) or not text.strip() or not base <= len(text) < target:
        raise RequestError("invalid_sample", f"Enter a sample of {base} to {target - 1} characters.")
    if type(cap_nano) is not int or cap_nano < 0 or (
            operator_limit is not None and (type(operator_limit) is not int or operator_limit < 0)):
        raise RequestError("invalid_estimate_limit", "Set a nonnegative comparison limit.")
    limit = cap_nano if operator_limit is None else min(cap_nano, operator_limit)

    body = {"model": workflow_id, "messages": [{"role": "user", "content": text}]}
    arms, previews = {}, {}
    for role, deployment in zip(("local", "baseline"), workflow.routes):
        single = replace(workflow, routes=(deployment,), complexity_characters=None)
        arm = replace(policy, workflows={workflow_id: single}, intake=None,
                      deployment_catalog={deployment.id: deployment})
        arms[role] = arm
        previews[role] = preflight(arm, body, limit, inspect=True)
    total = sum(p["estimated_cost_nano"] for p in previews.values())
    if total > limit:
        raise RequestError("over_limit", "No calls made. The combined estimate exceeds the limit.", 409)
    return dict(previews, characters=len(text), estimated_cost_nano=total), arms, body


def quote(policy, workflow_id, text, target, cap_nano, operator_limit):
    """Return only model and cost metadata. Quoting never creates a run."""
    estimates, _, _ = _plan(policy, workflow_id, text, target, cap_nano, operator_limit)
    return estimates


def execute(policy, ledger, workflow_id, text, target, cap_nano, operator_limit):
    """Recheck the authorized sample and return both replies for immediate review.

    A failed model is still a metered trial. Keep its receipt and error code,
    without sending the provider's error body to the reviewer or storage.
    """
    _, arms, body = _plan(policy, workflow_id, text, target, cap_nano, operator_limit)
    results = {}
    for role, arm in arms.items():
        try:
            run_id, response = route(arm, ledger, body, strategy="trial_" + role)
        except RequestError as exc:
            if not exc.run_id:
                raise
            results[role] = dict(run_id=exc.run_id, content=None, error=exc.code,
                                 receipt=ledger.receipt(exc.run_id))
        else:
            results[role] = dict(run_id=run_id, content=response["choices"][0]["message"]["content"],
                                 error=None, receipt=response["headpond_receipt"])
    return results
