"""Load and validate the server-owned workflow catalog."""

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING
from pathlib import Path
from urllib.parse import urlsplit

from . import vendor

if TYPE_CHECKING:
    from .intake import Intake

IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}\Z")
BOUNDARIES = {"private", "hosted"}
VALIDATORS = {"nonempty", "ticket", "invoice", "vendor_intake"}


@dataclass(frozen=True)
class Deployment:
    id: str
    adapter: str
    boundary: str
    model: str
    input_rate: Decimal | None
    output_rate: Decimal | None
    endpoint: str | None
    token_env: str | None
    api_key: str | None = field(default=None, repr=False)
    locked: bool = False


@dataclass(frozen=True)
class Workflow:
    id: str
    label: str
    data_class: str
    routes: tuple[Deployment, ...]
    complexity_characters: int | None
    max_output_tokens: int
    validator: str
    sample: str
    allowed_boundaries: tuple[str, ...] = ("private",)
    # Attached only by the designer to a reviewed, published threshold change.
    pilot_id: str | None = None
    previous_cutoff: int | None = None


@dataclass(frozen=True)
class Policy:
    revision: str
    workflows: dict[str, Workflow]

    intake: "Intake | None" = None
    deployment_catalog: dict[str, Deployment] = field(default_factory=dict, repr=False)

    @property
    def demo(self):
        return all(route.adapter == "demo" for workflow in self.workflows.values() for route in workflow.routes)


def text_field(value, name, limit=300):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} must be a nonempty string of at most {limit} characters")
    return value


def identifier(value, name):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"Invalid {name}")
    return value


def bounded_integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer between {low} and {high}")
    return value


def rate(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 30:
        raise ValueError("Prices must be decimal strings")
    try:
        converted = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("Invalid model price") from error
    if not converted.is_finite() or not 0 <= converted <= 10000:
        raise ValueError("Model price must be between 0 and 10000 USD per million tokens")
    return converted


def load_policy(path):
    return parse_policy(json.loads(Path(path).read_text(encoding="utf-8")))


def parse_deployments(entries, credentials=None):
    credentials = credentials or {}
    deployments = {}
    for name, entry in entries.items():
        identifier(name, "deployment ID")
        adapter, boundary = entry["adapter"], entry["boundary"]
        if adapter not in ("demo", "openai") or boundary not in BOUNDARIES:
            raise ValueError(f"Invalid adapter or boundary for {name}")
        endpoint = token_env = None
        if adapter == "openai":
            endpoint = text_field(entry["endpoint"], "completion endpoint", 2048)
            parsed = urlsplit(endpoint)
            if (parsed.scheme != "https" and not (parsed.scheme == "http" and boundary == "private")
                or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
                or not parsed.path.endswith("/chat/completions")):
                raise ValueError(f"Invalid completion endpoint for {name}")
            if "token_env" in entry:
                token_env = identifier(entry["token_env"], "upstream token environment variable")
        deployments[name] = Deployment(
            name, adapter, boundary, text_field(entry["model"], "model"),
            rate(entry.get("input_usd_per_million")), rate(entry.get("output_usd_per_million")),
            endpoint, token_env, credentials.get(name), name in credentials and not credentials[name],
        )

    return deployments


def parse_policy(raw, credentials=None):
    revision = identifier(raw["revision"], "policy revision")
    deployments = parse_deployments(raw["deployments"], credentials)
    workflows = {}
    for name, entry in raw["workflows"].items():
        identifier(name, "workflow ID")
        boundaries = entry["allowed_boundaries"]
        data_class = entry["data_class"]
        if (not isinstance(boundaries, list) or not boundaries or not set(boundaries) <= BOUNDARIES
            or data_class not in ("general", "restricted")
            or (data_class == "restricted" and set(boundaries) != {"private"})):
            raise ValueError(f"Invalid data boundary for {name}")
        route_names = entry["routes"]
        if not isinstance(route_names, list) or len(route_names) not in (1, 2) or len(set(route_names)) != len(route_names):
            raise ValueError(f"{name} requires one or two distinct configured routes")
        routes = tuple(deployments[route] for route in route_names)
        if any(route.boundary not in boundaries for route in routes):
            raise ValueError(f"A deployment exceeds the allowed boundary for {name}")
        if len({route.adapter for route in routes}) != 1:
            raise ValueError(f"{name} cannot combine demo and real routes")
        threshold = entry.get("complexity_characters")
        if threshold is not None:
            if len(routes) != 2:
                raise ValueError(f"{name} needs two routes to use a complexity threshold")
            bounded_integer(threshold, 1, 32000, "complexity threshold")
        validator = entry["validator"]
        if validator not in VALIDATORS:
            raise ValueError(f"Invalid validator for {name}")
        if validator == "vendor_intake":
            if name not in vendor.WORKFLOWS:
                raise ValueError("The vendor evidence check is for the two bundled intake workflows only.")
            if name == vendor.PRIVATE and data_class != "restricted":
                raise ValueError("The restricted intake workflow must remain private.")
        workflows[name] = Workflow(
            name, text_field(entry["label"], "workflow label"), data_class, routes, threshold,
            bounded_integer(entry["max_output_tokens"], 1, 4096, "max_output_tokens"),
            validator, text_field(entry["sample"], "sample", 2000), tuple(boundaries),
        )
    if not workflows:
        raise ValueError("Configure at least one workflow")
    from .intake import load_intake
    return Policy(revision, workflows, load_intake(raw.get("intake"), workflows, deployments), deployments)
