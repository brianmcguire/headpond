# Headpond

Headpond is an open-source project for routing model requests by business workflow and measuring what each accepted result costs.

A workflow can specify which models may process its data, when to escalate to a more capable model, and what counts as an accepted result. Headpond is designed to join those decisions and their costs to the outcome the application reports.

## Project status

Headpond is in the design stage. This repository is the starting point for the project. The gateway, provider adapters, and dashboard are planned.

## Planned scope

- **Workflow policies** define eligible deployments, data boundaries, budgets, and fallback behavior.
- **A standalone gateway** exposes an OpenAI-compatible interface and routes across approved local and hosted models. An optional local classifier can advise on ambiguous requests within the policy.
- **Decision records and usage accounting** explain which model ran, why it was selected, and what each attempt cost.
- **Outcome measurement** compares cost per accepted result against an agreed baseline and includes retries, escalations, and material rework.
- **Conformance fixtures** let maintainers test the same policy against multiple runtimes before changing production routing.

## Get involved

Open an issue to propose a workflow to benchmark, a policy example, or a gateway integration. Use synthetic examples or public data when sharing sample inputs.

## License

Headpond is licensed under the [Apache License, Version 2.0](LICENSE).
