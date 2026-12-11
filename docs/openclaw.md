# Use Headpond with OpenClaw

Headpond runs as a Docker service. ClawHub can distribute a skill that teaches OpenClaw how to call it. The repository includes an [optional skill](../skills/headpond/SKILL.md) for explicit text workflow requests. The skill makes no changes to OpenClaw's default model and starts no services.

## Try the skill locally

1. Complete the [Docker quickstart](../README.md#docker-quickstart) on the same machine as the OpenClaw process. The preview listens on host loopback. An OpenClaw process inside a separate container or a remote gateway has its own loopback address.
2. Copy the `skills/headpond` folder into the `skills` directory of the target OpenClaw workspace. Start a new session, then run `openclaw skills list` and check that Headpond is available to that agent. [OpenClaw skill locations](https://docs.openclaw.ai/tools/skills)
3. Ask the agent, “Use Headpond to triage this synthetic ticket. The login page is unavailable after maintenance.” Check that the local dashboard received a `ticket.triage` run.
4. Restrict use to requests you intend to send through the gateway. The built-in fixture makes no provider calls. A configured hosted deployment can transmit input and incur charges.

## Publish the skill to ClawHub

After testing from OpenClaw, a maintainer can sign in with the ClawHub CLI and publish the skill folder from the repository root. The slug below is a proposal. Confirm it is available for your owner before publishing.

```bash
clawhub login
clawhub skill publish ./skills/headpond --slug headpond --name Headpond
```

Wait for the registry checks to complete, then use the listing's install command. The gateway image remains a separate install. [ClawHub publishing](https://docs.openclaw.ai/clawhub/publishing)

An explicit workflow tool is a future plugin option. OpenClaw also supports custom OpenAI-compatible providers. Headpond's preview accepts buffered text calls, so validate streaming, tools, authentication, and agent lifecycle behavior before considering it as an agent's default provider. [OpenClaw custom providers](https://docs.openclaw.ai/concepts/model-providers/custom-providers)
