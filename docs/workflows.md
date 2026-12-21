# Configure a business workflow and send the first request

For a business application, keep the workflow ID stable while you change its model rules. To see an opt-in rule change based on cost and human review, use the [separate adaptive routing simulator](adaptive-routing.md). It cannot change the policies you build here.

**Prefer a visual setup?** [Create, preview and publish in the dashboard](designer.md) without editing a file. Start there for a new business workflow. The instructions below are the alternative for operators who manage a base policy in source control.

**File-based setup.** The default is [config/demo.json](../config/demo.json). This guide creates `config/team.local.json` and selects it with `HEADPOND_CONFIG`. The dashboard lets you test the loaded policy and review results. The application or OpenClaw supplies the task and text.

![A caller names a workflow or asks for local matching. A match goes through policy and validation. An uncertain match returns 422. Each attempted call contributes to workflow spend.](media/routing.png)

[Download the interactive workflow](diagrams/README.md) · [Follow the OpenClaw sequence](openclaw.md#follow-one-request-from-chat)

### Choose how requests enter Headpond

| Where the request starts | What to send | What Headpond does |
| --- | --- | --- |
| A button, scheduled job or form already identifies the task | A stable ID such as `project.brief` | Skip classification and apply that workflow's policy. |
| One text box accepts several tasks | `headpond.auto` plus the user's instructions and text | Match against the configured choices locally. Use only eligible private deployments, including on retry. |
| An existing OpenClaw chat | Ask the skill to list workflows, then specify an ID or request automatic intake | The helper submits only the approved text to the local gateway. Other chat turns stay with your usual agent. |

**Handle an unclear match.** On HTTP 422, show the choices from `GET /v1/models` and ask the user to select a concrete workflow. Submit a new request with that ID after confirmation. A classifier can incur cost even when no execution model runs.

### Map a business decision to a policy

| Decision | Where it lives | Example |
| --- | --- | --- |
| What work does the business need? | A key under `workflows` | `project.brief` |
| What should the model do with this input? | The caller's `messages`, including task instructions and source text | “Write a project brief. Testing is complete…” |
| Which models can do it? | The workflow's ordered `routes` reference entries in `deployments` | `fast` → `demo-economy`, `standard` → `demo-standard` |
| Who selects the workflow? | The request's `model` field | Use `project.brief` for a known action or `headpond.auto` for free text |
| How does automatic intake recognize a task? | `intake.examples`, optionally `intake.classifier_deployment` | Associate “Write a project brief” with `project.brief` |
| Who decides the work was useful? | A reviewer in the dashboard or an application using the outcome API | Record acceptance after checking the result |

## 1. Load a working policy

From the root of a [Headpond checkout](https://github.com/brianmcguire/headpond), copy the [complete example](../config/workflows.example.json) once. This gives you two workflows with simulated models and prices. No provider key is needed. Use a trusted local environment with synthetic text.

```sh
cp -n config/workflows.example.json config/team.local.json
```

Choose **one** startup method. Use a free port on the machine where your application backend or OpenClaw helper executes. If the standard Compose demo occupies 8080, stop it with `docker compose down` or use another host port such as 18476. Keep the service running while you test from a second terminal.

**Python 3.11 or newer** runs the gateway with the standard library.

```sh
HEADPOND_CONFIG=config/team.local.json HEADPOND_DB=data/team.sqlite3 python3 -m headpond
```

To use 18476, add `HEADPOND_PORT=18476` before `python3` on the same line. If you use uv, you can replace `python3 -m headpond` with `uv run --python 3.13 python -m headpond`.

**Docker** mounts the edited file read-only and keeps a separate ledger. For another host port, change the first 8080 in the port mapping, e.g. `127.0.0.1:18476:8080`.

```sh
docker build -t headpond:local .
docker run --rm --name headpond-team -p 127.0.0.1:8080:8080 \
  -e HEADPOND_CONFIG=/app/config/team.json \
  --mount "type=bind,source=$(pwd)/config/team.local.json,target=/app/config/team.json,readonly" \
  -v headpond-team-data:/data headpond:local
```

Use your chosen port throughout. The following commands assume 8080.

```sh
curl -fsS http://127.0.0.1:8080/api/workflows
curl -fsS http://127.0.0.1:8080/v1/models
```

Look for revision `team-v1` and the IDs `project.brief`, `release.notes`, and `headpond.auto`. If you see `demo-intake-v2`, you reached the default demo. The standard Compose quickstart uses its bundled file. Run the command above with your own policy.

## 2. See how a rule selects the model

Open [the dashboard](http://127.0.0.1:8080/). Under **Try a workflow**, choose **Project brief**. Send the prefilled request. Expand the run under **Recent requests**. The gateway selected `fast` because the combined message text was shorter than 120 characters.

Here is the relevant entry inside `workflows` in your file.

```json
{
  "project.brief": {
    "label": "Project brief",
    "data_class": "restricted",
    "allowed_boundaries": ["private"],
    "routes": ["fast", "standard"],
    "complexity_characters": 120,
    "max_output_tokens": 256,
    "validator": "nonempty",
    "sample": "Write a project brief. Testing is complete and the launch is Friday."
  }
}
```

Try the following inputs with **Send request**.

| Workflow selection | Request text | Expected result |
| --- | --- | --- |
| Project brief | Write a project brief. Testing is complete and the launch is Friday. | `demo-economy` |
| Project brief | Prepare a project brief for leadership. The pilot passed its final checks. Two teams will join next week and training begins on Monday. | `demo-standard` via `input_threshold` |
| Infer workflow locally | Draft release notes. We added CSV export and fixed sorting. | `release.notes` → `demo-standard` |
| Infer workflow locally | Translate hello into French. | HTTP 422. Ask the user to choose a workflow before trying again. |

**See your change take effect.** In `config/team.local.json`, change `complexity_characters` from 120 to 50 and `revision` from `team-v1` to `team-v2`. Stop the process with Ctrl+C and rerun the same Python or Docker start command. Reload the dashboard. The first request now goes directly to `demo-standard`. The client still sends `project.brief`. Restore 120 and bump the revision again if you want the original behavior.

The first sample contains 68 characters. Here are the results for that exact text at the example rates.

| Threshold | Selected route | Input + output tokens | Estimated inference cost |
| --- | --- | ---: | ---: |
| 120 characters | `fast` → `demo-economy` | 20 + 8 | $0.0000352 |
| 50 characters | `standard` → `demo-standard` | 20 + 8 | $0.0001560 |

Token use stayed flat. The model rates changed. If a reviewer accepts both runs, their combined spend of $0.0001912 divided by two accepted results gives $0.0000956 per accepted result. If only one is accepted, that figure becomes $0.0001912. Filter to these two runs using a fresh ledger and the project brief workflow to reproduce the calculation. These are simulated costs.

## 3. Connect an application

For a button such as **Create project brief**, map the action to a fixed workflow ID in your backend. For an open text box, send `headpond.auto` and include what the user wants done. A document alone may give the classifier too little context. Extract plain text from files in the caller before sending it.

The request goes to `POST /v1/chat/completions`. A client that appends `/chat/completions` takes the base URL `http://127.0.0.1:8080/v1`. Use buffered text, up to 32 messages and 32,000 combined characters. Omit tools, streaming and sampling controls. The preview accepts local callers and has no tenant authentication. Keep workflow authorization and trusted action mapping in your application.

```sh
curl -i http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  --data '{"model":"project.brief","messages":[{"role":"user","content":"Write a project brief. Testing is complete and the launch is Friday."}]}'
```

This Python example shows the same integration with free-text intake. Pass a fixed ID as the second argument when your app already knows the job.

```python
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

def ask_headpond(text, workflow="headpond.auto"):
    payload = {"model": workflow, "messages": [{"role": "user", "content": text}]}
    request = Request("http://127.0.0.1:8080/v1/chat/completions",
                      data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=75) as response:
            result = json.load(response)
            return {
                "workflow": result.get("headpond_workflow", workflow),
                "model": result["model"],
                "answer": result["choices"][0]["message"]["content"],
                "run_id": response.headers["X-Headpond-Run-Id"],
            }
    except HTTPError as error:
        if error.code == 422:
            return {"needs_workflow": True, "run_id": error.headers["X-Headpond-Run-Id"]}
        raise

print(ask_headpond("Draft release notes. We added CSV export and fixed sorting."))
```

The request's `model` names the job. The response's `model` names the serving LLM. Save the run ID with the application record. If you get 422, let the user pick an approved ID from the catalog. An unknown workflow ID returns 404. A failed provider call or exhausted validation returns 502. Check the run before resubmitting.

**Using OpenClaw?** Follow the [current-session instructions](openclaw.md#use-the-skill-in-chat) to list the same IDs, send the same text, and get a run ID from chat.

## 4. Add your own business use case

Start with a decision the business owner can describe. These are examples of policies you could configure. Only the two IDs in the team file are loaded by that example.

| Business need | Example ID | Routing decision | Acceptance check |
| --- | --- | --- | --- |
| Internal communications | `comms.draft` | Start with a lower-cost deployment | Editor confirms dates and instructions |
| Executive reporting | `project.brief` | Use the second model for longer inputs | Sponsor confirms risks and next steps |
| Confidential review | `legal.review` | Restrict every route to verified private endpoints | Reviewer checks assertions against the source |
| Software development | `release.notes` | Send approved change descriptions to a designated model | Maintainer confirms each change shipped |
| Research | `research.digest` | Route long source text to a suitable approved model | Analyst checks claims and citations |

For a new action, add an entry to the existing `workflows` object, keeping the other entries. This example reuses the two private deployments from the team policy.

```json
{
  "operations.handover": {
    "label": "Shift handover",
    "data_class": "restricted",
    "allowed_boundaries": ["private"],
    "routes": ["fast", "standard"],
    "max_output_tokens": 300,
    "validator": "nonempty",
    "sample": "Prepare a shift handover. Stock count is done. The next shift must verify deliveries."
  }
}
```

With this entry, the application can send `operations.handover` directly. For free text, add the same key to the existing `intake.examples` object as described in step 6. The classifier selects a job. The job's policy selects a deployment.

1. Identify a recurring action and its acceptance rule. For example, the owner of a project brief may require a correct launch date, named risks and an owner for each next step. Put the task instructions in your application prompt. The policy's `sample` only supplies example input for the dashboard.
2. Duplicate a workflow entry under a unique key such as `operations.handover`. Change its label and sample. Keep `headpond.auto` reserved. Use letters, digits, underscores, periods or hyphens, starting with a letter or digit, up to 80 characters.
3. Set `data_class` to `restricted` with only `["private"]`, or `general` with approved `private` and/or `hosted` boundaries. Headpond trusts the deployment labels you configure. Verify the actual network path. The classifier infers intent and does not detect sensitive data.
4. List one or two distinct deployment keys in `routes`. The first is the default. With two eligible routes, text length at or above the optional threshold selects the second directly. Below the threshold, or without one, a completed reply that fails validation can trigger one retry on the second. A timeout or provider error ends the run. Prices inform reporting. Route order and rules determine the selection.
5. Set `max_output_tokens` from 1 to 4096. Choose `nonempty` for completed, nonblank text. The other built-in checks cover [ticket and invoice JSON](environment-setup.md#connect-a-real-endpoint). A new business workflow ID is configurable. Custom checks such as factual accuracy belong in application review or require a new validator in code.
6. For automatic intake, add the same key to `intake.examples` with 1–64 example requests. For example, `"operations.handover": ["Prepare a shift handover", "List open tasks for the next shift"]`. Omit the key here to keep that workflow explicit-only. Automatic routing considers only listed jobs and their private routes, including retries. The default matcher compares words locally. To use a local LLM to choose the workflow, [configure a classifier](local-routing.md#connect-a-real-local-llm).
7. Optionally add one different example under `intake.comparison_cases` for **Run both routes**. Bump the top-level `revision`, restart with the same file, and check `/api/workflows` before sending traffic.

## 5. Connect actual models and review cost

[Use Models in the dashboard](models.md) for registration, credential changes and rates. The file-based option below keeps the deployment under host management.

The demo returns synthetic replies. To run real work, replace each simulated deployment **inside the same policy**, keeping the route keys. For example, replace the value of `deployments.fast` with the following object, using your server's actual URL and served model ID.

```json
{
  "adapter": "openai",
  "boundary": "private",
  "endpoint": "http://127.0.0.1:8000/v1/chat/completions",
  "model": "your-served-model-id",
  "input_usd_per_million": null,
  "output_usd_per_million": null
}
```

Configure `standard` too, or use a single route and remove its length threshold. Routes in one workflow and all workflows participating in automatic intake must share an execution adapter. The classifier can be configured independently. In Docker use a reachable server address such as `host.docker.internal` for a service on the host. See [credentials, endpoint requirements and pricing](environment-setup.md#connect-a-real-endpoint). Restart after editing. Provider calls may incur charges.

Use **Refresh** in the dashboard and expand **Recent requests**. Match the run ID and verify the policy revision, classifier, route reasons, tokens and costs. The chat response reports final-attempt usage. The dashboard accounts for all attempts. After reviewing a valid answer, select **Accept outcome** or record the decision from your app with `PUT /api/runs/<run-id>/outcome` and JSON `{"status":"accepted"}` or `{"status":"rejected"}`.

Filter by workflow and execution mode. Cost per accepted result divides estimated inference spend across attempts by accepted results. Missing rates leave costs unknown. Use a separate ledger for a clean comparison across policy revisions, since the dashboard aggregates runs across revisions.
