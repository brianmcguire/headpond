# Implementing Headpond in an environment

For the new OpenClaw demo, [start the adaptive simulator](adaptive-routing.md) on port 8097. It uses separate storage, fictional data and simulated rates. Use the steps below for your own gateway and business policies.

**Start the Headpond gateway first.** It serves the dashboard and handles requests from applications and OpenClaw. Choose the [Docker demo](../README.md#docker-quickstart) or [start with operator access](models.md#1-enable-operator-access) to configure your own models. Installing the OpenClaw skill does not start the gateway.

[Routing diagram](../README.md#how-routing-works) · [Interactive diagrams](diagrams/README.md) · [Configure a business workflow](workflows.md) · [Connect a backend](workflows.md#3-connect-an-application) · [Configure OpenClaw](openclaw.md)

[Use the dashboard designer](designer.md) to publish workflows over registered models. For provider catalogs, [enable the designer with an operator token](designer.md#operator-setup-for-real-models). To manage the base policy in a file, [start with the JSON policy and application walkthrough](workflows.md). For chat, see [OpenClaw setup](openclaw.md). The numbered sections below cover broader pilot planning. The sample YAML contract in section 3 illustrates business requirements. Headpond loads JSON from `HEADPOND_CONFIG`.

## Connect a real endpoint

[Register a local or hosted model visually](models.md) to set its endpoint, credentials and prices without editing JSON. The steps below are the alternative for deployments managed in the host policy file.

1. Start an approved OpenAI-compatible server that supports buffered text chat and `max_tokens`. Check its exact completion URL and served model ID. The upstream may be local or hosted. For hosted deployments, use HTTPS. The private boundary label reflects an operator assertion. Verify the network path and provider configuration yourself.
2. Copy `config/openai.example.json` to `config/openai.local.json`. Update `endpoint` and `model`. Inside Docker Desktop, `host.docker.internal` reaches a service on the host when that service accepts connections from Docker. For Linux Docker Engine, add `--add-host=host.docker.internal:host-gateway` if needed, or use an approved reachable endpoint. Set the configured rates to decimal strings in USD per million tokens, or leave them `null` for unknown cost. Set both to `"0"` only when that is your intended accounting assumption. To use a credential, set `"token_env": "HEADPOND_UPSTREAM_TOKEN"` on the deployment and inject that environment variable with your normal secret process.
3. Build and run a separate container and ledger. Add `-e HEADPOND_UPSTREAM_TOKEN` to the Docker command for a deployment that requires it. Do not include the secret in JSON or on the command line.

   ```bash
   cp -n config/openai.example.json config/openai.local.json
   # Edit config/openai.local.json before continuing.
   docker build -t headpond:local .
   docker run --rm --name headpond-provider -p 127.0.0.1:8081:8080 \
     -e HEADPOND_CONFIG=/app/config/local.json \
     --mount "type=bind,source=$(pwd)/config/openai.local.json,target=/app/config/local.json,readonly" \
     -v headpond-provider-data:/data headpond:local
   ```

4. Open [the provider preview](http://127.0.0.1:8081), use the synthetic summary sample, then expand the run and compare its recorded counts with the upstream's usage for the request. Add another deployment and list both IDs under `routes` to exercise different paths. Bump `revision` and restart after editing policy. A configured input-length threshold can select the second route directly. Otherwise the second route can run after the first completes and fails validation. HTTP errors and timeouts do not automatically retry.
5. Use an allowlisted workflow ID in the chat request. Pass text messages only. The preview excludes tools, streaming, embeddings, model-specific sampling options, and unattended agent traffic. The `ticket` validator checks for `category` from `incident/request/other` and `priority` from `low/medium/high`. The `invoice` validator checks a nonempty `invoice_id` and numeric `subtotal`, `tax`, and `total` with matching arithmetic. When testing those validators on real endpoints, ask the model for the corresponding bare JSON in the messages. Business acceptance remains an explicit dashboard action or a `PUT /api/runs/<id>/outcome` request with `{"status":"accepted"}` or `{"status":"rejected"}`.

The upstream may omit usage. Headpond leaves those attempts unmetered and leaves their costs unknown. It sums reported input and output tokens once, records cached input as a subset when available, and applies the configured input price to all input tokens. Spend is an inference estimate. The preview has no billing reconciliation, tenant authentication, budget reservations, or background retries. It is intended for trusted local testing with synthetic or approved non-sensitive text. Use one process per SQLite ledger. [Configure optional local intake and matched comparisons](local-routing.md).

## 1. Run the offline scorecard

This exercise requires Python 3 and a shell. It makes zero provider calls.

Create a scratch directory. Copy the synthetic fixture and script into it, then run the scorecard.

```bash
mkdir -p headpond-lab
cd headpond-lab

cat > pilot.csv <<'CSV'
route,submitted,accepted,inference_usd,platform_usd,rework_usd
incumbent,1000,970,200.00,40.00,100.00
workflow,1000,970,135.00,45.00,85.00
cheapest,1000,930,110.00,45.00,260.00
CSV

python3 - <<'PY'
import csv
from decimal import Decimal

with open("pilot.csv", newline="", encoding="utf-8") as source:
    print("route             accepted    total USD    USD per accepted")
    for row in csv.DictReader(source):
        submitted = int(row["submitted"])
        accepted = int(row["accepted"])
        cost = sum(
            Decimal(row[field])
            for field in ("inference_usd", "platform_usd", "rework_usd")
        )
        unit_cost = f"${cost / accepted:.3f}" if accepted else "undefined"
        print(f"{row['route']:15} {accepted:4}/{submitted:<7} ${cost:8.2f}    {unit_cost}")
PY
```

Expected totals are **$340**, **$265**, and **$415**. Cost per accepted result is **$0.351**, **$0.273**, and **$0.446**, respectively. In this example, the route with the lowest inference bill costs the most per accepted result. Inference includes classifier spend, where used. The sandbox results are illustrative and do not establish production savings.

## 2. Set up a pilot environment

1. Pick one repeatable workflow whose owner can define acceptance. Invoice extraction is a useful starting point when the application can confirm that required fields and totals match.
2. Use an isolated sandbox or non-production account. Use synthetic or approved de-identified inputs. Put the workflow application, gateway, and model credentials in the appropriate network and secret store for that environment. Keep restricted fixtures in the approved private path.
3. Put two versioned aliases in the gateway catalog. Point `invoice-incumbent-v1` at the current approved deployment. Point `invoice-economy-v1` at a smaller approved deployment. Record the actual model version, provider, region, data handling terms, supported output format and token limits, and effective price schedule for each alias. For a private-only pilot, register two private deployments and restrict network egress.
4. Create a scoped pilot credential with access to those aliases. Configure a spend ceiling and rate limits at the gateway or provider where supported. Use the vendor's deployment and audit documentation. If using LiteLLM as a sandbox target, the full proxy quickstart documents database-backed virtual keys and budgets. LiteLLM is an optional pilot target. [LiteLLM proxy quickstart](https://docs.litellm.ai/docs/proxy/docker_quick_start)
5. Smoke-test both aliases through the same endpoint the application will use. The example assumes an OpenAI-compatible `/v1/chat/completions` endpoint, Bash or a compatible shell, and `curl` and `jq`. Replace the example URL and supply `PILOT_GATEWAY_TOKEN` using your environment's secret injection. Use a scoped pilot credential. Even a small test may incur model charges.

```bash
set -o pipefail
export PILOT_CHAT_URL='https://gateway.example.com/v1/chat/completions'
: "${PILOT_GATEWAY_TOKEN:?Inject the scoped gateway token first}"

for alias in invoice-incumbent-v1 invoice-economy-v1; do
  jq -nc --arg model "$alias" '{
    model: $model,
    messages: [{role: "user", content: "Return the word READY."}],
    stream: false
  }' |
    curl --silent --show-error --fail \
      --header "Authorization: Bearer $PILOT_GATEWAY_TOKEN" \
      --header 'Content-Type: application/json' \
      --data-binary @- "$PILOT_CHAT_URL" |
    jq -e '{id, model, usage} | select(.id != null and .model != null)' ||
    exit 1
done
```

Confirm that both calls succeed, that gateway telemetry shows the intended deployment for each alias, and that you can retrieve usage. Some gateways return the requested alias in the response. Use the gateway's deployment metadata to verify the actual model.

## 3. Version the workflow contract

Write and review a contract with the workflow and platform owners. The following is an illustrative contract for a private-only invoice workflow. Treat it as a design example to translate into your gateway and application configuration. It is not an installable Headpond schema.

```yaml
workflow: invoice.extract
revision: 1
authorized_application: accounts-payable
data_class: restricted
egress: private_only
routes:
  incumbent: invoice-incumbent-v1
  candidate: invoice-economy-v1
  escalation: invoice-incumbent-v1
limits:
  max_attempts: 2
  max_output_tokens: 400
  max_cost_usd_per_run: "0.03"
acceptance:
  source: accounts-payable-validator
  requires:
    - valid_schema
    - required_fields_present
    - invoice_totals_reconciled
on_no_eligible_route: manual_review
```

The dollar limit is an example. Choose it from real prices, input limits, and fallback costs. Derive the workflow from the authenticated application's allowed aliases and data class from trusted application or ingestion metadata. Caller-written prompt text and headers cannot grant access or relax a restriction. Configure the gateway credential and network egress to enforce the private boundary. If the target cannot enforce a mandatory control, use it for synthetic testing only.

## 4. Wire routing and the outcome ledger

1. **Capture intake.** Generate a workflow run ID at the application edge. Bind it to the tenant, authenticated application, canonical workflow ID, trusted data class, policy revision, and assigned experiment arm. Keep internal identifiers in approved audit storage rather than public metrics labels.
2. **Route deterministically first.** For the control arm, use the incumbent when eligible. For the candidate arm, start with the economy deployment when eligible. Evaluate eligibility and reserve a conservative maximum charge before every dispatch. Include estimated input, the output cap, and applicable non-token charges. If you cannot bound the charge, use the approved review path. Route unresolved or disallowed requests to the approved manual-review path. Configure no automatic retry during the first comparison unless it is part of both arms' documented behavior.
3. **Validate and handle escalation.** Check the buffered output before accepting it. On a retryable quality failure, use the single escalation target only if that deployment is distinct, healthy, within the approved data boundary, and affordable under the remaining cap. Otherwise send to review. Treat a timeout after dispatch as potentially billable. Verify status or usage before resubmitting an ambiguous attempt.
4. **Record all attempts.** Save a decision record for selects and denials. For each provider attempt record the run and attempt IDs, selected deployment and model version, reason, timestamps, status, provider request ID if available, token classes, price revision, and cost state. Distinguish estimated charges, charges calculated from provider-reported usage, and reconciled charges. Keep raw prompts and outputs out of standard telemetry. Treat missing usage as unknown and retain pending reservations until you resolve them.
5. **Record the business outcome.** The authorized workflow application emits a deduplicated outcome keyed by tenant, workflow, and run ID. Record the validator or reviewer version and whether the run is accepted, rejected, or pending. A provider HTTP 200 alone does not count as acceptance. Include material reviewer rework against the same run.
6. **Reconcile the comparison.** Aggregate attempt costs to one row per run **before** joining the outcome to avoid counting accepted work more than once. Group by workflow, cohort, and policy revision. Compute acceptance rate, outcome coverage, all-in cost per accepted result, p95 latency, retries, escalations, and policy denials. Use the same currency, allocation method, and outcome window for both arms. Price local compute and include material rework. Show missing billing data and pending outcomes alongside any savings estimate.

Illustrative metric calculation:

```text
acceptance rate          = accepted runs / submitted runs
outcome coverage         = finalized runs / submitted runs
cost per accepted result = (all cohort attempt costs + platform + rework) / accepted runs
unit-cost savings %      = 1 - candidate unit cost / incumbent unit cost
```

Use an undefined value when the denominator is zero. Count every eligible attempt in cohort spend, including cost for failed runs. An estimated or unreconciled cost should stay labeled as such. Do not count cache or reasoning tokens twice when providers report them within broader totals.

## 5. Replay cases and decide whether to launch

Build a labeled case set with routine, difficult, high-impact, and denied requests. Run the two policies on the same cases with comparable prompts, model settings, and validators. Review quality without exposing which model produced the result when practical. For a decision-only shadow, record the proposed route without sending the alternate generation request. Use approved replay or a canary to measure its output quality.

Before deployment, verify each of these:

| Test | Expected result |
| --- | --- |
| Routine private case | The candidate runs only on its private deployment. One outcome is joined to all its attempts. |
| Unknown application, missing policy, or untrusted data label | Denial or the explicitly approved private/manual-review branch. No cloud call. |
| Provider outage | Fallback only to an eligible deployment within the original policy and remaining budget. Otherwise use review or return a typed denial. |
| Budget exhausted or concurrent requests contend for the last budget | Only requests with a durable reservation dispatch. Uncertain estimates cannot be treated as free. |
| Invalid output | At most the approved escalation. A result is counted only after the workflow validator or reviewer accepts it. |
| Incomplete usage or delayed review | The ledger retains the unresolved state, and the dashboard exposes coverage gaps. |
| Change the gateway backend | Repeat the same cases. Verify each mandatory control on the target and stop if a control cannot be enforced. |
| Rehearse rollback | Restore an approved policy that still meets current controls. Keep the original evidence and decision history available. |

Agree on release criteria before seeing results. An example is a 20% improvement in all-in cost per accepted result, no more than a one-percentage-point acceptance drop with a sufficiently powered comparison, p95 within the workflow's service objective, and zero violations in required policy tests. Analyze critical slices separately so aggregate improvements cannot hide a regression.

## 6. Canary and operate

1. Use a stable assignment for a small approved cohort. Keep the incumbent for the rest of the traffic and hold the policy and model versions steady during the comparison.
2. Chart submitted and accepted work, all-in unit cost, actual deployment mix, token breakdown, p95 latency, fallback rate, and missing usage by workflow and policy version. Use a tenant-scoped ledger and aggregated time series. Publish tracing through OpenTelemetry on the platform's approved collection path. [OpenTelemetry GenAI observability](https://opentelemetry.io/blog/2026/genai-observability/)
3. Set alerts tied to the agreed thresholds and document an owner for each. Stop expansion on a critical control violation, quality regression, or incomplete evidence. On rollback, check that the previously approved route is still legal for the current request and that its model version and policies are still valid.
4. Promote only after the acceptance window has matured and the workflow owner, platform owner, and FinOps owner can review the decision. Preserve the model deployment, backend, policy revision, evaluation dataset, metrics, and rollback record.

## 7. Build and deploy the standalone runtime

Use this checklist to take the Headpond preview toward production. The quickstart builds a local container from the repository. Production deployment artifacts and the controls below are future work.

| Step | Implementation and exit condition |
| --- | --- |
| **1. Build the API boundary** | Start with a single stateless service, buffered text and JSON, and one OpenAI-compatible chat entry point. Bind the caller identity to a tenant and application. Resolve only permitted workflow aliases. Add health and readiness checks for policy and ledger availability. |
| **2. Compile policy and register deployments** | Load validated, versioned policy snapshots and a catalog of server-controlled model deployments. Compile allowlists, classify unresolved metadata conservatively, and evaluate eligibility before ranking. Reject a rollout when a required control or validator is missing. |
| **3. Integrate two adapters** | Start with a private OpenAI-compatible endpoint and one approved provider API. Normalize model IDs, timeouts, usage, and provider request IDs. Run fixtures for malformed responses, partial usage, and ambiguous delivery. |
| **4. Implement persistence and budgets** | Use a transactional store such as Postgres for reservations, attempts, and authorized outcomes. Use idempotency keys and uniqueness constraints for settlement. Test simultaneous reservations, connection loss, crashes after provider dispatch, and delayed reconciliation. |
| **5. Add optional classification** | Run a small classifier near the gateway with a typed response, timeout, and abstention. Filter by policy before and after consuming its signal. Replay identical cases with rules only and rules plus classifier, and keep the classifier only if it improves the outcome. |
| **6. Deploy to staging** | Build and pin an image by digest. Use a private service endpoint behind your approved ingress, TLS and authenticated workload identity at the boundary, a scoped database credential, and network egress only to registered endpoints. Keep model secrets out of configuration files. Verify mandatory controls and rollback before enabling real traffic. |
| **7. Promote and monitor** | Deploy the same image and reviewed policy independently to production. Run the approved canary and release checks above. Keep migration and rollback procedures for database changes, restore evidence from backup in a rehearsal, and revalidate a policy when model versions, prices, or data boundaries change. |

The workflow owns its acceptance event. The gateway owns the decision and attempt records. Keep those joins stable when you change models, cloud providers, or runtimes.
