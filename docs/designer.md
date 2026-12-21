# Design a workflow in the dashboard

Use the designer to set rules for your own workflow. The [automatic adaptive routing walkthrough](adaptive-routing.md) demonstrates a reversible change to one public example in an isolated simulator. New workflows keep the rules you publish.

Use the designer to create a workflow, edit an existing one or duplicate it under a new ID. Your app and OpenClaw can use a published ID immediately. You can change the route later without changing the callers.

## Start the gateway

From a fresh checkout, run the [Docker quickstart](../README.md#docker-quickstart) or use Python 3.11+.

```sh
git clone https://github.com/brianmcguire/headpond.git
cd headpond
python3 -m headpond
```

Already running an older version? From a clean checkout, use `git pull --ff-only`. Rebuild with `docker compose up --build --wait` or restart the Python process once to load the new software. Keep the same database and volume. Updating an OpenClaw skill alone does not update the server.

Keep the gateway running. If you started it with Python, leave that terminal open. Check [gateway health](http://127.0.0.1:8080/healthz) for `{"status": "ok"}`. Open [Workflow designer](http://127.0.0.1:8080/designer) and click **New workflow**. The example below uses the default simulated catalog and requires no provider account. Use the gateway's actual port if different.

## Build a project brief

1. **Business task** — Name it **Project brief**. Check the generated ID `project.brief`. Keep **Restricted · private only**. Enter this synthetic sample.

   > Write a project brief. Testing is complete and the launch is Friday.

   The ID becomes stable after publication. The sample fills the dashboard playground. Your application supplies instructions and input with each real request.

2. **Intake rules** — For a button or scheduled job that already identifies the task, leave automatic intake off. For this exercise, enable **Include in automatic intake** and replace the suggested example with these two lines.

   ```text
   Write a project brief
   Summarize project status and risks for leadership
   ```

   For **Comparison request**, enter `Write a project brief for leadership. Testing passed and the pilot starts Monday.` This enables the paired dashboard test. Leave **Shared matching thresholds** unchanged unless you intend to tune the entire catalog. Higher minimum similarity or a larger lead over the second match makes the embedded matcher more selective. An operator-configured local LLM uses the examples without these numeric thresholds.

3. **Model routing** — Choose `private-economy` first and `private-standard` second. Set the character threshold to **120**. The count includes the combined message text. With two eligible routes a request of 120 characters or more starts on the second model. Shorter requests can retry there once if a completed reply fails its check. Leave the threshold empty for retry only. Provider errors end the run.

4. **Output checks** — Choose **384** maximum output tokens and **Complete, nonempty text**. The limit applies per attempt. A complete reply can still be wrong. Decide whether the work is usable during review.

5. **Review & publish** — Confirm the 68-character sample selects `demo-economy` by ID and through automatic intake. The preview runs the gateway's route planner and embedded matcher without sending requests to any provider or adding ledger entries. If you use an LLM classifier, the preview marks automatic selection as untested. Select **Publish workflow** to activate a new revision.

## Verify and connect

- **Dashboard** — The new workflow is selected under **Try a workflow**. Click **Send request** and check the serving model, revision and attempts under **Recent requests**. Accept or reject the result after review. Under **Compare routing**, run both routes to compare token use, cost and results. Live providers can charge for each attempt.
- **Application** — Expand **Use this workflow in an app or OpenClaw** to see the request body for the selected workflow. Use the [backend examples](workflows.md#3-connect-an-application) to read the response and run ID. For local classification use `headpond.auto`. A weak or ambiguous match returns HTTP 422. Ask for a concrete workflow ID.
- **OpenClaw** — With the [skill installed](openclaw.md), ask the agent to run its helper with `--list-workflows`. Confirm `project.brief` appears. Then send the prompt below and look up the returned run ID in Headpond. Publishing does not change the agent's normal chat model.

  > Use Headpond with project.brief. Send “Write a project brief. Testing is complete and the launch is Friday.” once. Return the serving model and run ID.

To prove the rule works, reopen **Workflow designer**, select **Project brief** and change the threshold to **50**. Preview and publish. Send the same text again. Both requests use the same ID, but the second now goes directly to `demo-standard`. The demo uses simulated replies, tokens and prices.

## Edit and recover

- **Duplicate** creates a new draft. Give it a new ID and distinctive intake examples. Automatic matching starts off on the copy to avoid competing with the original. Drafts live in the current page until published.
- **History** shows the latest 20 published revisions and the original host policy. Restoring applies the entire chosen catalog as another revision. Later workflows can disappear from the active catalog. Recorded runs stay in the ledger. Reload other open dashboard tabs after a change. A stale designer cannot overwrite another publication.
- The gateway saves workflow definitions, samples, matching examples and comparison cases in SQLite alongside the ledger. Use synthetic examples and keep the database private. A normal restart reuses the published policy. Back up the database before replacing a volume.
- Each distinct base configuration has its own history in the same database. Changing the contents of `HEADPOND_CONFIG`, including the revision, selects the history for that configuration or starts from its original workflows. Returning to the same configuration resumes its saved policy. The designer leaves the host file untouched.

## Operator setup for real models

This is a trusted, single-process local preview. Keep it bound to loopback. Register endpoints, encrypted bearer credentials and prices on the [Models page](models.md). In the designer, select a saved deployment under **Model routing**. A dedicated local classifier deployment is still configured on the host. Verify each private network path before allowing sensitive data. A restricted workflow in the base policy must stay restricted. Automatic intake requires an eligible private route and excludes hosted routes even on retry. Use the same execution adapter for all automatically matched workflows.

With **any real deployment** present, the designer starts locked for editing unless the operator sets `HEADPOND_DESIGNER_TOKEN` on the gateway before startup. Use a dedicated random value supplied by your secret manager. For Docker, pass the environment variable with `-e HEADPOND_DESIGNER_TOKEN` on the [provider run command](environment-setup.md#connect-a-real-endpoint). Enter it only in the local designer unlock form. Keep it out of prompts, URLs, source control and the OpenClaw skill. The page retains it in memory until navigation.

The demo allows editing without a token by default. A token also protects a demo catalog when configured. Set `HEADPOND_DESIGNER=off` on the server to disable the editor while continuing to serve the active policy. The token covers designer APIs only. Inference, activity and outcome APIs remain local and unauthenticated. Before sharing a deployment across users, add authentication, authorization and network controls.
