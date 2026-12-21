# Use Headpond from an OpenClaw session

**Start the Headpond gateway first.** Installing the ClawHub skill does not install or start Headpond. Both the dashboard and the skill need the gateway running. Already installed an older version? [Update the gateway and skill](agent-costs.md#upgrade-an-existing-installation) before using cost previews and receipts.

The skill sends a text request when you ask it to use Headpond. Your usual OpenClaw model still handles the conversation and can see what you type. Headpond accounts for calls through its own gateway. It does not capture the rest of the agent's token use.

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
   openclaw skills install @brianmcguire/headpond --version 1.1.3
   openclaw skills info headpond
   ```

   For a previous ClawHub install, run `openclaw skills update @brianmcguire/headpond` instead of installing again. For a source checkout, install `openclaw skills install ./skills/headpond` from the repo root. Check that the intended skill is eligible for the agent and its execution policy permits the helper.

## Tool scope

Skill v1.1.3 bundles the Python helper, the skill instructions, the display settings and a self-contained SVG frog icon. The helper uses only the Python standard library. If you already run gateway v1.1.0, update just the skill with `openclaw skills update @brianmcguire/headpond`. Your gateway configuration, providers and run history stay in place.

Allow the bundled Python helper under your existing execution policy. It reads the optional `HEADPOND_PORT` setting and connects only to the local gateway at `127.0.0.1`. The [skill manifest](../skills/headpond/SKILL.md) lists the five method and path combinations for health, workflows, previews, execution and receipts. The declaration describes intended use. The host controls execution, and the gateway controls which providers can receive requests.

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

After testing from OpenClaw, a maintainer can sign in with the ClawHub CLI and publish the skill folder from the repository root. The public package is published under `@brianmcguire/headpond`.

```bash
clawhub login
clawhub skill publish ./skills/headpond --slug headpond --name Headpond
```

Wait for the registry checks to complete, then use the listing's install command. The gateway image remains a separate install. ClawHub distributes the skill under MIT-0. The Headpond gateway is Apache 2.0. [ClawHub publishing](https://docs.openclaw.ai/clawhub/publishing) · [ClawHub skill license](https://docs.openclaw.ai/clawhub/skill-format#license)

An explicit workflow tool is a future plugin option. OpenClaw also supports custom OpenAI-compatible providers. Headpond accepts buffered text calls, so validate streaming, tools, authentication, and agent lifecycle behavior before considering it as an agent's default provider. [OpenClaw custom providers](https://docs.openclaw.ai/concepts/model-providers/custom-providers)
