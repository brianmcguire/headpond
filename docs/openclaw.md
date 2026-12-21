# Use Headpond from an OpenClaw session

**Start the Headpond gateway first.** Installing the ClawHub skill does not install or start Headpond. Both the dashboard and the skill need the gateway running. Already installed an older version? [Update the gateway and skill](agent-costs.md#upgrade-an-existing-installation) before using cost previews and receipts.

The skill sends a text request when you ask it to use Headpond. Your usual OpenClaw model still handles the conversation and can see what you type. Headpond accounts for calls through its own gateway. It does not capture the rest of the agent's token use.

The [team demo](#start-the-team-demo) shows how to configure a business workflow. The [adaptive simulator](#try-automatic-adaptive-routing) shows how to change a public routing rule using reviewed examples. Choose either to get started.

## Start the team demo

For a fresh demo, open a terminal on the machine where the OpenClaw helper runs. Use Git and Python 3.11 or newer. These commands start a separate gateway with simulated models and prices. The gateway keeps its own policy and database. The skill needs neither file.

```sh
git clone https://github.com/brianmcguire/headpond.git
cd headpond
cp -n config/workflows.example.json config/team.local.json
HEADPOND_CONFIG=config/team.local.json HEADPOND_DB=data/team.sqlite3 python3 -m headpond
```

Leave the gateway running. Open the [dashboard](http://127.0.0.1:8080) and continue at step 3 below in a second terminal. The [workflow catalog](http://127.0.0.1:8080/v1/models) should list `project.brief`, `release.notes` and `headpond.auto`. If you already have a running gateway, keep your policy and check its catalog instead.

## Start on the execution host

1. Identify where the agent runs its Python helper. That process must reach Headpond on its own `127.0.0.1`. If your chat connects to a remote OpenClaw gateway, run these commands on the helper host. A sandbox or separate container has its own loopback network.
2. Start the Headpond gateway using the [default Docker demo](../README.md#docker-quickstart) or [configure your own workflows](workflows.md#1-load-a-working-policy). The latter uses `config/team.local.json` and includes `project.brief` and `release.notes`. Both support `headpond.auto`. Keep the gateway running.
3. In a second terminal on the helper host, run `curl -fsS http://127.0.0.1:8080/healthz` and look for `{"status": "ok"}`. If it fails, check the gateway process and [port](#use-another-local-port). Open the [dashboard](http://127.0.0.1:8080) manually on that host. Run `curl -fsS http://127.0.0.1:8080/api/workflows` from the helper environment to confirm the revision and task IDs.
4. Install the [ClawHub skill](https://clawhub.ai/brianmcguire/skills/headpond) in the target agent's workspace. The helper requires Python 3 and permission to run locally. Add `--agent <agent-id>` to the commands when targeting a specific agent.

   ```sh
   openclaw skills install @brianmcguire/headpond --version 1.3.4
   openclaw skills info headpond
   ```

   For a previous ClawHub install, run `openclaw skills update @brianmcguire/headpond` instead of installing again. For a source checkout, install `openclaw skills install ./skills/headpond` from the repo root. Check that the intended skill is eligible for the agent and its execution policy permits the helper.

## Tool scope

Skill v1.3.4 bundles the Python helper, the skill instructions, the display settings and a self-contained SVG frog icon. The helper uses only the Python standard library. Use the [matching gateway](agent-costs.md#upgrade-an-existing-installation) for live adaptive routing or the optional simulator. Installing the skill alone leaves the gateway configuration, providers and history in place.

Allow the bundled Python helper under your existing execution policy. It reads the optional `HEADPOND_PORT` setting and connects only to the local gateway at `127.0.0.1`. The [skill manifest](../skills/headpond/SKILL.md) lists the seven method and path combinations for health, workflows, previews, execution, receipts, routing status and a simulated spending request. The declaration describes intended use. The host controls execution, and the gateway controls which providers can receive requests.

## Use live adaptive routing from OpenClaw

Use the [standard gateway with your own models](live-routing.md). An operator enables a pilot in the dashboard and reviews the results there. Keep operator and model credentials on the gateway. The skill needs only its usual loopback access.

1. Ask OpenClaw to list workflows and find the ID you published.
2. Ask “Use Headpond to preview my workflow for this input. Show the policy revision, model, data boundary, possible retry and estimated cost. Stop before execution.” Provide the exact ID and approved input.
3. After a routing change, preview again. A request in the expanded range now starts on the private deployment. Old revision pins fail safely. Use the same ID when you ask to run the workflow.
4. Check the receipt. Review actual business work under **Recent requests**. Rejection in the expanded range restores the old cutoff. Paired comparison examples require an operator in **Adaptive routing**.

Your gateway’s provider account pays for its model calls. Normal OpenClaw conversation costs are separate. The skill’s routing demo commands are specific to the simulator.

## Try automatic adaptive routing

1. Start the [isolated simulator](adaptive-routing.md) from your checkout with `docker compose -f compose.adaptive.yaml up --build --wait` or `python3 -m headpond --adaptive`. Open [the dashboard](http://127.0.0.1:8097/adaptive). Keep this process running.
2. Install or update the skill using step 4 above. Set **the helper’s** [local port](#use-another-local-port) to `8097` in the agent’s environment and reload its session. Alternatively, if 8080 is unused, start Compose with `HEADPOND_ADAPTIVE_PORT=8080 docker compose -f compose.adaptive.yaml up --build --wait` and leave the helper at its default. Use the same port in your browser.
3. Ask **“Use Headpond to check routing status. What is the current cutoff and where would the public sample go?”** On a fresh simulator the cutoff is 400 characters. Status is read-only.
4. Ask **“Run the Headpond public routing demo once. Show the spending decision and run ID.”** The fixed long packet pauses for permission. Open the returned review link in a browser on the same host. Approve once or decline. Never resubmit a held request to check its status. Ask for the receipt using the original run ID.
5. Ask **“Run the Headpond restricted routing demo once.”** Compare the model and receipt. Use the dashboard to check evidence and record an outcome. Only a person using the dashboard can make those decisions through this integration.
6. In **Adaptive routing**, choose **Example history**, **Enable auto once**, then **Run paired check**. Ask for status again. After a passing check, the 956-character public packet fits the 1,200-character local rule. Run the public example once more. Review the evidence and reject that local result to see the previous rule return.

To verify the same requests without an agent, run these from the checkout on the helper host. Each demo command submits one new fictional request.

```sh
export HEADPOND_PORT=8097
python3 skills/headpond/scripts/headpond_call.py --routing-status
python3 skills/headpond/scripts/headpond_call.py --routing-demo public
python3 skills/headpond/scripts/headpond_call.py --routing-demo restricted
unset HEADPOND_PORT
```

Switch the helper back to the standard port before using your own workflows. The skill cannot approve spending, change the cutoff, verify evidence or record acceptance. The OpenShell setup in the [walkthrough](https://youtu.be/u2SMFIHZnME) was an [independent sandbox test](routing-evidence.md). The skill itself provides no isolation from other tools on the host.

## Preview a request in chat

With the [team policy](workflows.md#1-load-a-working-policy), send these messages one at a time. For the default Docker demo, substitute `summarize` for `release.notes`.

**1. Check the price.** Headpond receives the supplied text, checks the policy and returns a plan without creating a run or calling a model.

> Preview the Headpond release.notes workflow for “Draft release notes. We added CSV export.” Use a $0.01 estimate limit. Show the models, data boundaries, possible retry, total estimate, policy revision and decision. Stop before execution.

**2. Review the plan.** Expect `within_limit` with the unchanged examples and no stricter operator limit. If a price is missing or the estimate exceeds the limit, stop and check with the operator. The [per-request limit](agent-costs.md#set-an-operator-limit) checks an estimate. Actual charges can differ. Send this only if the plan is acceptable.

> Run the exact Headpond request I just reviewed once. Keep the same revision and $0.01 estimate limit. Return the reply, model and run ID.

**3. Check the receipt.** Replace `RUN_ID` with the ID returned by the helper. This lookup reads recorded usage without repeating the request.

> Look up the Headpond receipt for RUN_ID. Show each attempt, total tokens, estimated cost and review status.

Use the [dashboard](http://127.0.0.1:8080) to accept or reject the result after reviewing it. If a command is unavailable, [test the helper directly](agent-costs.md#use-the-openclaw-helper) and confirm that both components were updated.

## Follow one request from chat

The diagram follows a successful `headpond.auto` request with the [team policy](../config/workflows.example.json). The two parts correspond to separate chat messages.

[![OpenClaw asks the local Python helper for workflow IDs. On a separate request the helper checks the catalog, submits approved text and returns the validated release notes, serving model and run ID.](media/openclaw.png)](diagrams/README.md)

1. **Discover workflows.** The helper checks `GET /healthz` and `GET /v1/models`. Listing the choices makes no inference call through Headpond.
2. **Run a task.** The helper checks the catalog again and sends one `POST /v1/chat/completions`. For the sample below, local matching selects `release.notes`. Its only route is `standard`, which serves `demo-standard`. Naming the task directly skips the matching step.
3. **Check the result.** Match `run_id` with **Recent requests**. The helper returns the final answer and usage when available. The dashboard shows the separate attempts. Record acceptance or rejection there after review.

If automatic intake returns HTTP 422, the helper asks for an explicit workflow. Wait for the user's choice before submitting again. The [routing map](../README.md#how-routing-works) shows when a failed check can trigger a second call inside the gateway.

[Download the interactive sequence](diagrams/README.md) · [Define a custom workflow](workflows.md#4-add-your-own-business-use-case)

## Use your own workflow

[Register a model in the dashboard](models.md) if you want to use your own endpoint. Enter credentials there and keep them out of OpenClaw messages. The agent requests a workflow ID and the gateway chooses the deployment.

[Create a workflow in the dashboard](designer.md) and select **Publish workflow**. Ask the helper to list workflows again, then use the new ID in your current chat. The helper reads the active catalog on every call. Updating the skill alone does not install or upgrade the local Headpond gateway.

## Use the skill in chat

In your current chat, send each prompt as a separate message. Ordinary workspace skill changes become available after discovery on the next agent turn. If your session uses a pinned skill library revision, refresh that selection or attach the skill to this session. If the skill is missing, check the agent, workspace and allowlist with `openclaw skills info headpond` before trying a fresh session. [OpenClaw session refresh](https://docs.openclaw.ai/tools/skills#snapshots-and-refresh) · [Managed library commands](https://docs.openclaw.ai/cli/skills)

**Check the live catalog first.**

> Read the Headpond skill instructions. Use exec to run its Python helper with --list-workflows. Return the exact JSON from the helper. If it fails, show the error. Do not guess from the examples.

This reads the local catalog without calling an execution model through Headpond. Compare the IDs with `curl -fsS http://127.0.0.1:8080/v1/models`. Use a workflow that is present.

If your model prints a command, invents IDs, or tries to run a `headpond` executable, give it the exact helper path. Use the folder containing the installed `SKILL.md` in place of `/path/to/headpond` below. If execution is denied, check the agent's permission to run this helper with the workspace administrator.

> Call the exec tool once. Run `python3 /path/to/headpond/scripts/headpond_call.py --list-workflows` and reply with the exact output.

**Choose an explicit workflow.** For the default demo, try the following.

> Use Headpond workflow summarize. Send only this text once and return the answer, model and run ID: Summarize the meeting notes. Launch is Friday.

For the custom policy, try this instead.

> Use Headpond workflow project.brief. Send only this text once and return the answer, model and run ID: Write a project brief. Testing is complete and the launch is Friday.

**Let Headpond infer the workflow.** With the custom policy, try the following.

> Use Headpond with headpond.auto. Send this text once and return the resolved workflow, model and run ID: Draft release notes. We added CSV export and fixed sorting.

Expect `release.notes` and `demo-standard`. If intake abstains, choose an explicit ID and confirm the request before retrying. Only the IDs under `intake.examples` participate in automatic intake. The gateway applies private routes for those requests.

| Check | Expected with the team policy |
| --- | --- |
| Catalog | `project.brief`, `release.notes`, `headpond.auto` |
| Helper output | `workflow` is `headpond.auto`, `resolved_workflow` is `release.notes` |
| Execution | `demo-standard` with 18 input and 7 output tokens for the exact release-notes text above |
| Dashboard | A local classification step and one simulated model attempt under the same run ID |

**Verify the run.** Open the Headpond dashboard, choose **Refresh**, expand **Recent requests**, and match the returned ID to the attempts. Use the dashboard to accept or reject the result. A chat reply without a matching run ID is insufficient evidence that Headpond handled the task.

## Use another local port

If port 8080 is taken, start the [custom policy](workflows.md#1-load-a-working-policy) on 18476. In Docker map `127.0.0.1:18476:8080`. For a native process set `HEADPOND_PORT=18476`. Set the **helper** port too. With skill 1.0.8 or later, merge this setting into the existing OpenClaw configuration on the execution host, preserving other entries.

```json
{
  "skills": {
    "entries": {
      "headpond": {
        "env": { "HEADPOND_PORT": "18476" }
      }
    }
  }
}
```

Check that the helper receives the value. Host environment injection does not configure a separate sandbox. If the execution environment filters these settings, supply the variable in that environment. [OpenClaw skill configuration](https://docs.openclaw.ai/tools/skills-config)

To separate connectivity from agent behavior, run this from a Headpond checkout on the helper host. Substitute the actual port. You can also use the installed helper path from `openclaw skills info headpond`.

```sh
curl -fsS http://127.0.0.1:18476/api/workflows
HEADPOND_PORT=18476 python3 skills/headpond/scripts/headpond_call.py --list-workflows
```

If listing works but sending text fails, test this fixed synthetic payload from the same directory with the custom policy loaded. It should return `"workflow": "headpond.auto"`, `"resolved_workflow": "release.notes"`, the selected model and a run ID.

```sh
printf '%s' '{"workflow":"headpond.auto","text":"Draft release notes. We added CSV export and fixed sorting."}' |
  HEADPOND_PORT=18476 python3 skills/headpond/scripts/headpond_call.py --stdin-json
```

If this works in the terminal but OpenClaw reports an allowlist miss, check the exact command the agent tried. An execution policy may allow the Python helper but block another command in a pipeline. For an agent that already receives the port setting, omit the inline variable and use the full installed script path. For dynamic input, serialize JSON and supply it on standard input. Keep user text out of shell commands.

For a remote host, view the dashboard through an SSH tunnel. For example, run `ssh -N -L 18477:127.0.0.1:18476 user@host` on your laptop with the actual login and hostname, then open `http://127.0.0.1:18477`.

## Publish an update to ClawHub

GitHub runs **skill-security** and **docker** on pushes and pull requests. Only the maintainer's explicit `publish` command uploads a release. Use the [release script](../tools/clawhub_release.py) from the repository root. A direct CLI or website upload bypasses these checks.

### Check a change locally

Install Python 3.11+ and [uv](https://docs.astral.sh/uv/getting-started/installation/) with `uvx`. No ClawHub account or model API key is needed. The first run downloads the isolated scanner and Python 3.12 if needed.

```sh
python3 tools/clawhub_release.py check
```

The check reads the working skill folder. It requires zero findings, a zero risk score, a SAFE recommendation and complete inspection of every file. A missing report, unresolved local reference, excluded asset, partial analysis or suppressed finding stops the check. Keep gateway-only paths in this guide, use the self-contained SVG icon and keep tool declarations aligned with the helper. Fix reported problems and rerun the check.

### Prepare and publish

1. Test the skill in OpenClaw. Update the skill version in the [manifest](../skills/headpond/SKILL.md), [README](../README.md), this guide and [upgrade guide](agent-costs.md). Leave the gateway version alone for a skill-only release.
2. Push the changes, merge them to `main` and wait for [both checks](https://github.com/brianmcguire/headpond/actions/workflows/smoke.yml) on the exact commit. Use that commit locally.
3. Install the [GitHub CLI](https://cli.github.com/) and the tested ClawHub CLI with `npm install --global clawhub@0.28.0`. Sign in locally with `gh auth login` and `clawhub login` if needed. Keep publishing credentials off GitHub Actions.
4. Replace the sample version and notes below. Rehearse first. The dry run checks the target and file fingerprint without uploading. A stale installation pin is reported in rehearsal and blocks publication.

```sh
python3 tools/clawhub_release.py dry-run 1.3.5
```

5. When the release is approved, publish once.

```sh
python3 tools/clawhub_release.py publish 1.3.5 --changelog "Describe the changes in this release"
```

The preflight checks that the skill description covers the local client and reserves live adaptive controls and aggregate cost comparisons for the gateway dashboard. It also checks that the description discloses the simulator status lookup and simulated spending requests, and that the instructions identify both commands as simulator-only. The hosted scanner performs its own review after submission.

The command exports committed skill files into a fresh directory, rescans them, verifies both GitHub jobs and checks the original listing, owner, download count and CLI fingerprint. It uploads those same files with GitHub provenance. It never creates a replacement listing or migrates ownership.

[Hosted ClawScan](https://docs.openclaw.ai/clawhub/cli#scan---slug-slug) runs after submission. The command waits up to 15 minutes and checks the public version, file hashes, icon, download count and final verdict. Even a clean status fails verification if ClawHub reports warnings. A failed verification cannot undo an upload. If interrupted, check the existing attempt before taking further action.

```sh
clawhub skill publication @brianmcguire/headpond --version 1.3.5 --json
python3 tools/clawhub_release.py verify 1.3.5
```

Run `verify` from the released commit once the version is publicly tagged latest. It compares the public package with that commit without uploading. If a warning appears, inspect the audit and fix the cause in a new patch on the same listing.

The gateway image remains a separate install. ClawHub distributes the skill under MIT-0. The Headpond gateway is Apache 2.0. [ClawHub publishing](https://docs.openclaw.ai/clawhub/publishing) · [ClawHub skill license](https://docs.openclaw.ai/clawhub/skill-format#license)

An explicit workflow tool is a future plugin option. OpenClaw also supports custom OpenAI-compatible providers. Headpond accepts buffered text calls, so validate streaming, tools, authentication, and agent lifecycle behavior before considering it as an agent's default provider. [OpenClaw custom providers](https://docs.openclaw.ai/concepts/model-providers/custom-providers)
