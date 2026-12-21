# Automatic adaptive routing in the simulator

**Using your own business workflow and models?** Follow [the live routing guide](live-routing.md) on the standard gateway. This page covers the separate offline lab.

Would moving more requests to a local model lower the cost of **accepted work** while preserving the evidence a reviewer needs? The routing lab lets you test that question on the same 956-character request before and after a policy change. You can see the price of a hosted attempt, approve it once, check the result, and make Headpond restore the previous rule when a local result falls short.

**The lab uses fictional packets, simulated models and illustrative USD prices.** You need no provider account or API keys. Keep it on a trusted local machine. The review controls demonstrate a workflow and provide no user authentication or separation of duties.

For the shortest walkthrough, [start the lab](#1-start-the-lab-and-verify-it), [approve one hosted attempt](#4-approve-a-single-hosted-attempt), then [test automatic routing and rollback](#5-test-a-rule-change-and-see-it-roll-back). You can also [use OpenClaw](#7-try-it-from-openclaw-or-a-terminal) or [call the lab from an application](#call-the-lab-from-an-application).

## Choose the right gateway

| What you want to do | Where to start |
|---|---|
| Connect your application, register local or hosted models and define your own policies | [Standard gateway](../README.md#docker-quickstart), normally on port `8080`. Use [Models](models.md) and the [Workflow designer](designer.md). |
| Let Headpond identify a workflow from an unlabeled request | [Automatic intake](local-routing.md). Use `headpond.auto` with labeled examples. Inferred work stays on private deployments, including retries. |
| Try spending approvals and a change to a routing rule based on reviewed outcomes | **Routing lab** on port `8097`. Follow this guide. The controller can change one cutoff on the explicitly selected `vendor.intake.public` example. |

The gateway normally applies the rules you publish. The lab adds a separate, opt-in decision about **when to change a rule**. It keeps its own policy revisions and ledger. Starting it leaves your standard gateway running with its existing configuration. The lab never promotes changes into your other gateway.

## 1. Start the lab and verify it

If you already have a current checkout, open its root folder. For a fresh checkout, run these commands first.

```sh
git clone https://github.com/brianmcguire/headpond.git
cd headpond
```

Choose **one** startup method.

**Docker Compose** builds the gateway, publishes it on the host's loopback interface and waits for the health check.

```sh
docker compose -f compose.adaptive.yaml up --build --wait
```

**Python 3.11 or newer** also works. Use a fresh terminal without a model editor token, custom database path or host override. Leave the process running and use a second terminal for the checks.

```sh
python3 -m headpond --adaptive
```

Verify both the gateway and the feature flag. The first response should include `"status": "ok"` and the second should include `"adaptive": true`.

```sh
curl -fsS http://127.0.0.1:8097/healthz
curl -fsS http://127.0.0.1:8097/api/features
```

Open the [routing dashboard](http://127.0.0.1:8097/). Under **Automatic adaptive routing** you should see **Adaptive routing**, **Spending approvals** and **Vendor intake**. The instructions below assume a fresh [lab policy](../config/adaptive.json) and the default limits.

## 2. Follow a restricted request through review

1. Open [Vendor intake](http://127.0.0.1:8097/private-intake). Expand **See the one-line difference**. Both fictional packets contain source `VEN-001`. Only one has Operations signoff `OPS-001`.
2. Select **Run without signoff**. The extraction can pass validation because it accurately reports the missing evidence. The review card says **Needs evidence**. You can reject the result or supply a new signed packet. Acceptance is blocked.
3. Select **Run with signoff**. On the new **Ready for human review** card, expand **Verified sources**, **Why this model?** and **Attempts, validation, tokens and costs**. Compare the cited records with the packet and confirm the route stayed private.
4. After checking the sources, tick **I checked the cited sources and Operations signoff.** Select **Accept outcome**. The outcome is final for this run. Save the run ID to find its receipt on the dashboard.

The validator checks the supplied fictional records against the known fixture text. Altered records stop before extraction. The model must return the exact vendor ID, source references and signoff status. Missing or invented citations, extra fields and duplicate keys fail validation. The evidence receipt includes source IDs and a packet fingerprint. This exercise cannot authenticate an external document, establish a real signature or authorize a vendor.

## 3. Compare routing rules before dispatch

Open [Configure and compare routes](http://127.0.0.1:8097/private-intake#routing-lab). Select **Public · cloud allowed** and **Long with appendix**. Leave **Local first** at **400** and choose **Preview routing**. The 956-character packet reaches the second route, so you should see `simulated-hosted-economy`. The table shows candidate models, exclusions, configured rates and estimates. Preview creates no model call.

| Strategy | How Headpond selects a model |
|---|---|
| **Local first** | Available for the public example. Below the cutoff, try the dedicated local simulator first. Failed validation can lead to a hosted quote. At or above the cutoff, go directly to the hosted quote. |
| **Economy** | Rank the eligible economy pool by the sum of input and output rates per million tokens. The dedicated local comparison model is outside this pool. The standard private model handles requests at or above the cutoff and eligible validation retries. |
| **Standard private only** | Send every packet to the standard private simulator. This strategy has no length cutoff or second attempt. |

The threshold counts **characters**. The output cap counts **tokens**. For a private-only comparison, select **Restricted · private only** and preview the same long packet. Hosted candidates should be excluded. These examples use explicit workflow IDs, `vendor.intake` and `vendor.intake.public`.

**Preview routing** reads the saved rule. To test an edit, select the workflow, change the strategy or threshold, choose **Apply demo rules**, then **Run selected scenario**. Applying a rule writes a revision and cancels pending quotes. For the next step, leave the public workflow at **Local first** and **400**.

## 4. Approve a single hosted attempt

1. Open [Spending approvals](http://127.0.0.1:8097/spend) and select **Try a public packet**. This submits the long signed packet. The default quote of **$0.0004436** exceeds the automatic limit of **$0.000417**. The hosted attempt waits up to 300 seconds.
2. Check the model, attempt number, policy revision, request fingerprint and price. The quote allows for 170 simulated input tokens and the full 512-token output cap.
3. Choose **Approve once**. The gateway resumes that attempt under the same run ID. Its recorded simulated cost is **$0.0000652** because the response used fewer tokens than the cap. The difference between the quote and recorded cost is unused allowance. Use comparable accepted outcomes to measure savings.
4. Follow **Review evidence**. Check the sources before accepting or rejecting the result. Permission to spend and acceptance of the result are separate decisions.
5. To see the other path, choose **Try a public packet** again, then **Decline**. The quoted attempt never runs. Earlier attempts, if any, remain on that run's receipt.

### How the limits interact

- The [gateway and request estimate limits](agent-costs.md#set-an-operator-limit) check the full eligible route, including a possible retry, before execution. The stricter limit wins. A spending approval cannot override a blocked request.
- The lab checks **each hosted attempt** against the session limit. A quote at or below the limit proceeds automatically. A higher quote pauses, including on a retry. Approval covers only the original request and quoted attempt. Setting the limit to `0` pauses every positive-cost hosted attempt. Private calls skip this approval step.
- Under **Plan a spending limit from a monthly budget**, enter your budget, prior spend, forecast of hosted requests and retry percentage. For $25 remaining, 50,000 requests and 20% needing one retry, the planner allows for 60,000 attempts. **Apply suggested limit** sets the session limit to $0.000416666 per attempt, rounded down. The planner forecasts an allowance. It does not reserve funds or enforce a monthly total.
- Changing the limit or active policy cancels outstanding quotes. A restart expires pending requests and resets the session limit. The session view shows the latest hosted decision for each recent run. The dashboard preserves recorded attempts.

## 5. Test a rule change and see it roll back

Start on [Adaptive routing](http://127.0.0.1:8097/adaptive). **Lab reviews** starts empty on a clean database. Use **Example history** for the quick walkthrough. This assumes 19 accepted results out of 20 on each route. It keeps those labels separate from your ledger.

1. Select **Example history**. Compare local and cloud **Cost per accepted result**. These simulated inputs give a 50% lower local cost per accepted result at the same 95% acceptance rate.
2. Select **Enable auto once**, then **Test a bad citation**. The comparison introduces an incorrect local source reference. **Comparison failed** leaves the cutoff at 400 and disarms the change.
3. Select **Enable auto once** again, then **Run paired check**. Both simulators process a signed packet and one missing signoff. Each must cite the correct evidence, agree on whether to request evidence or send the result to review, and preserve at least a 10% local cost advantage on each case. The test calls neither an external provider nor the spending queue and adds no dashboard runs.
4. After a pass, verify **Local route active**, **Rollback protection on** and a cutoff of **1,200**. The 956-character request now starts locally. The spending limit still applies if a hosted retry becomes necessary.
5. Select **Run public packet**, then **Review evidence**. Find the matching run ID and inspect its simulated local cost of **$0.0000326**. For this rollback exercise, choose **Reject outcome**. This creates a real rejection in your lab ledger.
6. Return to **Adaptive routing** and select **Refresh**. **Previous rule restored** and **Decision history** should show the return to 400. Try the public packet again on **Spending approvals** to confirm it reaches a hosted quote.

For manual control, choose a history source, run the paired check without enabling automation, then select **Apply manually** after a pass. **Dismiss** keeps the current rule. **Disarm** cancels a pending automatic change. **Restore 400** immediately reverses an active promotion without requiring a rejection.

## 6. Use your own lab reviews

To compare outcomes you reviewed yourself, select **Lab reviews**. Each run must use the same long signed public packet, explicit workflow, local-first route pair and 512-token cap. Historical qualifying lab decisions, including a rejection from the walkthrough, still count. For an independent experiment, start with a separate lab database.

1. In [Configure and compare routes](http://127.0.0.1:8097/private-intake#routing-lab), select **Public · cloud allowed**, **Long with appendix** and **Local first**. Set the threshold to `1200` and choose **Apply demo rules**. This manual edit lets you collect local results before enabling adaptive routing.
2. Use **Run selected scenario** and review each result against the same evidence checklist. Collect at least 10 local decisions. Return to the controls and restore `400` with **Apply demo rules**.
3. Open **Adaptive routing** and choose **Lab reviews**. To have Headpond evaluate once as soon as enough reviews qualify, select **Auto once on new reviews** while the evidence is still insufficient. Leave it off if you prefer to review the recommendation first.
4. Collect at least 10 hosted decisions with the same long public packet at 400. Use **Try a public packet** on **Spending approvals**, decide on the quote and review each dispatched result. Declined and expired quotes provide no result to review.
5. Refresh **Adaptive routing**. Expand **Which reviews count and when does the rule revert?** to inspect the run IDs. Headpond shows any remaining reason to hold. If you left automation off, run a fresh paired check and choose **Apply manually** when satisfied.

**Cost per accepted result** is the sum of recorded inference costs across qualifying runs divided by the number accepted. The first deployment gets the cost of every attempt on that run, including retries. Rejections and terminal execution failures count against the route. Unreviewed successful results, restricted packets and different requests stay out of this comparison. A missing price or zero accepted results leaves the metric unavailable.

Headpond requires at least 10 qualifying runs per route, local acceptance of at least 90% and local cost per accepted result at least 10% below hosted. A passing paired check is also required. While monitoring, a failed, unpriced or rejected local attempt on this public workflow under the promoted revision restores 400. With **Lab reviews**, losing the acceptance or cost advantage also restores 400. Monitoring runs as the gateway handles requests. An operator policy edit resets the evaluation. A restart disarms a waiting decision and retains a previously promoted rule under monitoring.

These thresholds illustrate a review process. Repeated synthetic inputs cannot establish savings or quality on a customer workload. For a pilot, compare representative requests on approved deployments at actual rates, use the same review criteria and account separately for latency, infrastructure, tools and human review.

## 7. Try it from OpenClaw or a terminal

Follow the [OpenClaw setup guide](openclaw.md) to install or update the skill. Start this lab on the machine running the helper and set `HEADPOND_PORT=8097` in the helper's execution environment. A browser and a helper running in separate containers have different loopback addresses. The commands below run the bundled helper directly from the repository root.

```sh
HEADPOND_PORT=8097 python3 skills/headpond/scripts/headpond_call.py --routing-status
HEADPOND_PORT=8097 python3 skills/headpond/scripts/headpond_call.py --routing-demo restricted
HEADPOND_PORT=8097 python3 skills/headpond/scripts/headpond_call.py --routing-demo public
```

The status command reports the mode, history source, threshold and next route for the long packet. Each demo command submits one fictional packet. Follow the returned review URL and match its run ID. If the state is `pending`, finish the spending decision in the local browser. **Do not resubmit the request.** Use the same ID to read the receipt after the decision.

```sh
HEADPOND_PORT=8097 python3 skills/headpond/scripts/headpond_call.py --receipt RUN_ID
```

Replace `RUN_ID` with the 32-character ID. In OpenClaw, try this message after configuring the helper port.

> Use Headpond to show the routing status, then submit the public routing demo once. Return the run ID, model, state and review link. Leave spending and outcome decisions to me.

The helper offers no command to approve spending or change policy. OpenClaw's own conversation and tool costs are outside this ledger.

### Call the lab from an application

Use a preview to see the selected deployment, candidate prices, cutoff and reason for the decision. The second command submits the bundled fictional packet once. Run it only if you want a new run.

```sh
curl -fsS http://127.0.0.1:8097/api/vendor/routing/preview \
  -H 'Content-Type: application/json' \
  --data '{"workflow":"vendor.intake.public","fixture":"complex"}'

curl -fsS http://127.0.0.1:8097/api/spend/request \
  -H 'Content-Type: application/json' \
  --data '{"access":"public","fixture":"complex"}'
```

For this fixture endpoint, check the returned `state` even on HTTP 200. A `pending` response carries a quote. Open `/spend#RUN_ID` to decide it. For a dispatched run, use `/private-intake#RUN_ID` for evidence and `GET /api/runs/RUN_ID/receipt` for metering. The separate chat completions API signals a pending quote with HTTP 402 and `X-Headpond-Run-Id`. For your own text and workflow IDs, use the [standard workflow API](workflows.md).

The lab keeps pending request bodies in process memory. SQLite retains run metadata, attempts, verified evidence fields, fingerprints, decisions and policy revisions. The run ledger omits raw request and provider response bodies. Workflow examples you save as configuration persist with the policy, so keep them fictional too.

## Troubleshooting and shutdown

| Symptom | What to check |
|---|---|
| **Set up the routing lab** appears instead of the three controls | Check `/api/features` on port `8097`. The default gateway on `8080` serves the standard experience. If the lab port is busy, use `HEADPOND_ADAPTIVE_PORT=8098 docker compose -f compose.adaptive.yaml up --build --wait` and use port `8098` in browser URLs and `HEADPOND_PORT` for the helper. |
| Python startup rejects the configuration | Use the bundled simulated policy in a separate terminal and database. The lab requires the designer enabled and no `HEADPOND_DESIGNER_TOKEN`. Keep live credentials and provider registration in the standard gateway. |
| No spending prompt appears | Verify the public local-first rule is at 400, use the long packet and check the session limit. At 1,200 this packet starts locally. An `over_limit` response means the separate request estimate check blocked execution first. |
| An approval expired, or the API returned HTTP 402 | For a pending run, open `/spend#RUN_ID` and check the quote. HTTP 402 from chat completions means the attempt is waiting. If the quote expired or the policy changed, check the receipt and preview the current rule before starting a new run. |
| **Operator policy in control** or a stale comparison | Restore the public **Local first** strategy at 400 with the original route pair and 512-token cap. Refresh and reselect the history source. Any changed evidence requires a new paired check. |
| The lab still shows prior runs | Docker persists a separate `adaptive-data` volume. Python uses `data/adaptive.sqlite3` by default and ignores the standard gateway’s `HEADPOND_DB`. For a clean Python experiment after stopping the lab, use a fresh filename with `HEADPOND_ADAPTIVE_DB=data/second-lab.sqlite3 python3 -m headpond --adaptive`. |

To leave the original rule in place, choose **Restore 400** during monitoring, or reset a manually edited public rule in **Configure and compare routes**. To stop the Python process, press **Ctrl+C**. To stop Docker and keep the lab data, run the following command from the checkout.

```sh
docker compose -f compose.adaptive.yaml down
```

Return the helper to the port of your usual gateway. Continue with [your own workflows](workflows.md) or [OpenClaw](openclaw.md).
