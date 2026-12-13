# Explore the Headpond workflows

Choose a diagram to see the request path. GitHub and ClawHub show static previews. For zoom, search and path tracing, download the standalone HTML and open it in a browser. Each viewer works offline with no running gateway. Changing a diagram has no effect on the live policy.

| Question | Preview | Download viewer | Edit source |
| --- | --- | --- | --- |
| How does a request reach an approved model? | [Routing workflow](../media/routing.png) | [Routing HTML](https://github.com/brianmcguire/headpond/raw/refs/heads/main/docs/diagrams/routing.html) | [Workflow JSON](routing.workflow.json) |
| What does the OpenClaw helper send and return? | [Chat sequence](../media/openclaw.png) | [OpenClaw HTML](https://github.com/brianmcguire/headpond/raw/refs/heads/main/docs/diagrams/openclaw.html) | [Sequence JSON](openclaw.sequence.json) |

## Trace your first run

1. [Load the team policy](../workflows.md#1-load-a-working-policy). It uses simulated replies and prices.
2. [Send the release notes example from chat](../openclaw.md#use-the-skill-in-chat) or [use your application](../workflows.md#3-connect-an-application). Follow the automatic branch to the matching workflow. An unclear match stops before execution.
3. Look up the run ID in **Recent requests**. Compare the serving model with the approved deployment under `workflows` in [the policy](../../config/workflows.example.json). Check each attempt before recording an outcome.
4. [Try changing the threshold](../workflows.md#2-see-how-a-rule-selects-the-model) for the project brief. Keep the input fixed so you can see what the rule changed.

## Maintain the diagrams

The sources use Archify 2.17. Set `ARCHIFY` to the path of its `bin/archify.mjs` file. Run these commands from the repository root with Node.js and Chrome or Chromium installed.

```sh
for spec in routing.workflow openclaw.sequence; do
  type=${spec#*.}
  input=docs/diagrams/$spec.json
  output=docs/diagrams/${spec%.*}.html
  node "$ARCHIFY" validate "$type" "$input" --quality showcase --json || exit 1
  node "$ARCHIFY" deliver "$type" "$input" "$output" --quality showcase --json || exit 1
  node "$ARCHIFY" visual-check "$output" --json || exit 1
done
```

Inspect the generated light and dark screenshots. Keep the check reports and screenshots local. Export updated PNGs to `docs/media/` and review them at the width of a README. These previews use a tighter crop and larger type for small screens. When publishing a new skill version, link its previews to the Git commit containing the images.

The generated viewers include Archify code covered by the [MIT license](ARCHIFY-LICENSE.txt). Headpond remains Apache-2.0.
