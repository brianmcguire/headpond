# Headpond

**Headpond is an open-source gateway for LLM tokenomics.** It routes each business request to an approved model and shows what it cost to get a result your team accepted. See the tokens spent on the first attempt, the retries and the work that never passed review.

## Watch the demo

| [▶ Dashboard tour on YouTube · 2:28](https://youtu.be/trWJYw8RCO0) | [▶ Animated demo on YouTube · 1:52](https://youtu.be/WkuZgOTCbG0) |
| :---: | :---: |
| [![Watch automatic adaptive routing and LLM tokenomics in the Headpond dashboard](docs/media/automatic-routing-thumbnail.png)](https://youtu.be/trWJYw8RCO0) | [![Watch Pip use Headpond to route three OpenClaw requests under different business rules](docs/media/pip-animated-demo-thumbnail.jpg)](https://youtu.be/WkuZgOTCbG0) |
| [Set up adaptive routing](docs/live-routing.md) and see when a workflow can move more requests to a local model. | Pip handles three launch-day requests. How did a 2¢ draft become an 8¢ customer update? [Trace the retry](docs/agent-costs.md#try-it-without-credentials). |

Both videos use sample data and prices. [Download the videos and English captions](https://github.com/brianmcguire/headpond/releases/tag/v1.3.0).

**New in [v1.3.0](https://github.com/brianmcguire/headpond/releases/tag/v1.3.0)** · [Enable adaptive routing on your workflows](docs/live-routing.md) · [Set up OpenClaw](docs/openclaw.md) · [Upgrade](docs/agent-costs.md#upgrade-an-existing-installation) · [Try the simulator](#try-automatic-adaptive-routing)

A cheaper model can cost more if it needs several attempts. **Can more work stay local without lowering quality?** Run your own examples through two approved models and review both answers. When the private model meets your acceptance and savings targets, Headpond can change that workflow’s routing rule automatically. The next request uses the new policy. A failure or rejection on the expanded route restores the previous cutoff.

## Start the Headpond gateway first

The gateway serves the dashboard and runs workflows. **Installing the OpenClaw skill does not install or start the gateway.** Keep the gateway running while you use Headpond.

For your own business workflows, use the standard gateway on port 8080. To reproduce the [automatic routing walkthrough](#try-automatic-adaptive-routing), use the isolated simulator on port 8097. They can run side by side.

1. **Start the gateway.** [Try the Docker demo](#docker-quickstart) with simulated models or [start with operator access](docs/models.md#1-enable-operator-access) to connect your own models. For OpenClaw, start Headpond on the [machine that runs the skill](docs/openclaw.md#start-on-the-execution-host).
2. **Check that it’s ready.** On that machine, open [the health check](http://127.0.0.1:8080/healthz). Look for `{"status": "ok"}`. If it won’t connect, check that the gateway is running and that you’re using its configured port (default `8080`).
3. **Open the [dashboard](http://127.0.0.1:8080) in your browser.** It won’t open automatically. Choose **Models** to connect a provider or **Workflow designer** to define routing rules.

## What Headpond does

An application or OpenClaw can name the workflow or ask Headpond to infer it locally. Your policy controls which models may see the data, when to use a second model, how much output to allow and which checks a reply must pass. You can change models while your application keeps using the same workflow ID.

The dashboard connects each run to its model calls, token use, estimated cost and review decision. **Cost per accepted result** includes spend on classification, retries and unsuccessful work. A reviewer or your application decides which results count as accepted.

[Try the Docker demo](#docker-quickstart) · [Register a model](docs/models.md) · [Design a workflow](docs/designer.md) · [Connect an application](docs/workflows.md#3-connect-an-application) · [Use OpenClaw](docs/openclaw.md)

## Enable automatic routing on a business workflow

Use the [standard gateway with operator access](docs/models.md#1-enable-operator-access). Keep your existing application, workflow ID and OpenClaw skill.

1. In **Models**, register two real OpenAI-compatible deployments and verify both their input and output rates. Use a private model first. The second can be hosted for approved general data. Restricted workflows require two private models.
2. In **Workflow designer**, set the data boundary, model order, input length threshold, output cap and validation check. Publish the workflow.
3. In [**Adaptive routing**](http://127.0.0.1:8080/routing), select that workflow and authorize one higher cutoff. Set the number of examples, minimum local acceptance, required cost reduction and estimate limit per pair.
4. Preview each representative example, authorize both calls and review each output independently. The default gate needs ten distinct reviewed pairs, at least 90% local acceptance, acceptance at least as high as the baseline and at least 10% lower estimated cost per accepted result.
5. When those checks pass, the gateway publishes a new policy revision automatically. Check the next request’s route in **Preview route**. Use **Roll back** to restore the prior rule at any time.

[![Adaptive routing shows the active cutoff, two deployments, acceptance, comparative unit costs, and rollback. This example uses synthetic rates and reviews.](docs/media/live-routing.png)](docs/live-routing.md)

**Billing.** Enabling a pilot and previewing a pair make no model calls. Running a comparison sends one request to each model. Your provider bills the accounts configured on your gateway. Normal traffic can incur charges for inference and eligible retries. The limits check estimates and cannot guarantee a final bill. Trial spend appears separately from business results. The screenshot uses test rates and synthetic replies.

[Step-by-step setup, examples, rollback and troubleshooting](docs/live-routing.md) · [Configure prices and keys](docs/models.md) · [How to measure savings](#how-to-test-whether-routing-saves-money)

## Try automatic adaptive routing

With Git and Docker Compose installed, open a terminal. If you already have an updated checkout, run only the last command from its root.

```sh
git clone https://github.com/brianmcguire/headpond.git
cd headpond
docker compose -f compose.adaptive.yaml up --build --wait
```

1. Open [Adaptive routing](http://127.0.0.1:8097/adaptive). Start with **Example history**. It compares the cost of accepted work across two routes without adding fictional reviews to your ledger.
2. Choose **Enable auto once** and **Run paired check**. Both models must recognize the same evidence and notice when a required signoff is missing. If the quality and cost checks pass, the public cutoff rises from 400 to 1,200 characters.
3. Choose **Run public packet**. The same 956-character example now stays local. Review the source, then reject the result to see the 400-character rule return. Restricted requests stay private throughout.
4. In [Spending approvals](http://127.0.0.1:8097/spend), choose **Try a public packet**. The estimated hosted attempt exceeds the example threshold. Approve one attempt or decline it. Approving spend never accepts an answer or overrides a hard limit.
5. Compare the signed and unsigned examples in [Vendor intake](http://127.0.0.1:8097/private-intake). An answer can pass validation by correctly identifying missing evidence. It still needs that evidence before a person can accept it.

[![The simulator compares cost per accepted result, checks signed and unsigned inputs, then records a reversible routing decision. Figures are synthetic.](docs/media/adaptive-routing.png)](docs/adaptive-routing.md)

**Scope.** Automatic intake (`headpond.auto`) chooses a workflow locally under an existing policy. Adaptive routing changes one threshold in an eligible workflow. This separate simulator uses fictional data and rates. [Live routing](docs/live-routing.md) uses your configured models on the standard gateway. The figures above illustrate how to evaluate a route. Measure customer savings separately with matched requests, verified rates and actual acceptance decisions.

[Full guide, Python setup and rollback](docs/adaptive-routing.md) · [Use it from OpenClaw](docs/openclaw.md#try-automatic-adaptive-routing) · [What moved into core](docs/routing-evidence.md)

## Check costs before and after an agent runs

Choose a workflow, enter the request and click **Preview route** to see eligible models, data boundaries and the estimated cost including a possible retry. Headpond calls no model during preview. Use **Plan a budget for retries** to calculate a per-request amount or enter one directly under **Limit (USD)**.

The gateway checks the stricter of the request limit and the [operator limit](docs/agent-costs.md#set-an-operator-limit). If a limit applies, an unknown or excessive estimate stops the request before dispatch. This check applies to one request at a time. Actual charges can differ, and the gateway does not reserve a shared budget.

After execution, **Run receipt** shows every attempt and its cost. Recording the business outcome is a separate step. [Try the local walkthrough, OpenClaw commands and API](docs/agent-costs.md).

## How routing works

[![An application or OpenClaw supplies a workflow ID or requests local classification. An uncertain match stops for clarification. Headpond applies policy, validates the model reply and tracks spend across attempts.](docs/media/routing.png)](docs/workflows.md)

**If your application knows the task**, send its workflow ID in `model`. **For free text**, use `headpond.auto`. Headpond matches the text locally and limits automatic execution to approved private deployments. If it cannot identify the workflow, it returns HTTP 422 so the caller can ask for a choice.

A completed reply that fails its check can go to one unused, approved second deployment. Passing validation makes the answer available for review. Only a recorded acceptance counts toward the number of accepted results.

[Explore both Archify diagrams offline](docs/diagrams/README.md) · [Trace a request from OpenClaw](docs/openclaw.md#follow-one-request-from-chat)

## Connect your own models

Open **Models**, choose a local or hosted provider, enter any required key and select **Connect & discover**. Pick a chat model from the list. Headpond suggests a deployment ID and fills in available input and output prices. Review the source, lookup time and sample cost, then select **Register model** to use it in the workflow designer.

Start with Ollama, LM Studio, OpenAI, OpenRouter or a custom OpenAI-compatible endpoint. You can enter contract rates, leave missing prices unknown or configure a model manually. Discovery sends no prompt. The optional **Test connection** can incur charges.

[Set up operator access and register a model](docs/models.md) · [Open the local model catalog](http://127.0.0.1:8080/models)

## Where do I configure routing?

Open **Workflow designer → New workflow** in the [local dashboard](http://127.0.0.1:8080/designer). Name the task, add example requests, select approved models and review a sample route. Publish to make the ID available immediately in applications and OpenClaw. No JSON editing or restart is needed for workflow changes.

[Create your first workflow in five steps](docs/designer.md) · [Configure real providers](docs/designer.md#operator-setup-for-real-models) · [Restore a revision](docs/designer.md#edit-and-recover)

| To do this | Start here |
| --- | --- |
| Define a workflow and choose its models | [Use the visual designer](docs/designer.md#build-a-project-brief) or [start from a host policy file](docs/workflows.md). |
| Connect an application | [Send a request from your backend](docs/workflows.md#3-connect-an-application). Pass the workflow ID in `model` and task instructions plus source text in `messages`. |
| Route free text | Send `headpond.auto`. [Configure which workflows intake may choose](docs/local-routing.md) with `intake.examples` and optionally a local LLM. |
| Use an existing OpenClaw chat | [Install the skill on the execution host](docs/openclaw.md) and ask it to list available workflows. Only requests you direct to Headpond use the gateway. |

### Try the same workflow from an app or chat

For this example use the [team policy](config/workflows.example.json). It includes `project.brief` and `release.notes`. Run these commands from a checkout with Python 3.11+ and a free port 8080. The [Docker instructions](docs/workflows.md#1-load-a-working-policy) load the same file.

```sh
cp -n config/workflows.example.json config/team.local.json
HEADPOND_CONFIG=config/team.local.json HEADPOND_DB=data/team.sqlite3 python3 -m headpond
```

**Application.** In a second terminal, check the active policy and submit the text. Use `"model":"release.notes"` when the app knows the job, or use automatic intake as shown.

```sh
curl -fsS http://127.0.0.1:8080/api/workflows
curl -i http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  --data '{"model":"headpond.auto","messages":[{"role":"user","content":"Draft release notes. We added CSV export and fixed sorting."}]}'
```

**OpenClaw.** On the machine that runs the helper, install the skill with `openclaw skills install @brianmcguire/headpond --version 1.3.5`. For older installations, [upgrade the gateway and skill](docs/agent-costs.md#upgrade-an-existing-installation). In your current chat, ask the agent to run the skill's Python helper with `--list-workflows`. Confirm the IDs above, then send this request.

> Use Headpond with headpond.auto. Send “Draft release notes. We added CSV export and fixed sorting.” once. Return the resolved workflow, model and run ID.

**Check the result.** Both paths should resolve to `release.notes` on `demo-standard`. The API reports `headpond_workflow` and the `X-Headpond-Run-Id` header. The skill reports `resolved_workflow` and `run_id`. Refresh the [dashboard](http://127.0.0.1:8080) and match each ID under **Recent requests**. The team policy simulates model responses and pricing. [Connect real models](docs/workflows.md#5-connect-actual-models-and-review-cost) · [Remote agents and alternate ports](docs/openclaw.md#use-another-local-port)

### Separate simulator walkthrough

- [Headpond for OpenClaw · Automatic adaptive routing (1:49)](https://youtu.be/u2SMFIHZnME). Jump to [a spending exception](https://youtu.be/u2SMFIHZnME?t=19), [missing evidence](https://youtu.be/u2SMFIHZnME?t=46) or [the separate real-model trial](https://youtu.be/u2SMFIHZnME?t=83). The OpenShell isolation tests and real hardware shown in the video are [documented separately](docs/routing-evidence.md).

## Docker quickstart

This independent demo uses [config/demo.json](config/demo.json) with three built-in workflows. If the team example is running on 8080, stop it with Ctrl+C or choose another port below.

1. Install Docker with Compose v2, start Docker, and run:

   ```bash
   git clone https://github.com/brianmcguire/headpond.git
   cd headpond
   docker compose up --build --wait
   ```

2. Check [gateway health](http://127.0.0.1:8080/healthz) for `{"status": "ok"}`. Open [the local dashboard](http://127.0.0.1:8080) and select **Run demo requests**. The short summary uses the economy deployment. The longer summary crosses the input threshold and uses the simulated hosted route. The invoice stays on private routes and records two attempts because its first reply fails validation. No provider accounts or API keys are needed for this demo.
3. Expand an invoice run in **Recent requests** to see both attempts, route reasons, tokens, and costs. Select **Accept outcome** to update spend per accepted result. Filter by **Workflow** to isolate its totals.
4. Try a request from your terminal. The `model` field is the workflow ID. The response `model` identifies the selected upstream model, and `X-Headpond-Run-Id` identifies the recorded run.

   ```bash
   curl -fsS -i http://127.0.0.1:8080/v1/chat/completions \
     -H 'Content-Type: application/json' \
     --data '{"model":"ticket.triage","messages":[{"role":"user","content":"The login page is down after maintenance."}]}'
   ```

Run `docker compose down` when finished. The named volume retains activity and published workflows. If port 8080 is busy, run `HEADPOND_PUBLISHED_PORT=8081 docker compose up --build --wait` and use port 8081 in URLs. With Python 3.11 or later, you can alternatively run `python3 -m headpond` from the checkout.

**Optional.** [Connect a real OpenAI-compatible endpoint](docs/models.md) or [try the OpenClaw skill](docs/openclaw.md). Keep this unauthenticated, single-machine gateway on loopback.

## Let Headpond infer the workflow

Start the Docker quickstart above, select **Infer workflow locally**, enter “Triage this support ticket: checkout is down for all stores,” and select **Send request**. The built-in example classifier runs inside Headpond with no downloads or keys. For API clients, use `"model": "headpond.auto"` in the same chat request. Successful responses include `headpond_workflow`, the serving `model`, and a run ID. Existing explicit workflow requests retain their routing behavior.

The classifier may suggest only a workflow named in the operator’s intake policy. Automatic execution uses private deployments approved for that workflow, including any validation escalation. A long general summary may therefore take a different route when its workflow was inferred. A model cannot grant hosted access by calling an input “general.” An ambiguous request can abstain and ask for an explicit workflow. Operators must verify the network behind every private deployment.

Under **Compare routing**, select a labeled benchmark request and choose **Run both routes**. Headpond sends the same configured text through the existing explicit route and the local intake route. Compare the workflow match, serving deployments, response, validation, dispatch time, tokens, classifier overhead, and total inference cost. Each arm has its own run ID and business outcome. For the built-in long memo, the baseline can use hosted standard and automatic intake uses private economy. The synthetic invoice shows how both routes can cost the same with the embedded classifier. A real local LLM can add time and tokens even when the final deployment is identical.

[Configure a local LLM, tune the examples, and interpret comparisons](docs/local-routing.md)

## What happens to a request

The inbound API accepts buffered text at `POST /v1/chat/completions`. Put the workflow ID in the request’s `model` field. The gateway loads the deployment catalog and checks workflow boundaries at startup. The Python runtime implements routing directly and writes to a local SQLite database. The Docker image includes the cryptography package for saved provider keys. It has no LiteLLM dependency.

| Demo workflow | First routing decision | What qualifies as a valid reply |
| --- | --- | --- |
| `summarize` | Below 180 characters of combined message content, start on private economy. At 180 or more, go directly to hosted standard. | A completed, nonempty text reply. Human review can assess usefulness and factual accuracy. |
| `ticket.triage` | Start on private economy. A failed output check can escalate once to private standard. | JSON with an allowed category and priority. The local fixture returns a high-priority incident. |
| `invoice.extract` | Start on private economy. Both eligible deployments are private. | A nonempty invoice ID, numeric subtotal, tax and total, and amounts that reconcile. A separate acceptance decision captures business use. |

Once Headpond starts a run, it records the policy revision and gives the run an ID. Each dispatch records a reason such as `workflow_default`, `input_threshold`, or `validation_escalation`. A threshold can select the second deployment immediately. An upstream timeout or HTTP failure ends the run with a provider error, since the first call may already have incurred cost. A successful response includes the serving model and an `X-Headpond-Run-Id` header. Its `usage` describes the final attempt. The `headpond_receipt` includes every attempt. [Demo policy](config/demo.json) · [Routing implementation](headpond/router.py)

## What the dashboard tells you

| Question | Where to look |
| --- | --- |
| Which models did this workflow actually use? | Filter by workflow and usage mode. **Attempts by deployment** includes additional calls made after a failed validation. |
| Why did a request take two calls? | Expand the run under **Recent requests**. Inspect the policy revision, deployment, boundary, selection reason, latency, validation status, tokens, and cost of each attempt. |
| How much inference did accepted work consume? | **Cost per accepted result** divides the cost of every attempt in the filtered population by the number of runs explicitly accepted. Failed attempts, rejected work, and work awaiting review still contribute spend. |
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

Use Headpond when a team can define a repeatable job and decide what a usable answer looks like. The application can supply the workflow ID or request local classification. Compare both routes on the same work, including the extra calls each route needs to reach an accepted answer.

The [adaptive routing dashboard](docs/live-routing.md) lets workflow owners act on that comparison. It counts unsuccessful attempts, checks the local model against the hosted route on the same input and demonstrates automatic reversal when quality slips. A reviewer can trace the rule change separately from permission to spend and the decision to accept an answer.

A platform team that primarily needs broad provider support, streaming, tenant authentication, quotas, or fleet-wide reliability should evaluate those requirements directly. Headpond is a single-machine, unauthenticated, buffered-text gateway. Its configurable upstream adapter supports compatible chat-completion endpoints. The operator is responsible for verifying that a deployment labeled private actually stays within the approved network. Keep the gateway bound to loopback.

### Visual workflow designer

[Preview a route and publish a versioned policy](docs/designer.md) using registered deployments. The designer shows how the sample reaches a model, when a second route is available and whether the local matcher recognizes the task. Previewing calls no providers. Run the workflow after publication to see measured usage and costs.

The gateway starts from `HEADPOND_CONFIG` (default [config/demo.json](config/demo.json)). The operator manages endpoints and prices. Provider catalogs require a [designer token](docs/designer.md#operator-setup-for-real-models) for edits. Shared budget reservations and tenant authorization remain future work.

## Bring your own workflow

[Follow the end-to-end workflow guide](docs/workflows.md) to load [config/workflows.example.json](config/workflows.example.json), change the routing threshold, send the same input again, and verify the model changed. The guide also covers real model endpoints, retries, and recording acceptance from your application.

## Start with one workflow

1. [Run the offline scorecard](docs/environment-setup.md#1-run-the-offline-scorecard). It uses Python 3 and synthetic data with no provider credentials.
2. [Set up a sandbox pilot on your current gateway](docs/environment-setup.md#2-set-up-a-pilot-environment). Configure two approved routes, write the workflow contract, and run the comparison.
3. [Use the standalone implementation checklist](docs/environment-setup.md#7-build-and-deploy-the-standalone-runtime). It describes the service boundaries and exit criteria for moving from a sandbox to staging and production.

Open an issue to propose a workflow, conformance fixture, or provider integration. Use synthetic or public data in examples.

**Maintainers** can run `python3 tools/clawhub_release.py check` before submitting skill changes. Follow the [ClawHub release guide](docs/openclaw.md#publish-an-update-to-clawhub) to check the exact package, publish and verify the live audit.

## License

Headpond is licensed under the [Apache License, Version 2.0](LICENSE).
