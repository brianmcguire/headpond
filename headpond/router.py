"""Select an approved deployment, validate its output and record all attempts."""

from time import monotonic, time

from . import providers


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
    if not isinstance(alias, str) or alias not in policy.workflows:
        raise RequestError("unknown_workflow", "The model must be a configured workflow ID.", 404)
    workflow = policy.workflows[alias]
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
    requested = body.get("max_completion_tokens", body.get("max_tokens", workflow.max_output_tokens))
    if type(requested) is not int or not 1 <= requested <= workflow.max_output_tokens:
        raise RequestError("invalid_token_limit", f"The workflow limit is {workflow.max_output_tokens} output tokens.")
    return workflow, messages, length, requested


def route(policy, ledger, body):
    workflow, messages, length, max_tokens = validate_request(policy, body)
    run_id = ledger.begin(workflow, policy.revision)
    candidates = [(workflow.routes[0], "workflow_default")]
    if workflow.complexity_characters is not None and length >= workflow.complexity_characters:
        candidates = [(workflow.routes[1], "input_threshold")]
    elif len(workflow.routes) == 2:
        candidates.append((workflow.routes[1], "validation_escalation"))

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
            }
            if completion.usage is not None:
                answer["usage"] = completion.usage.as_json()
            return run_id, answer

    ledger.finish(run_id, "validation_failed")
    raise RequestError("validation_failed", "No allowed deployment passed workflow validation.", 502, run_id)
