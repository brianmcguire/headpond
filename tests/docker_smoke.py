"""Assert the complete default HTTP flow against the running Docker preview."""

import json
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"


def call(path, payload=None, method=None, expected=200, headers=None):
    request = Request(
        BASE + path, data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"} | (headers or {}), method=method,
    )
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        assert response.code == expected, (path, response.code, response.read())
        return json.load(response), response.headers


def check_persistence():
    dashboard, _ = call("/api/dashboard?workflow=invoice.extract")
    assert dashboard["totals"]["accepted"] == 1
    assert dashboard["totals"]["attempts"] == 2
    assert dashboard["totals"]["cost_nano"] > 0
    print("Docker restart preserved the validated run and its accepted outcome.")


def run():
    assert call("/healthz")[0] == {"status": "ok"}
    with urlopen(BASE, timeout=10) as response:
        assert b"Routing dashboard" in response.read()
    models, _ = call("/v1/models")
    assert {item["id"] for item in models["data"]} == {"summarize", "ticket.triage", "invoice.extract", "headpond.auto"}
    body = {"model": "invoice.extract", "messages": [{"role": "user", "content": "SYNTHETIC-PRIVATE-TEXT"}]}
    call("/v1/chat/completions", body, expected=403, headers={"Origin": "https://cross-origin.invalid"})
    call("/v1/chat/completions", body | {"model": "not-registered"}, expected=404)
    call("/v1/chat/completions", body | {"stream": True}, expected=400)
    result, headers = call("/v1/chat/completions", body)
    run_id = headers["X-Headpond-Run-Id"]
    assert result["model"] == "demo-standard"
    assert result["usage"]["total_tokens"] > 0
    assert call("/v1/chat/completions", body | {"model": "summarize"})[0]["model"] == "demo-economy"
    assert call("/v1/chat/completions", body | {
        "model": "summarize", "messages": [{"role": "user", "content": "Long text. " * 40}],
    })[0]["model"] == "demo-hosted"
    out = "/api/runs/" + run_id + "/outcome"
    call(out, {"status": "accepted"}, "PUT")
    call(out, {"status": "accepted"}, "PUT")
    call(out, {"status": "rejected"}, "PUT", expected=409)
    dashboard, _ = call("/api/dashboard?workflow=invoice.extract")
    totals = dashboard["totals"]
    assert totals["runs"] == 1 and totals["accepted"] == 1
    assert totals["attempts"] == totals["priced"] == totals["measured"] == 2
    attempts = dashboard["runs"][0]["attempts"]
    assert [item["reason"] for item in attempts] == ["workflow_default", "validation_escalation"]
    assert [item["status"] for item in attempts] == ["validation_failed", "validated"]
    assert all(item["boundary"] == "private" and item["usage_source"] == "simulated" for item in attempts)
    assert totals["cost_nano"] == sum(item["cost_nano"] for item in attempts)
    assert totals["input_tokens"] == sum(item["input_tokens"] for item in attempts)
    assert "SYNTHETIC-PRIVATE-TEXT" not in json.dumps(dashboard)
    assert call("/api/dashboard?mode=openai")[0]["totals"]["runs"] == 0
    # Use the memo case so the invoice restart-persistence assertion still tests one accepted run.
    comparison, _ = call("/api/comparisons", {"workflow": "summarize"})
    arms = comparison["arms"]
    assert arms["explicit"]["run_id"] != arms["automatic"]["run_id"]
    record = call("/api/dashboard?workflow=summarize")[0]["comparisons"][0]
    assert record["automatic"]["workflow"] == record["expected"] == "summarize"
    assert record["automatic"]["deployments"] == "private-economy"
    assert record["explicit"]["deployments"] == "hosted-standard"
    assert record["automatic"]["cost_nano"] < record["explicit"]["cost_nano"]
    call("/api/comparisons", {"workflow": "summarize", "text": "unapproved fixture"}, expected=400)
    call("/v1/chat/completions", body | {"model": "headpond.auto"}, expected=422)
    print("Verified route selection, private escalation, attempt costs, outcome idempotency, and dashboard totals.")


if __name__ == "__main__":
    if "--persisted" in sys.argv[2:]:
        check_persistence()
    else:
        run()
