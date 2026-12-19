"""Select an approved deployment, validate its output and record all attempts."""

from time import monotonic, time

from . import providers
from .intake import AUTO
from .ledger import new_id


class RequestError(Exception):
    def __init__(self, code, message, status=400, run_id=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.run_id = run_id


def validate_request(policy, body):
    unsupported = set(body) - {"model", "messages", "stream", "max_tokens", "max_completion_tokens"}
    if unsupported or body.get("stream", False) is not False:
        raise RequestError("unsupported_request", "Use buffered text chat without tools or optional sampling controls.")
    alias = body.get("model")
    if not isinstance(alias, str) or (alias not in policy.workflows and not (alias == AUTO and policy.intake)):
        raise RequestError("unknown_workflow", "The model must be a configured workflow ID.", 404)
    workflow = policy.workflows.get(alias)
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 32:
        raise RequestError("invalid_messages", "Send 1 to 32 text messages.")
    if any(
        not isinstance(message, dict) or set(message) != {"role", "content"}
        or message["role"] not in ("system", "user", "assistant")
        or not isinstance(message["content"], str) or not message["content"].strip()
        for message in messages
    ) or not any(message["role"] == "user" for message in messages):
        raise RequestError("invalid_messages", "Use text content and include at least one user message.")
    length = sum(len(message["content"]) for message in messages)
    if length > 32000:
        raise RequestError("input_too_large", "Text is limited to 32,000 characters.")
    if "max_tokens" in body and "max_completion_tokens" in body:
        raise RequestError("invalid_token_limit", "Supply only one output token limit.")
    requested = body.get("max_completion_tokens", body.get("max_tokens"))
    limit = workflow.max_output_tokens if workflow else 4096
    if ("max_tokens" in body or "max_completion_tokens" in body) and (type(requested) is not int or not 1 <= requested <= limit):
        raise RequestError("invalid_token_limit", f"Supply an integer output limit between 1 and {limit}.")
    return workflow, messages, length, requested


def classify(intake, ledger, run_id, messages):
    deployment = intake.classifier
    ledger.attempt(run_id, 0, deployment, "workflow_classification")
    started = monotonic()
    try:
        choice, reply = intake.classify(messages)
    except providers.ProviderError as error:
        ledger.settle(run_id, 0, str(error), round((monotonic() - started) * 1000), deployment)
        ledger.finish(run_id, "classifier_error")
        raise RequestError("classifier_error", "The local classifier could not complete the decision.", 502, run_id) from error
    status = "classified" if choice in intake.examples else "abstained"
    ledger.settle(run_id, 0, status, round((monotonic() - started) * 1000), deployment, reply)
    if status == "abstained":
        ledger.finish(run_id, status)
        raise RequestError(status, "Choose an explicit workflow for this request.", 422, run_id)
    return choice


def plan_routes(workflow, automatic, length):
    # Unlabeled input stays private even if the classifier mistakes its purpose.
    routes = [d for d in workflow.routes if not automatic or d.boundary == "private"]
    if not routes:
        return []
    candidates = [(routes[0], "workflow_default" if len(routes) == len(workflow.routes) else "private_intake")]
    if len(routes) == 2 and workflow.complexity_characters is not None and length >= workflow.complexity_characters:
        candidates = [(routes[1], "input_threshold")]
    elif len(routes) == 2:
        candidates.append((routes[1], "validation_escalation"))
    return candidates


def route(policy, ledger, body, *, pair=None, expected=None):
    workflow, messages, length, requested = validate_request(policy, body)
    automatic = workflow is None
    if automatic:
        run_id = ledger.begin_run(AUTO, "unclassified", policy.intake.mode, policy.revision, "automatic", pair, expected)
        workflow = policy.workflows[classify(policy.intake, ledger, run_id, messages)]
        ledger.assign(run_id, workflow)
    else:
        run_id = ledger.begin_run(workflow.id, workflow.data_class, workflow.routes[0].adapter,
                                  policy.revision, "explicit", pair, expected)
    if requested is not None and requested > workflow.max_output_tokens:
        ledger.finish(run_id, "policy_denied")
        raise RequestError("invalid_token_limit", "The requested output limit exceeds the inferred workflow cap.", 400, run_id)
    max_tokens = requested or workflow.max_output_tokens
    candidates = plan_routes(workflow, automatic, length)
    if not candidates:
        ledger.finish(run_id, "policy_denied")
        raise RequestError("policy_denied", "No eligible private deployment.", 403, run_id)

    for number, (deployment, reason) in enumerate(candidates, start=1):
        ledger.attempt(run_id, number, deployment, reason)
        started = monotonic()
        try:
            completion = providers.complete(deployment, workflow, messages, max_tokens)
        except providers.ProviderError as error:
            ledger.settle(run_id, number, str(error), round((monotonic() - started) * 1000), deployment)
            ledger.finish(run_id, "provider_error")
            raise RequestError(str(error), "The configured deployment could not complete the request.", 502, run_id) from error

        valid = providers.validates(workflow.validator, completion)
        ledger.settle(run_id, number, "validated" if valid else "validation_failed",
                      round((monotonic() - started) * 1000), deployment, completion)
        if valid:
            ledger.finish(run_id, "validated")
            answer = {
                "id": "chatcmpl-" + run_id, "object": "chat.completion", "created": int(time()),
                "model": completion.provider_model or deployment.model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": completion.content},
                             "finish_reason": completion.finish_reason}],
                "headpond_receipt": ledger.receipt(run_id),
            }
            if automatic:
                answer["headpond_workflow"] = workflow.id
            if completion.usage is not None:
                answer["usage"] = completion.usage.as_json()
            return run_id, answer

    ledger.finish(run_id, "validation_failed")
    raise RequestError("validation_failed", "No allowed deployment passed workflow validation.", 502, run_id)


def compare(policy, ledger, alias, *, check=None):
    intake = policy.intake
    if intake is None or not isinstance(alias, str) or alias not in intake.cases:
        raise RequestError("unknown_case", "Choose a configured comparison case.", 404)
    pair = new_id()
    arms = {}
    requests = {strategy: {"model": target, "messages": [{"role": "user", "content": intake.cases[alias]}]}
                for strategy, target in (("explicit", alias), ("automatic", AUTO))}
    # Check both arms before either can incur cost.
    if check:
        for body in requests.values():
            check(body)
    for strategy, body in requests.items():
        try:
            run_id, response = route(policy, ledger, body, pair=pair, expected=alias)
            arms[strategy] = {"run_id": run_id, "content": response["choices"][0]["message"]["content"]}
        except RequestError as error:
            arms[strategy] = {"run_id": error.run_id, "error": error.code}
    return {"pair_id": pair, "expected": alias, "arms": arms}
