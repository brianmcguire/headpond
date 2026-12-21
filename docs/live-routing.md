# Enable automatic adaptive routing on your own workflow

Use the **standard Headpond gateway** on port 8080. A workflow owner can authorize one routing change, review real answers and let the gateway apply that change when the evidence qualifies. The same workflow ID continues to work in your app and in OpenClaw. No JSON editing is required.

**Where does the money go?** Each installation supplies its own provider endpoints and credentials. Enabling the pilot, previewing an estimate and saving reviews send no prompts to a model. **Run comparison** sends the text once to each selected provider. A provider may bill its configured account even when an answer is rejected. A local model also has infrastructure costs. The gateway uses the rates you enter to estimate those costs. Neither the source distribution nor the OpenClaw skill includes a provider account.

If you share a gateway, calls use the gateway owner’s configured accounts. Keep Headpond on a trusted host with loopback access. The designer token protects configuration and paired reviews. Ordinary inference and business outcome endpoints are local and have no tenant authentication. Do not expose this service directly to the internet. The [separate simulator](adaptive-routing.md) lets you practice without connecting a provider.

## 1. Start the gateway

For an existing installation, [back up and upgrade](agent-costs.md#upgrade-an-existing-installation) and retain its database, volumes and designer token. For a new installation, clone the repository and enter a long random designer token at the hidden prompt. Save it in your password manager. Use Bash and Docker Compose v2.

```bash
git clone https://github.com/brianmcguire/headpond.git
cd headpond
read -rs -p "Designer token: " HEADPOND_DESIGNER_TOKEN
export HEADPOND_DESIGNER_TOKEN
docker compose up --build --wait
curl -fsS http://127.0.0.1:8080/healthz
```

Look for `{"status":"ok"}` (spacing may differ). Open the [dashboard](http://127.0.0.1:8080/) manually. The [Python startup guide](models.md#1-enable-operator-access) works without Docker. Use one gateway process per database and the same designer token on restart. The operator token is separate from every provider key. Installing a skill alone never starts the gateway.

## 2. Register two models

Open [Models](http://127.0.0.1:8080/models) and enter your designer token.

1. Register a **Local / private** deployment. Choose a provider or enter its OpenAI-compatible endpoint. From Docker, a provider on your Mac may be reachable through `host.docker.internal`. Verify the endpoint and network boundary yourself.
2. Choose **Connect & discover** or enter the served model manually. Review both USD rates per million tokens. Enter a realistic rate for self-hosting. Blank means unknown. Use zero only for a cost you deliberately value at zero.
3. Choose **Register model**. Repeat for your approved baseline. A hosted endpoint requires HTTPS. Enter provider credentials only in the model form or use your operator-managed configuration. **Test connection** may incur charges.
4. Verify both deployments return buffered chat responses, completion status and token usage. Distinct models on one server or separate endpoints are supported. Locked credentials, missing rates or identical targets prevent a pilot.

[Provider setup, credential handling and troubleshooting](models.md)

## 3. Publish your workflow

Open [Workflow designer](http://127.0.0.1:8080/designer). Select an existing workflow or choose **New workflow**. For example, a team might create `release.brief` to turn release notes into a short customer update.

| Setting | Example | Why it matters |
| --- | --- | --- |
| Business task | Release brief, with a fictional sample | Your application supplies the real text with each request. |
| Data boundary | General, private and hosted | Use hosted only for data approved for that provider. Restricted workflows must use two private deployments. |
| Model routing | Private model first, baseline second, threshold 400 | With two eligible routes, inputs of 400 characters or more start on the second deployment. |
| Output checks | 256 output tokens, complete nonempty text | Choose checks that suit the workflow. A reply can pass the automated check and still be wrong. |
| Intake | Explicit workflow ID, or labeled examples for automatic intake | Inferred work stays private. With a hosted baseline only the private model remains eligible for inferred work. |

Preview and select **Publish workflow**. The existing workflow policy applies immediately. A pilot requires two real, priced deployments, a private primary and a threshold from 1 to 31,999. The special vendor evidence validator belongs to the simulator.

## 4. Authorize one change

Open [Adaptive routing](http://127.0.0.1:8080/routing), unlock it with the designer token and select your workflow. Follow **Prepare this workflow** if it needs changes.

1. Set a **new threshold** greater than the existing one and at most 32,000. Changing 400 to 1,200 moves only requests of 400–1,199 characters onto the private first route. The planner counts all message content. Shorter requests already start privately. Inputs of 1,200 or more still start on the baseline when both deployments are eligible.
2. Set your minimum reviewed pairs (10–500), local acceptance (90–100%) and cost reduction (10–100%). The private model must also equal or beat baseline acceptance.
3. Set a positive **estimate limit per pair**. The sum of both estimated calls must fit under this amount and the gateway operator’s limit, if set. The gateway estimates the maximum output on each call. Actual usage can differ. There is no shared balance or cumulative budget.
4. Read the exact range and deployment in the authorization, check the box and choose **Enable adaptive routing**. No traffic moves at this point. Headpond locks edits to this workflow and its deployments while the pilot runs. You may still work on unrelated workflows.

## 5. Compare and review real examples

Use examples representative of the range you want to move. Include edge cases. Use only text cleared for **both** endpoints. Avoid customer identifiers unless your organization explicitly permits their use.

1. Enter one example within the proposed range. Choose **Preview comparison**. Check both deployments, their boundaries and the combined estimate.
2. Confirm the input may be sent to each model. Choose **Run comparison** once. Both calls use the same input, workflow validator and output cap. A trial has no classifier or fallback. Existing production traffic is never silently copied to create test pairs.
3. Review the two replies independently using the same rubric. For a release brief, check factual accuracy, omissions and whether it is suitable for customers. Mark each **Accept** or **Reject**, then **Save both reviews**. Validation alone never approves the change.
4. Repeat with distinct examples. Headpond detects normalized duplicate input within the pilot. It retains a keyed fingerprint, metering, decisions and run IDs. It does not store comparison text or replies in the ledger. Finish both reviews before leaving the page. If you lose the replies, stop the pilot and begin a new one. Prior calls remain billable.
5. Watch **Cost per accepted result** and **Decision history**. The final qualifying review automatically publishes one revision. No further threshold increases occur without a new pilot.

For each side, divide all estimated inference spend on reviewed examples, including rejected outputs, by that side’s acceptances. The reduction is `100 × (1 − private unit cost / baseline unit cost)`. Headpond requires a positive baseline and accepted examples on each side. Trial spend is tracked separately in the main dashboard. A displayed percentage is specific to the examples and configured rates.

![Example pilot showing eligible routes, a higher cutoff, cost per accepted result and rollback. The example uses test responses and rates.](media/live-routing.png)

*The screenshot shows synthetic results. It makes no prediction about customer savings.*

## 6. Verify the live rule and know how to undo it

From the [dashboard](http://127.0.0.1:8080/) choose the same workflow and preview a request in the changed range. Confirm the model, retry and policy revision. **Preview route** performs no inference. Here is a reproducible 400-character preview for the 400-to-1,200 example.

```bash
python3 - <<'PY'
import json
from urllib.request import Request, urlopen
body = {"model": "release.brief", "messages": [{"role": "user", "content": "Test note " * 40}]}
request = Request("http://127.0.0.1:8080/api/preview", json.dumps(body).encode(),
                  {"Content-Type": "application/json"})
with urlopen(request) as reply:
    plan = json.load(reply)
print(plan["revision"], plan["routes"][0]["deployment"], plan["routes"][0]["reason"])
PY
```

Expect `input_threshold` before and `adaptive_local` after promotion. A previously pinned revision must be previewed again. [Applications](workflows.md#3-connect-an-application) and [OpenClaw](openclaw.md#use-live-adaptive-routing-from-openclaw) continue to use the existing ID.

- **Live traffic.** Regular calls still follow the workflow’s validation and eligible retry rules. Failure of the expanded local attempt can trigger an already authorized retry on the second model. Both calls count. An estimate limit may block a request that now has two potential attempts.
- **Automatic rollback.** A provider error, failed validation, missing usage or recorded rejection on the expanded private route restores the previous threshold for subsequent requests. This includes local validation failure followed by a successful retry. Older pilots, trial reviews and unrelated requests cannot reverse a newer pilot.
- **Manual controls.** Choose **Stop pilot** during evaluation or **Roll back** after promotion. The history remains. Stop active pilots before restoring policy history. Restoring an older snapshot does not grant prior pilot authorization.
- **Restart.** Reviewed progress and the active rule persist in the same database. A comparison awaiting review at restart pauses the pilot. Losing required credentials or disabling operator access on restart restores the original rule.
- **Unexpected costs.** Inspect attempt receipts, rates, and any retry. A failed or unmetered comparison pauses the pilot. Check provider records before starting over. The simulator’s one-time spending queue does not apply to real traffic.

This release adapts one length threshold per workflow. It never adds a provider, changes a data classification, increases a token cap or relaxes a validator.
