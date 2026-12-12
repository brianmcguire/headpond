# Use Headpond with OpenClaw

Headpond runs as a Docker service. ClawHub can distribute a skill that teaches OpenClaw how to call it. The repository includes an [optional skill](../skills/headpond/SKILL.md) for explicit text workflow requests. The skill makes no changes to OpenClaw's default model and starts no services. Its helper requires Python 3 and an OpenClaw execution policy that permits the helper to run.

## Try the skill locally

1. Complete the [Docker quickstart](../README.md#docker-quickstart) on the same machine as the OpenClaw process. The preview listens on host loopback. An OpenClaw process inside a separate container or a remote gateway has its own loopback address.
2. Install the [Headpond skill from ClawHub](https://clawhub.ai/brianmcguire/skills/headpond).

   ```bash
   openclaw skills install @brianmcguire/headpond --version 1.0.6
   openclaw skills info headpond
   ```

   For development from source, copy `skills/headpond` into the `skills` directory of the target OpenClaw workspace. Start a new session after installing. [OpenClaw skill locations](https://docs.openclaw.ai/tools/skills)
3. Ask the agent, “Run the Headpond smoke test. I authorize one synthetic request.” Match the returned run ID with the `ticket.triage` entry in Headpond. With the demo policy, the selected model is `demo-economy` and the result is an incident at high priority.
4. Restrict use to requests you intend to send through the gateway. The built-in fixture makes no provider calls. A configured hosted deployment can transmit input and incur charges.

## Publish an update to ClawHub

After testing from OpenClaw, a maintainer can sign in with the ClawHub CLI and publish the skill folder from the repository root. The public package is published under `@brianmcguire/headpond`.

```bash
clawhub login
clawhub skill publish ./skills/headpond --slug headpond --name Headpond
```

Wait for the registry checks to complete, then use the listing's install command. The gateway image remains a separate install. ClawHub distributes the skill under MIT-0. The Headpond gateway is Apache 2.0. [ClawHub publishing](https://docs.openclaw.ai/clawhub/publishing) · [ClawHub skill license](https://docs.openclaw.ai/clawhub/skill-format#license)

An explicit workflow tool is a future plugin option. OpenClaw also supports custom OpenAI-compatible providers. Headpond's preview accepts buffered text calls, so validate streaming, tools, authentication, and agent lifecycle behavior before considering it as an agent's default provider. [OpenClaw custom providers](https://docs.openclaw.ai/concepts/model-providers/custom-providers)
