# Headpond

**Route language models by business workflow and measure the cost of an accepted result.**

An invoice, a support ticket, and a long memo land in the same app. The finance team needs fields that reconcile. Support needs a category and priority. The memo needs a readable summary. Headpond lets the app name the job and lets the team responsible for that job decide which models may do it.

Headpond is an open-source, standalone model gateway. Each workflow has a versioned policy that names eligible deployments, sets an output-token limit, and defines how to check the reply. In the local demo, a short summary goes to an economy model. A longer summary can go directly to a hosted model. A restricted invoice can use either of two private deployments. You can change these rules without changing the workflow ID in your application.

Follow the invoice through one run. The first model returns the invoice number and leaves out the amounts. Headpond records the failed check and sends the request to the second approved private model. Its reply contains a $100 subtotal, $8 tax, and a $108 total. The arithmetic passes. A reviewer can now accept or reject the result. Both attempts count toward the cost of delivering that one invoice.

The dashboard joins those decisions in one place. Developers can trace a run from request to model. Workflow owners can see which outputs pass validation and which are accepted. Finance teams can compare the inference cost of producing accepted work, including failed attempts. The built-in demo uses synthetic replies and prices. Measuring customer savings requires a comparable baseline and real acceptance decisions.

[![Headpond demo. Which model gets the job?](docs/media/headpond-youtube-thumbnail.jpg)](https://youtu.be/XUVMM-t6N-U)

[Watch the two-minute walkthrough on YouTube](https://youtu.be/XUVMM-t6N-U) · [Download the MP4 and English captions](https://github.com/brianmcguire/headpond/releases/tag/headpond-demo-v1) · [Install the OpenClaw skill](https://clawhub.ai/brianmcguire/skills/headpond)

## Docker quickstart

1. Install Docker with Compose v2, start Docker, and run:

   ```bash
   git clone https://github.com/brianmcguire/headpond.git
   cd headpond
   docker compose up --build --wait
   ```

2. Open [the local dashboard](http://127.0.0.1:8080) and select **Run demo requests**. The short summary uses the economy deployment. The longer summary crosses the input threshold and uses the simulated hosted route. The invoice stays on private routes and records two attempts because its first reply fails validation. No provider accounts or API keys are needed for this demo.
3. Expand an invoice run in **Recent requests** to see both attempts, route reasons, tokens, and costs. Select **Accept outcome** to update spend per accepted result. Filter by **Workflow** to isolate its totals.
4. Try a request from your terminal. The `model` field is the workflow ID. The response `model` identifies the selected upstream model, and `X-Headpond-Run-Id` identifies the recorded run.

   ```bash
   curl -fsS -i http://127.0.0.1:8080/v1/chat/completions \
     -H 'Content-Type: application/json' \
     --data '{"model":"ticket.triage","messages":[{"role":"user","content":"The login page is down after maintenance."}]}'
   ```

Run `docker compose down` when finished. The named volume retains activity. If port 8080 is busy, run `HEADPOND_PUBLISHED_PORT=8081 docker compose up --build --wait` and use port 8081 in URLs. With Python 3.11 or later, you can alternatively run `python3 -m headpond` from the checkout.

**Optional.** [Connect a real OpenAI-compatible endpoint](docs/environment-setup.md#connect-a-real-endpoint) or [try the OpenClaw skill](docs/openclaw.md). Keep this unauthenticated, single-machine preview on loopback.

## Let Headpond infer the workflow

Start the Docker quickstart above, select **Infer workflow locally**, enter “Triage this support ticket: checkout is down for all stores,” and select **Send request**. The built-in example classifier runs inside Headpond with no downloads or keys. For API clients, use `"model": "headpond.auto"` in the same chat request. Successful responses include `headpond_workflow`, the serving `model`, and a run ID. Existing explicit workflow requests retain their routing behavior.

The classifier may suggest only a workflow named in the operator’s intake policy. Automatic execution uses private deployments approved for that workflow, including any validation escalation. A long general summary may therefore take a different route when its workflow was inferred. A model cannot grant hosted access by calling an input “general.” An ambiguous request can abstain and ask for an explicit workflow. Operators must verify the network behind every private deployment.

Under **Compare routing**, select a labeled benchmark request and choose **Run both routes**. Headpond sends the same configured text through the existing explicit route and the local intake route. Compare the workflow match, serving deployments, response, validation, dispatch time, tokens, classifier overhead, and total inference cost. Each arm has its own run ID and business outcome. For the built-in long memo, the baseline can use hosted standard and automatic intake uses private economy. The synthetic invoice shows how both routes can cost the same with the embedded classifier. A real local LLM can add time and tokens even when the final deployment is identical.

[Configure a local LLM, tune the examples, and interpret comparisons](docs/local-routing.md)

## What happens to a request

The inbound API accepts buffered text at `POST /v1/chat/completions`. Put the workflow ID in the request’s `model` field. The gateway loads the deployment catalog and checks workflow boundaries at startup. The standard-library Python runtime implements routing directly and writes to a local SQLite database. It has no LiteLLM dependency.

| Demo workflow | First routing decision | What qualifies as a valid reply |
| --- | --- | --- |
| `summarize` | Below 180 characters of combined message content, start on private economy. At 180 or more, go directly to hosted standard. | A completed, nonempty text reply. Human review can assess usefulness and factual accuracy. |
| `ticket.triage` | Start on private economy. A failed output check can escalate once to private standard. | JSON with an allowed category and priority. The local fixture returns a high-priority incident. |
| `invoice.extract` | Start on private economy. Both eligible deployments are private. | A nonempty invoice ID, numeric subtotal, tax and total, and amounts that reconcile. A separate acceptance decision captures business use. |

Once Headpond starts a run, it records the policy revision and gives the run an ID. Each dispatch records a reason such as `workflow_default`, `input_threshold`, or `validation_escalation`. A threshold can select the second deployment immediately. An upstream timeout or HTTP failure ends the run with a provider error, since the first call may already have incurred cost. A successful response includes the serving model and an `X-Headpond-Run-Id` header. Its usage describes the final attempt. Open the run in the dashboard for the complete accounting. [Demo policy](config/demo.json) · [Routing implementation](headpond/router.py)

## What the dashboard tells you

| Question | Where to look |
| --- | --- |
| Which models did this workflow actually use? | Filter by workflow and usage mode. **Attempts by deployment** includes additional calls made after a failed validation. |
| Why did this invoice take two calls? | Expand the run under **Recent requests**. Inspect the policy revision, deployment, boundary, selection reason, latency, validation status, tokens, and cost of each attempt. |
| How much inference did accepted work consume? | **Spend / accepted so far** divides the cost of every attempt in the filtered population by the number of runs explicitly accepted. Failed attempts, rejected work, and work awaiting review still contribute spend. |
| How complete is that number? | The dashboard reports metered and priced attempt counts. The unit-cost metric is unavailable if any attempt lacks pricing or no result has been accepted. Keep simulated and provider-reported usage in separate comparisons. |

For each metered attempt, estimated USD equals `(input tokens × input rate + output tokens × output rate) / 1,000,000`. Rates are configured per deployment in USD per million tokens. Cached input is a subset of input and currently uses the same input rate. The ledger stores routing and usage metadata, including the rates used, and omits message bodies and generated text. A configured upstream still receives the messages it processes.

In the recorded invoice example, two attempts use **104 simulated tokens** and **$0.0005566** of estimated inference. Accepting the invoice gives that same dollar amount per accepted result when the view is filtered to this single invoice run. It describes this fixture and its configured rates. A vendor bill, reviewer time, and the cost of operating the gateway require separate measurements.

## How to test whether routing saves money

Pick a repeatable workflow and agree on an acceptance rule before changing the route. For invoice extraction, a reviewer might compare the extracted amounts with the source invoice and confirm that the result can be posted. The built-in arithmetic check alone cannot establish that the source was read correctly.

1. Run the incumbent route and candidate workflow on the same approved, representative inputs. Use the same evaluation window, acceptance rule, and review coverage.
2. Record submissions, accepted results, all attempts, estimated inference spend, and time spent correcting outputs. Compare acceptance rates and latency alongside cost. Investigate unknown usage before reporting savings.
3. For each route, divide total cost by accepted results. Include platform expense and reviewer rework if reporting all-in savings. Compute the percentage reduction as `100 × (baseline unit cost − candidate unit cost) / baseline unit cost` when the baseline is positive and both routes have accepted results.
4. Use the smaller model for that workflow only if it meets the agreed quality, privacy, and latency requirements. A cheaper first call can still produce a more expensive accepted invoice.

The offline scorecard works through an illustrative 1,000-request comparison. Two routes each produce 970 accepted results. With inference, platform, and rework combined, the incumbent costs $340 and the workflow route costs $265, about 22% less per accepted result in that example. The dashboard itself reports inference estimates. [Run the scorecard and inspect its assumptions](docs/environment-setup.md#1-run-the-offline-scorecard)

## How this compares with existing routers

| Project | Documented capabilities |
| --- | --- |
| **LiteLLM** | Unified proxy, configurable rule- and classifier-based routing, shadow and live comparisons, and cost and quality measurement through Auto Router and Lens. [Auto Routing](https://docs.litellm.ai/docs/proxy/auto_routing) · [Model optimizations](https://docs.litellm.ai/docs/proxy/lens/model-optimizations) |
| **vLLM Semantic Router** | Policy recipes, local decision models, private and cloud routes, spend budgets, route records, shadow dispatch, and evaluation tools. [Project](https://github.com/vllm-project/semantic-router) · [v0.5 release](https://vllm-project.github.io/2026/12/02/v0.5-vllm-sr-ariadne-release.html) |
| **Portkey** | Conditional routing on request metadata and configuration, with configurable retries and fallbacks. [Conditional routing](https://portkey.ai/docs/product/ai-gateway/conditional-routing) · [Fallbacks](https://portkey.ai/docs/product/ai-gateway/fallbacks) |


### Where Headpond fits

Use Headpond when an application already knows the job and a workflow owner can define a meaningful output check. The application sends a stable business ID, the team controls the eligible deployments, and an operator can inspect one record connecting every attempt to an explicit outcome. The practical comparison is what it takes to answer “How much did we spend to produce an invoice that someone could use?” on your own traffic. Other gateways can support customer-built workflows and outcome instrumentation as well.

A platform team that primarily needs broad provider support, streaming, tenant authentication, quotas, or fleet-wide reliability should evaluate those requirements directly. Headpond’s working preview is a single-machine, unauthenticated, buffered-text gateway. Its configurable upstream adapter supports compatible chat-completion endpoints. The operator is responsible for verifying that a deployment labeled private actually stays within the approved network. Keep the preview bound to loopback.

**Future design work** includes tenant-specific authorization and budgets, calibrated confidence for local LLM decisions, and automated promotion of policy revisions. The preview supports explicit workflow IDs, optional local classification, and operator-triggered paired benchmarks.

## Bring your own workflow

1. Start with a copy of the example policy. Give the workflow a stable ID and a revision that identifies the change.
2. Define one or two deployments, their actual model IDs, verified boundaries, and input and output prices. Choose a supported validator and an output-token ceiling. A character threshold is optional for a two-route workflow.
3. Mount the policy, supply any required upstream credential through its configured environment variable, and restart the preview with a separate ledger. Send an approved sample and inspect its run before sending additional traffic. The environment guide includes the Docker command, endpoint format, and platform-specific networking details. [Connect a real endpoint](docs/environment-setup.md#connect-a-real-endpoint)
4. Use the dashboard to record the outcome or have the reviewing application call `PUT /api/runs/<run-id>/outcome` with `{"status":"accepted"}` or `{"status":"rejected"}`. Keep review and routing responsibilities distinct when integrating an agent.

## Start with one workflow

1. [Run the offline scorecard](docs/environment-setup.md#1-run-the-offline-scorecard). It uses Python 3 and synthetic data with no provider credentials.
2. [Set up a sandbox pilot on your current gateway](docs/environment-setup.md#2-set-up-a-pilot-environment). Configure two approved routes, write the workflow contract, and run the comparison.
3. [Use the standalone implementation checklist](docs/environment-setup.md#7-build-and-deploy-the-standalone-runtime). It describes the service boundaries and exit criteria for moving from a sandbox to staging and production.

Open an issue to propose a workflow, conformance fixture, or provider integration. Use synthetic or public data in examples.

## License

Headpond is licensed under the [Apache License, Version 2.0](LICENSE).
