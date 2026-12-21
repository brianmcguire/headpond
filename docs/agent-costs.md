# Preview a route and read its receipt

[Use automatic adaptive routing on a real workflow](live-routing.md) to compare local and hosted models with your own rates and human reviews. The standard gateway tracks paired test spend separately from business outcomes.

An agent can ask two different questions. **What could this request cost?** Preview the route before calling a model. **What did the run consume?** Look up the receipt after execution, including classification and retries. A separate review determines whether the result counts as accepted.

[Try the automatic routing simulator](adaptive-routing.md) to practice a one-time spending decision. A hard estimate limit still stops dispatch. A simulated per-attempt approval is a separate check, and neither decision records acceptance.

## Upgrade an existing installation

Use the [v1.3.0 gateway](https://github.com/brianmcguire/headpond/releases/tag/v1.3.0) with the [1.3.1 OpenClaw skill](https://clawhub.ai/brianmcguire/skills/headpond). If the v1.3.0 gateway is already running, skip to step 4 for the [skill update](openclaw.md#tool-scope). For a first installation, start with [the demo](#try-it-without-credentials).

1. **Keep the existing data.** Note your startup settings, policy path, database location and port. Back up your policy, data directory or named volume, and any provider key material before upgrading. Keep local changes separate from the release files.
2. **Update the gateway first.** In a clean checkout tracking `main`, run `git pull --ff-only`. If you have local edits or the branches have diverged, stop and reconcile those changes before continuing. For a version-pinned deployment, use the [v1.3.0 source](https://github.com/brianmcguire/headpond/tree/v1.3.0) with the same settings and storage.
   - **Compose** — From the original project directory, use the same project name, environment and configuration files. Run `docker compose up --build --wait`. Keep the existing `headpond-data` volume. Avoid `down --volumes`, which deletes it.
   - **Python** — Stop the previous process, then rerun your original startup command with the same `HEADPOND_CONFIG`, `HEADPOND_DB`, port and operator settings. If you used the defaults, run `python3 -m headpond`.
3. **Verify the gateway.** Check [health](http://127.0.0.1:8080/healthz) on your configured port. Refresh the [dashboard](http://127.0.0.1:8080), confirm your workflows and previous runs are present, and use **Preview route** on a sample before sending any new work.
4. **Update OpenClaw if you use it.** From the agent's workspace, run `openclaw skills update @brianmcguire/headpond` for a ClawHub installation, then `openclaw skills info headpond`. If the skill has local edits, preserve them before resolving update conflicts. [Test a preview in chat](openclaw.md#preview-a-request-in-chat).

## Try it without credentials

1. Start the [gateway](../README.md#docker-quickstart) using the default demo policy. To use Python 3.11+ from this checkout, run `python3 -m headpond` and leave the terminal open.
2. Open [the dashboard with the retry example selected](http://127.0.0.1:8080/?workflow=invoice.extract). Leave the sample text as provided. This demonstration uses synthetic responses and prices.
3. Enter `0.001` under **Limit (USD)** and click **Preview route**. The estimate of $0.0028598 includes the possible retry. Sending is blocked. The preview adds no runs or attempts.
4. With the demo policy, set the limit to `0.005` and preview again. If both private deployments fit and you want to run the sample, click **Send request** once.
5. Check **Run receipt**. The first reply failed validation after 40 tokens. The second passed after 64. Together the calls used 104 tokens at an estimated cost of $0.0005566. The initial estimate allowed for the full output cap on each attempt. The difference between estimate and metered usage is not a saving.
6. Check the response against the input and choose **Accept outcome** or **Reject outcome**. Open **View JSON receipt** to see the updated decision. On a fresh ledger, one acceptance makes **Cost per accepted result** $0.0005566. Rejected and failed work still contributes spend.

![Two private attempts and a limit checked before dispatch](media/route-estimate.png)

![The completed receipt with validation status and a separate review decision](media/run-receipt.png)

## Plan for retries

Expand **Plan a budget for retries**. Set the remaining budget, number of requests and expected percentage that will need one additional execution attempt. With $50 left, 1,000 requests and a 10% retry rate, plan for 1,100 attempts. This yields $0.045454545 per attempt and $0.05 per request. **Use per-request amount** fills the request form without sending anything. It does not reserve funds. Classifier charges, tools, reviewer time and other overhead need separate planning.

## Set an operator limit

From an existing checkout, choose one startup command. Keep any existing configuration and data paths. The example sets a five-cent estimate limit per workflow request.

```sh
HEADPOND_MAX_ESTIMATE_USD=0.05 python3 -m headpond
```

```sh
HEADPOND_MAX_ESTIMATE_USD=0.05 docker compose up --build --wait
```

The dashboard displays the operator limit. Supply it on each startup. An unset limit preserves the previous behavior. Zero blocks positive estimates. The stricter of the operator and request limits wins. Unknown prices block execution under a limit. The intake comparison checks each arm separately before either runs. The adaptive pilot checks both estimates together before calling either provider. The form's optional limit applies only to **Send request**. The operator setting covers workflow calls, including demo and comparison requests. It excludes the operator's separate **Test connection** diagnostic.

An estimate uses one input token per four UTF-8 content bytes rounded up, four tokens per message and three per request for formatting. It assumes the output limit on every eligible execution attempt. Actual tokenization, provider fees and billing can differ. **This controls the estimate per request.** It does not impose a cumulative spending cap, reserve a shared budget, authenticate a reviewer or queue approvals.

For automatic intake, the embedded classifier can match locally during preview. If a policy needs a model call to classify the text, a preview or estimate-limited automatic request stops with HTTP 422. Keep the original data boundary and ask the operator to choose an appropriate explicit workflow. Explicit workflows can allow hosted models.

## Use the OpenClaw helper

The following commands use the helper included in the gateway checkout. Run them from the project root in a second terminal with the default demo policy running. For an installed skill, set `helper` to the corresponding script in the folder reported by `openclaw skills info headpond`.

```sh
helper=skills/headpond/scripts/headpond_call.py
python3 "$helper" --list-workflows
echo '{"workflow":"summarize","text":"Summarize the project update."}' | python3 "$helper" --preview --max-estimate-usd 0.01
```

Check the model, boundary, retry, revision and `decision`. The default demo should return `within_limit` and revision `demo-intake-v2`. Stop on `over_limit` or `unpriced`. If you decide to proceed, keep the same text and limit and pass the revision from the preview. The command below assumes the unchanged default policy.

```sh
echo '{"workflow":"summarize","text":"Summarize the project update."}' | python3 "$helper" --stdin-json --revision demo-intake-v2 --max-estimate-usd 0.01
```

Read the saved receipt later with `python3 "$helper" --receipt RUN_ID`, replacing `RUN_ID` with the returned ID. This lookup never replays the task. A policy revision check catches changes to that revision label. It is not a signed approval or a binding quote.

## Call from an application

- Send the normal chat body to `POST /api/preview`. Inspect `routes`, `estimated_cost_nano`, `revision`, `limit_nano` and `decision` (`no_limit`, `within_limit`, `over_limit` or `unpriced`). The gateway receives your text but makes no model calls and writes no run.
- After review, send the same body to `POST /v1/chat/completions`. Optional fields are `headpond_policy_revision` and `headpond_max_estimate_usd` (decimal string, up to nine fractional digits, below $1 million). A changed revision, unknown cost under a limit or an over-limit plan returns HTTP 409 before dispatch. Do not automatically resubmit.
- The final completion's `usage` is unchanged. Use `headpond_receipt` for totals across all attempts. For a failed call, check the `X-Headpond-Run-Id` response header. Look up a run with `GET /api/runs/{run_id}/receipt` even if it has left the dashboard’s recent list.
- Divide `cost_nano` by 1,000,000,000 for USD. Missing usage or pricing leaves the corresponding total unknown. Each attempt reports its usage source. The receipt omits request and reply text, provider credentials and endpoint URLs. Review the response while it is available. The receipt cannot reproduce it.

Use the gateway on trusted loopback only. Keep provider keys and designer tokens out of agent prompts.
