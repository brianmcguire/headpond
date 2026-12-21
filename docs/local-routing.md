# Local workflow intake

Automatic intake answers “Which workflow is this?” The [adaptive routing simulator](adaptive-routing.md) asks a different question. Can the local model handle more public requests at an acceptable quality and cost? Automatic intake stays private even when the simulator’s public rule changes.

[Routing diagram](../README.md#how-routing-works) · [Interactive diagrams](diagrams/README.md) · [Configure intake rules visually](designer.md#build-a-project-brief) · [Request automatic routing in OpenClaw](openclaw.md#use-the-skill-in-chat)

Run the [Docker quickstart](../README.md#docker-quickstart) for an entirely local, credential-free example. The default demo uses a small statistical text classifier and synthetic execution deployments. You can substitute a customer-operated chat model for classification independently of the execution models.

## Try one request

1. Open the dashboard. Under **Try a workflow**, choose **Infer workflow locally**. Enter a request with its intended job, for example “Extract the invoice number, tax, and total from INV-2045. Subtotal 100, tax 8, total 108.”
2. Select **Send request**. Expand the recent request. The classifier has its own entry, followed by every execution attempt. The selection and any escalation must come from the workflow’s approved private deployments. The explicit workflow aliases continue to use their existing rules.
3. Send the same kind of request through the API. Use the returned run ID to open its ledger entry. A successful chat response reports final-attempt usage. The ledger includes the classifier and any validation escalation.

   ```sh
   curl -i http://127.0.0.1:8080/v1/chat/completions \
     -H 'Content-Type: application/json' \
     --data '{"model":"headpond.auto","messages":[{"role":"user","content":"Triage this support ticket: the login page is down after maintenance."}]}'
   ```

4. Try an unrelated request. If the classifier abstains, the API returns HTTP 422 with a run ID. A local model failure returns 502. Either path ends before execution. A requested token limit above the inferred workflow cap also stops execution. A valid workflow prediction can still be wrong. Output checks and business review remain important.

## Define the customer policy

Start with the [working policy walkthrough](workflows.md). Both the demo and custom example include an `intake` object. Edit it in the policy selected by `HEADPOND_CONFIG`. Omit it for explicit routing only.

- **Allowed jobs.** The keys of `intake.examples` are the exact workflow IDs the classifier may choose. Include representative, non-sensitive examples of what the person asks the system to do. At least one approved private execution deployment is required for every listed workflow. The listed workflows must share one adapter mode so the dashboard can distinguish demo and provider execution.
- **Local example matching.** Without a classifier deployment, Headpond fits a TF-IDF nearest-example model at startup. It scores user messages against the labeled examples. The best match must meet `min_similarity` (default 0.23) and lead the next workflow by `min_margin` (default 0.06). These scores are similarity measures. Tune both thresholds on held-out examples that include unsupported and ambiguous jobs.
- **Local LLM.** Set `intake.classifier_deployment` to a private OpenAI-compatible deployment on loopback or the Docker host. The model receives the configured examples and the request's messages. Headpond accepts one exact allowed workflow ID or an abstention. Malformed replies, extra fields, unknown IDs, and truncated replies cause abstention. Similarity thresholds apply only to the example classifier.
- **Business constraints.** Headpond intersects the selected workflow’s routes with the private boundary before dispatch. Existing route ordering, length thresholds where both routes remain eligible, output-token ceilings and validators still apply. An inferred label cannot authorize a hosted fallback. The preview trusts operator-supplied deployment labels, so verify the execution and classifier servers’ actual network behavior. Configure one trusted customer environment per instance.
- **Revisions.** Bump the policy revision whenever model IDs, example texts, thresholds, boundaries or rates change. Restart the gateway to load the updated policy. Request and model response bodies stay out of SQLite.

## Connect a real local LLM

1. Start an approved local server that accepts buffered `POST /v1/chat/completions` requests with text messages and `max_tokens`. Confirm the exact served model ID, port and network accessibility from Headpond. For a host-native gateway, use a loopback endpoint. For Docker Desktop use `host.docker.internal`. Linux Docker Engine may require the host mapping shown below.
2. Generate a sandbox policy in the repository root. Replace the example model ID and port with your local server’s values. This configuration keeps execution synthetic while you evaluate a real classifier. To exercise real execution as well, use approved compatible deployments in the workflow routes. [Provider setup](environment-setup.md#connect-a-real-endpoint)

   ```sh
   python3 - <<'PY'
   import json
   from pathlib import Path
   policy = json.loads(Path("config/demo.json").read_text())
   policy["revision"] = "local-llm-pilot-v1"
   policy["deployments"]["intake-llm"] = {
       "adapter": "openai", "boundary": "private", "model": "YOUR_SERVED_MODEL_ID",
       "endpoint": "http://host.docker.internal:8000/v1/chat/completions",
       "input_usd_per_million": None, "output_usd_per_million": None
   }
   policy["intake"]["classifier_deployment"] = "intake-llm"
   Path("config/intake.local.json").write_text(json.dumps(policy, indent=2))
   PY
   ```

3. If required, set the deployment’s `token_env` to the name of a secret environment variable and pass that variable to Docker using `-e VARIABLE_NAME`. Configure input and output rates as decimal strings in USD per million tokens. Unknown rates remain null. Explicit zero rates represent zero marginal token fees and exclude hardware and operations.
4. Start the sandbox in a separate container and ledger.

   ```sh
   docker build -t headpond:local .
   docker run --rm --name headpond-intake -p 127.0.0.1:8081:8080 \
     --add-host=host.docker.internal:host-gateway \
     -e HEADPOND_CONFIG=/app/config/intake.json \
     --mount "type=bind,source=$(pwd)/config/intake.local.json,target=/app/config/intake.json,readonly" \
     -v headpond-intake-data:/data headpond:local
   ```

5. Visit `http://127.0.0.1:8081`, send a request using **Infer workflow locally**, and expand the classifier attempt. Check the recorded model, latency and provider-reported tokens. Missing usage or rates leave total inference cost unknown.

## Compare with current routing

Add a held-out sample for each expected workflow under `intake.comparison_cases`. The gateway accepts only a case ID at `POST /api/comparisons`; the server supplies both the sample and the baseline label. Use samples approved for **every baseline route**, including a hosted route where configured. A comparison is an explicit two-arm execution and can incur provider charges in both arms. Ordinary automatic requests execute only their selected route.

The dashboard compares both arms of each case under one policy revision. The baseline receives the known workflow ID. Automatic intake receives the same messages and must infer the job. The UI shows both immediate responses for review, then retains their workflow, status, execution deployments, metering and independent business outcomes. The latest 20 comparisons respect the usage filter and the **expected** workflow filter. Benchmark runs also appear in the activity totals and history, marked as benchmarks.

Total inference cost includes the classifier and every execution attempt with configured rates. The embedded classifier has no token fees. CPU time, electricity and hardware costs are outside this number. Unknown costs display as a dash. Compare dispatch time alongside cost. It is the sum of measured model-call durations and excludes HTTP and ledger overhead. A difference is shown for two validated arms with complete pricing and a matching workflow. It is a per-request estimate. A representative evaluation with business acceptance and review costs is needed to establish customer savings.
