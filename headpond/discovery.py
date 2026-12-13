"""Read a provider catalog on demand. Never dispatch prompts or change deployments."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
import json
import re
from urllib import request
from urllib.error import HTTPError
from urllib.parse import urlsplit

from . import models, providers
from .router import RequestError

OPENAI = "https://api.openai.com/v1"
OPENROUTER = "https://openrouter.ai/api/v1"
PRICING = "https://developers.openai.com/api/docs/pricing.md"
MAX_BYTES = 6 * 1024 * 1024
MAX_MODELS = 2000
READ_ERRORS = (OSError, HTTPException, ValueError, RecursionError, OverflowError, InvalidOperation)


def authorize(body, token, previous):
    if (set(body) != {"seed", "revision", "id", "endpoint", "boundary", "auth", "key"}
            or body["boundary"] not in ("hosted", "private")):
        raise ValueError("Check the connection fields.")
    local = models.validate_endpoint(body["endpoint"], body["boundary"])
    return models.resolve_key(token, body, previous, local)


def read(url, secret=None):
    headers = {"User-Agent": "Headpond/1.0", "Accept": "text/markdown" if url == PRICING else "application/json"}
    if secret:
        headers["Authorization"] = "Bearer " + secret
    opener = request.build_opener(request.ProxyHandler({}), providers.NoRedirect())
    with opener.open(request.Request(url, headers=headers), timeout=10) as response:
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Oversized catalog")
        return data.decode("utf-8")


def dollars(value, per_token=False):
    """Normalize explicit USD rates to decimal strings accepted by the model editor."""
    if not isinstance(value, (str, int, Decimal)) or isinstance(value, bool):
        return None
    raw = str(value)
    if len(raw) > 40 or not re.fullmatch(r"\d+(?:\.\d+)?(?:[Ee][+-]?\d{1,3})?", raw):
        return None
    number = Decimal(raw)
    if not number:
        return "0"
    if per_token:
        number = number.scaleb(6)
    if number > 10000 or number.adjusted() < -27:
        return None
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text if len(text) <= 30 else None


def standard_rates(markdown):
    # Ignore batch, priority, long-context, cache, and non-text tables.
    before, _, table = markdown.partition("### Standard pricing data\n")
    if "Prices per 1M tokens." not in before:
        return {}
    rates = {}
    source = None
    for line in table.splitlines():
        if not line.strip():
            continue
        if not line.startswith("|"):
            break
        cells = [s.strip() for s in line.strip("|").split("|")]
        if cells[0] == "Model":
            source = {("Input", "Output"): "OpenAI standard",
                      ("Short context input", "Short context output"): "OpenAI standard · short context"
                      }.get(tuple(cells[1:3]))
        elif source and len(cells) >= 3 and all(c.startswith("$") for c in cells[1:3]):
            name = re.sub(r" \(<[^()]+ context length\)$", "", cells[0])
            prices = [dollars(c[1:]) for c in cells[1:3]]
            if None not in prices:
                rates[name] = (*prices, source)
    return rates


def quote(row, base, rates):
    price = row.get("pricing")
    price = price if isinstance(price, dict) else {}
    if price.get("currency", row.get("currency", "USD")) not in ("USD", "usd"):
        return None, None, None
    if base == OPENROUTER:
        return dollars(price.get("prompt"), True), dollars(price.get("completion"), True), "OpenRouter"
    fields = ("input_usd_per_million", "output_usd_per_million")
    if any(key in price or key in row for key in fields):
        incoming, outgoing = (dollars(price.get(key, row.get(key))) for key in fields)
        return incoming, outgoing, "Provider catalog"
    if base == OPENAI and isinstance(row.get("id"), str):
        return rates.get(row["id"], (None, None, None))
    return None, None, None


def parse_catalog(payload, base, secret, rates):
    rows = payload.get("data", payload.get("models")) if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Invalid catalog")
    found = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("id") or row.get("model") or row.get("name")
        if (not isinstance(name, str) or not 0 < len(name) <= 300 or name.strip() != name
                or not name.isprintable() or name in found or (secret and secret in name)):
            continue
        arch = row.get("architecture")
        outputs = arch.get("output_modalities") if isinstance(arch, dict) else None
        if isinstance(outputs, list) and "text" not in outputs:
            continue
        incoming, outgoing, source = quote(row, base, rates)
        found[name] = dict(id=name, input_usd_per_million=incoming, output_usd_per_million=outgoing,
                           source=source if incoming is not None or outgoing is not None else None)
        if len(found) == MAX_MODELS:
            break
    return sorted(found.values(), key=lambda item: item["id"].casefold())


def discover(endpoint, boundary, secret):
    base = endpoint.removesuffix("/chat/completions")
    try:
        try:
            data = read(base + "/models", secret)
        except HTTPError as error:
            error.close()
            if not (boundary == "private" and not secret and urlsplit(base).path == "/v1"
                    and error.code in (404, 405)):
                raise
            data = read(base.removesuffix("/v1") + "/api/tags")
        payload = json.loads(data, parse_float=Decimal, parse_int=Decimal)
        rates, warning = {}, ""
        if boundary == "hosted" and base == OPENAI:
            try:
                rates = standard_rates(read(PRICING))
            except READ_ERRORS as error:
                if isinstance(error, HTTPError):
                    error.close()
            if not rates:
                warning = "OpenAI prices unavailable. Enter your rates or try again later."
        items = parse_catalog(payload, base, secret, rates)
    except READ_ERRORS as error:
        if isinstance(error, HTTPError):
            error.close()
        denied = isinstance(error, HTTPError) and error.code in (401, 403)
        message = ("The provider denied access. Check your key and model list permissions." if denied else
                   "Could not read the model list. Check the endpoint or enter a model manually.")
        raise RequestError("discovery_failed", message, 502) from None
    if not items:
        raise RequestError("empty_catalog", "No models found. Check access or enter a model manually.", 502)
    if len(items) == MAX_MODELS:
        warning = (warning + " Showing the first 2,000 models.").strip()
    return dict(models=items, warning=warning, checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
