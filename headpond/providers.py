"""Deterministic fixtures and a buffered OpenAI-compatible adapter."""

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from . import vendor

MAX_REPLY_BYTES = 1_048_576


class ProviderError(Exception):
    """A dispatch with an unresolved billing outcome."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int | None = None

    def cost_nano(self, deployment):
        if deployment.input_rate is None or deployment.output_rate is None:
            return None
        price = (self.input_tokens * deployment.input_rate + self.output_tokens * deployment.output_rate) * 1000
        return int(price.to_integral_value(rounding=ROUND_HALF_UP))

    def as_json(self):
        usage = {
            "prompt_tokens": self.input_tokens,
            "completion_tokens": self.output_tokens,
            "total_tokens": self.input_tokens + self.output_tokens,
        }
        if self.cached_input_tokens is not None:
            usage["prompt_tokens_details"] = {"cached_tokens": self.cached_input_tokens}
        return usage


@dataclass(frozen=True)
class Completion:
    content: str | None
    finish_reason: str
    usage: Usage | None
    provider_id: str | None
    provider_model: str | None = None


def usable_token_count(value):
    return type(value) is int and 0 <= value <= 1_000_000_000


def read_usage(raw):
    if not isinstance(raw, dict):
        return None
    sent, received = raw.get("prompt_tokens"), raw.get("completion_tokens")
    if not usable_token_count(sent) or not usable_token_count(received):
        return None
    details = raw.get("prompt_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    return Usage(sent, received, cached if usable_token_count(cached) and cached <= sent else None)


def token_estimate(value):
    return max(1, len(re.findall(r"\w+|[^\w\s]", value)))


def demo_complete(deployment, workflow, messages, max_tokens):
    user_text = next(message["content"] for message in reversed(messages) if message["role"] == "user")
    if workflow.validator == "vendor_intake":
        content = json.dumps(vendor.parse_packet(messages))
    elif workflow.validator == "invoice":
        content = (
            '{"invoice_id":"INV-2045"}'
            if deployment.id == workflow.routes[0].id and len(workflow.routes) > 1
            else '{"invoice_id":"INV-2045","subtotal":100.00,"tax":8.00,"total":108.00}'
        )
    elif workflow.validator == "ticket":
        content = '{"category":"incident","priority":"high"}'
    else:
        content = "Demo summary: " + user_text.split(".")[0][:140].strip() + "."
    input_tokens = sum(token_estimate(message["content"]) + 4 for message in messages) + 2
    output_tokens = token_estimate(content)
    if output_tokens > max_tokens:
        return Completion(content[:max_tokens], "length", Usage(input_tokens, max_tokens), None)
    return Completion(content, "stop", Usage(input_tokens, output_tokens), None)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def openai_complete(deployment, messages, max_tokens):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if deployment.locked:
        raise ProviderError("credential_unavailable")
    if deployment.api_key:
        headers["Authorization"] = "Bearer " + deployment.api_key
    elif deployment.token_env:
        token = os.environ.get(deployment.token_env)
        if not token:
            raise ProviderError("credential_unavailable")
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(deployment.endpoint, json.dumps({
        "model": deployment.model, "messages": messages, "stream": False,
        "max_tokens": max_tokens,
    }).encode("utf-8"), headers)
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=20) as response:
            data = response.read(MAX_REPLY_BYTES + 1)
    except urllib.error.HTTPError as error:
        error.close()
        raise ProviderError("upstream_http_error") from error
    except (OSError, ValueError) as error:
        raise ProviderError("upstream_unavailable") from error
    if len(data) > MAX_REPLY_BYTES:
        raise ProviderError("upstream_reply_too_large")
    try:
        document = json.loads(data)
    except (ValueError, RecursionError) as error:
        raise ProviderError("upstream_invalid_json") from error
    if not isinstance(document, dict):
        raise ProviderError("upstream_invalid_json")
    choices = document.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
    message = choice.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    finish_reason = choice.get("finish_reason")
    provider_id = document.get("id")
    provider_model = document.get("model")
    return Completion(
        content if isinstance(content, str) else None,
        finish_reason if finish_reason in ("stop", "length", "content_filter", "tool_calls") else "unknown",
        read_usage(document.get("usage")),
        provider_id if isinstance(provider_id, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,160}", provider_id) else None,
        provider_model if isinstance(provider_model, str) and re.fullmatch(r"[a-zA-Z0-9_./:-]{1,240}", provider_model) else None,
    )


def inference_messages(deployment, workflow, messages):
    """Include the same extraction instructions in live previews and dispatches."""
    if deployment.adapter != "demo" and workflow.validator == "vendor_intake":
        return [{"role": "system", "content": vendor.INSTRUCTIONS}, *messages]
    return messages


def complete(deployment, workflow, messages, max_tokens):
    if deployment.adapter == "demo":
        return demo_complete(deployment, workflow, messages, max_tokens)
    return openai_complete(deployment, inference_messages(deployment, workflow, messages), max_tokens)


def validates(validator, completion):
    if completion.finish_reason != "stop" or not completion.content or not completion.content.strip():
        return False
    if validator == "vendor_intake":
        # A vendor response needs the original evidence and must go through candidate_valid.
        return False
    if validator == "nonempty":
        return True
    try:
        value = json.loads(completion.content, parse_float=Decimal)
    except (ValueError, RecursionError):
        return False
    if not isinstance(value, dict):
        return False
    if validator == "ticket":
        return value.get("category") in ("incident", "request", "other") and value.get("priority") in ("low", "medium", "high")
    invoice_id = value.get("invoice_id")
    amounts = [value.get(key) for key in ("subtotal", "tax", "total")]
    return (
        isinstance(invoice_id, str) and bool(invoice_id.strip())
        and all(type(amount) in (int, Decimal) and Decimal(amount).is_finite()
                and 0 <= amount <= 1_000_000_000 for amount in amounts)
        and amounts[0] + amounts[1] == amounts[2]
    )
