"""Operator-managed chat deployments. Workflow snapshots only reference their IDs."""

from dataclasses import dataclass, field
from hashlib import pbkdf2_hmac
import ipaddress
import json
import os
import re
from urllib.parse import urlsplit

from . import providers
from .policy import identifier, parse_deployments, text_field
from .router import RequestError

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:  # The original offline demo still works with the standard library.
    AESGCM = None


def cipher(token, salt):
    return AESGCM(pbkdf2_hmac("sha256", token.encode(), salt, 600_000, dklen=32))


def binding(seed, name, endpoint):
    return json.dumps([seed, name, endpoint]).encode()


def encrypt(token, secret, context):
    if AESGCM is None:
        raise ValueError("Install requirements.txt on the gateway to store API keys.")
    salt, nonce = os.urandom(16), os.urandom(12)
    return salt + nonce + cipher(token, salt).encrypt(nonce, secret.encode(), context)


def decrypt(token, blob, context):
    if not token or AESGCM is None:
        return None
    try:
        return cipher(token, blob[:16]).decrypt(blob[16:28], blob[28:], context).decode()
    except (InvalidTag, ValueError):
        return None  # Keep the model locked until the operator replaces its key.


@dataclass(frozen=True)
class Registration:
    entry: dict
    sealed: bytes | None = field(repr=False)
    secret: str | None = field(repr=False)

    @property
    def status(self):
        return "saved" if self.secret else "locked" if self.sealed is not None else "none"


def load(db, seed, token):
    db.execute("""CREATE TABLE IF NOT EXISTS registered_models (
        seed TEXT NOT NULL, name TEXT NOT NULL, config TEXT NOT NULL, sealed BLOB,
        PRIMARY KEY(seed, name))""")
    registry = {}
    for name, config, blob in db.execute(
            "SELECT name, config, sealed FROM registered_models WHERE seed=?", (seed,)):
        entry = json.loads(config)
        context = binding(seed, name, entry["endpoint"])
        secret = decrypt(token, blob, context) if blob is not None else None
        registry[name] = Registration(entry, blob, secret)
    return registry


def credentials(registry):
    return {k: v.secret for k, v in registry.items() if v.sealed is not None}


def validate_endpoint(url, boundary):
    text_field(url, "Endpoint", 2048)
    if not re.fullmatch(r"[!-~]+", url) or any(c in url for c in ("?", "#", "@", "\\")):
        raise ValueError("Use a plain completion URL without credentials, query or fragment.")
    try:
        parsed = urlsplit(url)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        raise ValueError("Check the endpoint hostname and port.") from None
    if (not host or port == 0 or parsed.netloc.endswith(":") or "%" in parsed.netloc
            or not parsed.path.endswith("/chat/completions")):
        raise ValueError("Use the full endpoint ending in /chat/completions.")
    local = host in ("localhost", "host.docker.internal")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", host):
            raise ValueError("Check the endpoint hostname.") from None
    else:
        if address.is_link_local or address.is_multicast or address.is_unspecified:
            raise ValueError("Choose a local model server or hosted provider address.")
        local = address.is_loopback
    if boundary == "hosted" and parsed.scheme != "https":
        raise ValueError("Hosted endpoints require HTTPS.")
    if parsed.scheme not in ("https", "http"):
        raise ValueError("Use HTTP or HTTPS.")
    return local


def prepare(seed, token, name, body, previous):
    identifier(name, "deployment ID")
    keys = {"seed", "revision", "id", "create", "boundary", "model", "endpoint",
            "input_usd_per_million", "output_usd_per_million", "auth", "key"}
    if set(body) != keys or type(body["create"]) is not bool:
        raise ValueError("Provide a complete model configuration.")
    if body["create"] == bool(previous):
        raise ValueError("This deployment ID is already registered or no longer available.")
    entry = {key: body[key] for key in ("model", "boundary", "endpoint",
                                       "input_usd_per_million", "output_usd_per_million")}
    entry["adapter"] = "openai"
    url = entry["endpoint"]
    if name in ("headpond.auto", "local-intake"):
        raise ValueError("Choose an ID that is not reserved for local intake.")
    local = validate_endpoint(url, entry["boundary"])
    for key in ("input_usd_per_million", "output_usd_per_million"):
        if entry[key] is not None and not (isinstance(entry[key], str) and
                                         re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", entry[key])):
            raise ValueError("Prices must be nonnegative decimals or blank for unknown.")
    parse_deployments({name: entry})
    entry["model"].encode("utf-8")
    secret = resolve_key(token, body, previous, local)
    sealed = None
    if secret:
        if any(secret in value for value in (name, entry["model"])):
            raise ValueError("Keep the provider key out of model names and endpoints.")
        sealed = previous.sealed if body["auth"] == "keep" else encrypt(
            token, secret, binding(seed, name, url))
    return Registration(entry, sealed, secret)


def resolve_key(token, body, previous, local):
    url, auth = body["endpoint"], body["auth"]
    if auth != "none" and urlsplit(url).scheme == "http" and not local:
        raise ValueError("Use HTTPS to send a key beyond loopback or the Docker host.")
    if auth == "replace":
        secret = body["key"]
        if not isinstance(secret, str) or not re.fullmatch(r"[!-~]{1,4096}", secret):
            raise ValueError("Enter a bearer key without spaces or line breaks.")
        if secret == token:
            raise ValueError("Use a provider key separate from your designer token.")
        if secret in url:
            raise ValueError("Keep the provider key out of the endpoint.")
        return secret
    if body["key"] != "":
        raise ValueError("Choose Replace key to enter a new credential.")
    if auth == "none":
        return None
    if auth != "keep" or not previous or not previous.secret:
        raise ValueError("Supply a new provider key or select no authentication.")
    if url != previous.entry["endpoint"]:
        raise ValueError("Re-enter the key for the new endpoint or explicitly remove authentication.")
    return previous.secret


def test_connection(name, registration):
    deployment = parse_deployments({name: registration.entry}, credentials({name: registration}))[name]
    try:
        result = providers.openai_complete(deployment, [{"role": "user", "content": "Reply with OK."}], 16)
    except providers.ProviderError as error:
        raise RequestError("test_failed", "Connection test failed (" + str(error) + "). Check the endpoint, model and key.", 502) from error
    usage = result.usage
    return {"usage": usage.as_json() if usage else None,
            "cost_nano": usage.cost_nano(deployment) if usage else None}
