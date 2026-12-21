# Register a local or hosted model

[Use automatic adaptive routing on a real workflow](live-routing.md) to compare local and hosted models with your own rates and human reviews. The standard gateway tracks paired test spend separately from business outcomes.

**Start the Headpond gateway before opening Models.** The gateway hosts the dashboard. Installing the OpenClaw skill does not start it. Follow step 1 below to start it with model editing enabled.

Use **Models** to connect an OpenAI-compatible chat server to Headpond. You can register a deployment, change its endpoint, replace a bearer key and set input and output prices without editing JSON. The workflow designer then lets you decide which work the model may handle.

## 1. Enable operator access

Use a trusted, single-user machine. Keep Headpond on loopback. The designer token protects model and workflow editing only. Anyone who can reach the local inference API can still run published workflows and potentially incur charges.

For a new installation, clone the repository and open its folder.

```sh
git clone https://github.com/brianmcguire/headpond.git
cd headpond
```

For the Docker steps, start Docker with Compose v2 installed. For an existing clean checkout, run `git pull --ff-only` first. If the Python gateway is already running, stop it with Ctrl+C before restarting it with operator access. Keep your current database and base policy by reusing your original `HEADPOND_DB` and `HEADPOND_CONFIG` settings. Updating the OpenClaw skill does not upgrade the server.

1. Save a long random **designer token** in your password manager. Use a dedicated value separate from all provider keys.
2. In Bash, from the repository root, run the following commands. Paste the designer token at the hidden prompt. If you already supply `HEADPOND_DESIGNER_TOKEN` through your environment, keep that value.

   ```bash
   read -rs -p "Designer token: " HEADPOND_DESIGNER_TOKEN
   export HEADPOND_DESIGNER_TOKEN
   docker compose up --build --wait
   ```

   For Python 3.11+, use the same first two lines. In place of the Docker command, start a virtual environment and the gateway.

   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python -m headpond
   ```

3. Keep the gateway running. If you used Python, leave its terminal open. Check [gateway health](http://127.0.0.1:8080/healthz) on the gateway host for `{"status": "ok"}`. Open [Models](http://127.0.0.1:8080/models) and enter your designer token. Adjust the port for your installation. When using a remote execution host, open the dashboard through a trusted [local tunnel](openclaw.md#use-another-local-port).
4. Provide the same token every time you start the gateway or recreate its container. A new shell needs the environment variable set again. The token unlocks saved credentials. Keep it out of source control, chat and URLs.

## 2. Register a deployment

Choose **Register model**. A deployment pairs one served model with an endpoint and rates. Use separate deployment IDs for different endpoints, accounts or regions.

1. Choose **Local / private** or **Hosted**. Pick **Ollama**, **LM Studio**, **OpenAI** or **OpenRouter** to fill the endpoint. For another OpenAI-compatible provider, choose **Custom** and paste its API base URL. Check the address from the gateway's perspective, especially with Docker.
2. Select the authentication method. Enter a provider key only in **API key**. For a saved connection you can keep the existing key at the same endpoint.
3. Click **Connect & discover**. Headpond reads the provider's catalog and available prices. No prompt is sent, no workflow runs and no model is registered yet.
4. Pick a chat model under **Available models**. Large lists have a filter. A single result fills an empty model field automatically. Check the suggested deployment ID and adjust it if needed. The provider may also list models that do not support text chat or require additional access.
5. Review the price source, lookup time and sample cost. Use your contracted or internal rates if they differ. Choose **Register model** when ready, then verify the connection below.

If the provider cannot list models, you can still enter the exact model and deployment IDs manually. A failed lookup does not change any saved settings.

![Headpond Models showing a filtered OpenRouter catalog, a selected model and suggested token prices](media/model-discovery.png)

This screenshot shows a public catalog lookup without a key. Supply your own credentials before using a model that requires them. The example prices are a snapshot.

### Where prices come from

| Connection | Discovery and pricing |
| --- | --- |
| OpenAI | Headpond reads [your model list](https://platform.openai.com/docs/api-reference/models/list) and matches exact IDs against the public [standard text rates](https://developers.openai.com/api/docs/pricing). The separate public price lookup sends no key or model list. For tiered models, the suggestion uses the short-context rate. |
| OpenRouter | Headpond converts [prompt and completion prices](https://openrouter.ai/docs/guides/overview/models) from dollars per token to dollars per million. Variable or unavailable rates stay unknown. |
| Ollama and LM Studio | The gateway checks the configured API base plus `/models`. For an unauthenticated private server with a missing `/v1/models` route (404 or 405), it also tries [Ollama's local catalog](https://docs.ollama.com/api/tags) at `/api/tags`. Set internal rates if you want to include hardware costs. |
| Other compatible servers | Headpond reads `data[].id` or Ollama-style `models` entries. Your catalog can include `input_usd_per_million` and `output_usd_per_million` on each model or inside its `pricing` object. Headpond never sends private model IDs to a price service. |

Discovery reads up to 2,000 models in one response. The built-in price integrations use the preset API addresses. If a rate cannot be verified, leave it blank for **Unknown**. Two basic token rates cannot account for every cache discount, long-context tier, tool fee or provider charge.

To check for price changes, reopen a saved model and choose **Connect & discover**. Use **Refresh catalog** to check again while the list is open. Headpond preserves saved prices and manual overrides on refresh. Choose **Use suggested rates** to apply available changes, then **Save changes**. Prices never update in the background. Historical costs stay as recorded.

### Field reference

| Field | What to enter |
| --- | --- |
| Local / private | Choose this only after verifying the network and provider can handle private data. The label is an operator decision. |
| Hosted | Use an HTTPS chat endpoint for external processing. Hosted deployments are available for eligible general workflows called by ID. Automatic intake skips them. |
| Deployment ID | A stable local name, such as `local-fast`. This is the selection in **Model routing**. |
| Model ID | The exact model name your server expects in the upstream request. |
| API base URL or chat completions endpoint | Use a base such as `https://provider.example/v1` or the full URL ending in `/chat/completions`. A bare host defaults to `/v1`. Exclude usernames, passwords, query strings and fragments. |
| Authentication | Choose **No authentication** for a server that needs none, or select **Bearer API key** and paste the key alone. Headpond supplies the Bearer prefix. |
| Token prices | USD per million input and output tokens. Use the provider's contracted rates or your internal local rates. A blank price means unknown. Use zero only if you intend to record zero cost. |

For a server listening on port 11434, a Python gateway on the same machine might use `http://127.0.0.1:11434/v1/chat/completions`. With Docker Desktop, the gateway might use `http://host.docker.internal:11434/v1/chat/completions` if the host server accepts that network path. Loopback inside a container points to that container. Use HTTPS for remote bearer credentials. A hosted URL might look like `https://provider.example/v1/chat/completions`. Replace that placeholder with your actual endpoint.

The sample price uses 1,000 input and 250 output tokens. At illustrative rates of $2.50 and $10 per million tokens, the estimate is $0.005. Real run costs use the provider's reported token counts. If either rate or token usage is missing, the full cost is unknown.

## 3. Verify the connection

1. Confirm the model appears in **Model catalog** after saving. Saving sends no request to the provider.
2. Optionally choose **Test connection** and confirm. This sends “Reply with OK.” to the saved endpoint with a 16-token output cap. It may incur provider charges. The test reports usage and estimated cost when available. It is excluded from workflow totals.
3. If the test fails, verify the gateway can reach the full URL, the model ID is exact, the key has access, and the server supports buffered text chat with `max_tokens`. The adapter skips redirects. It does not implement provider-specific custom headers, query-based credentials, streaming or tool calls.

## 4. Use the model

Select **Create workflow with this model**, unlock the [workflow designer](designer.md) and enter the business task. The deployment is preselected under **Model routing**. For an existing workflow, open the designer and select it from the list. Use one or two approved provider deployments. A simulated route cannot be paired with a real one.

For automatic matching, use a private route. If the default demo already uses automatic intake, review the **Move automatic intake to provider models** checkbox. Confirming it removes the simulated intake examples and comparison cases from the new revision. Demo workflows remain callable by ID. You can leave automatic intake off and use explicit workflow IDs without changing the matching catalog.

Preview and publish. Use **Send request** with synthetic text, then check **Recorded activity → Provider**. Expand the request and verify the model, revision, input and output tokens and estimated cost. Use the published **workflow ID** in your application or [OpenClaw session](openclaw.md). The agent never needs provider keys or the designer token.

## 5. Maintain credentials and prices

- Models created here are stored in the gateway database for the current base policy. Deployments loaded from a host file stay read-only. A changed base policy selects a separate catalog and history.
- Saved keys are encrypted with AES-GCM using a key derived from the designer token. The model API reports credential status and never returns the saved key. Back up the database and store the token separately. The gateway needs access to plaintext keys in memory when sending provider calls.
- To rotate a key, open the deployment, choose **Bearer API key**, enter the replacement and save. To remove it choose **No authentication**. A changed endpoint requires a fresh key or explicit removal. If a key appears locked after restart, restore the original designer token and restart, or replace that key using the current token.
- Changing prices affects subsequent calls. Historical attempts keep their recorded rates. Reassign active workflows before removing a deployment. Changes are checked against current workflow boundaries.
- **History** restores workflow definitions against the current model catalog. It cannot undo model edits or restore credentials. A missing or incompatible model prevents restoration. Keep deployment IDs tied to their original purpose.
