"""Exercise one fresh --adaptive simulator over HTTP, without provider credentials."""

import sys
from urllib.request import urlopen

from docker_smoke import BASE, call

REVIEW = {"Origin": BASE, "X-HeadPond-Review": "browser"}


def act(action):
    current, _ = call("/api/adaptive")
    return call("/api/adaptive", {"action": action, "token": current["token"]}, headers=REVIEW)[0]


def request(access="public"):
    return call("/api/spend/request", {"access": access, "fixture": "complex"})[0]


def receipt(row):
    return call("/api/runs/" + row["run_id"] + "/receipt")[0]


def check_restricted():
    row = request("restricted")
    assert row["state"] == "local"
    run = receipt(row)
    assert run["workflow"] == "vendor.intake" and run["status"] == "validated"
    assert run["attempts"] and all(a["boundary"] == "private" for a in run["attempts"])


def run():
    assert call("/healthz")[0] == {"status": "ok"}
    assert call("/api/features")[0]["adaptive"] is True
    assert call("/api/workflows")[0]["demo"] is True
    assert call("/api/dashboard")[0]["totals"]["runs"] == 0, "Use a fresh simulator volume."
    for page in ("adaptive", "spend", "private-intake"):
        with urlopen(f"{BASE}/{page}", timeout=10) as response:
            assert f'src="/{page}.js"'.encode() in response.read()
        with urlopen(f"{BASE}/{page}.js", timeout=10) as response:
            assert response.read()

    initial, _ = call("/api/adaptive")
    assert (initial["threshold"], initial["mode"]) == (400, "manual")
    check_restricted()
    quote = request()
    assert quote["state"] == "pending" and not quote["dispatched"]
    approval = {"decision": "approve", "run_id": quote["run_id"], "quote_id": quote["quote_id"]}
    call("/api/spend/decision", approval, expected=403)
    assert receipt(quote)["attempts"] == []
    call("/api/spend/decision", approval, headers=REVIEW)
    call("/api/spend/decision", approval, headers=REVIEW, expected=409)
    hosted = receipt(quote)
    assert hosted["status"] == "validated" and hosted["cost_nano"] > 0
    assert [a["boundary"] for a in hosted["attempts"]] == ["hosted"]

    # The paired simulation must not add fictional charges to the run ledger.
    before = call("/api/dashboard")[0]["totals"]
    act("example")
    act("arm")
    promoted = act("evaluate")
    assert promoted["trial"]["passed"]
    assert (promoted["threshold"], promoted["mode"]) == (1200, "monitor")
    assert call("/api/dashboard")[0]["totals"] == before
    check_restricted()
    local = request()
    assert local["state"] == "local"
    result = receipt(local)
    assert [a["boundary"] for a in result["attempts"]] == ["private"]
    assert 0 < result["cost_nano"] < hosted["cost_nano"]

    call("/api/runs/" + local["run_id"] + "/outcome", {"status": "rejected"}, "PUT", headers=REVIEW)
    restored, _ = call("/api/adaptive")
    assert (restored["threshold"], restored["mode"]) == (400, "manual")
    assert "Automatic rollback" in restored["events"][0]["event"]
    assert request()["state"] == "pending"
    check_restricted()
    print("Verified one-time approval, private routing and automatic cutoff changes 400 -> 1200 -> 400.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 tests/docker_adaptive.py http://127.0.0.1:8097")
    run()
