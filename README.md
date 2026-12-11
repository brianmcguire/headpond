# Headpond

**Open-source model routing for business workflows.**

Headpond is a standalone gateway project for teams that use more than one language model. Applications identify the business workflow they are running, such as extracting invoice fields or drafting an assessment finding. A versioned policy determines which deployments may handle that workflow. The gateway records why it chose a route and connects the cost of every attempt to the result the business accepted.

**Project status.** This is an early design-stage repository. The [environment guide](docs/environment-setup.md) contains a runnable offline scorecard and steps for evaluating routes on an existing gateway. The standalone Headpond runtime and production dashboard are planned.

## Why use it

A finance team may be comfortable sending sanitized invoice fields to a hosted model, while raw invoices must stay on a private deployment. A reviewer may accept a routine draft from a small model and require a higher-quality route when evidence is incomplete. Those are different business decisions even when both requests consist of text.

| For | What Headpond is designed to provide |
| --- | --- |
| Workflow owners | Define what an acceptable result looks like. See whether a model change improves cost without breaching the workflow's quality or latency thresholds. |
| Platform and governance teams | Put deployment allowlists, data boundaries, budgets, and fallback rules in a reviewable policy. Trace each decision to the policy version and model deployment that served it. |
| FinOps teams | Attribute usage to workflows and compare cost per accepted result, including model calls, classifier overhead, retries, escalations, and material rework. |

## How routing is designed to work

1. **Identify the workflow.** An authenticated application submits an approved workflow alias such as `invoice.extract`. The alias resolves to a policy under the caller's tenant and application.
2. **Build the eligible set.** Deterministic rules enforce data classification, provider and region restrictions, model capabilities, and the remaining budget. If no deployment qualifies, return a typed denial or send the work to a review queue.
3. **Choose an eligible route.** Apply a versioned rule for known request types. An optional local classifier can suggest a tier or abstain for ambiguous requests. Its suggestion stays within the policy's eligible set.
4. **Validate and record the attempts.** Check the output against the workflow's validator. Any retry or escalation must pass policy and the remaining budget again. Record route reasons, deployment versions, latency, tokens, and cost provenance for each attempt.
5. **Join the decision to the outcome.** The workflow's authoritative application reports whether the result was accepted, rejected, or still pending. Compare quality and all-in cost against the incumbent route on comparable work.

A pilot might start with a private economy model for invoice extraction. The application validates required fields and reconciles totals. A failed validation can trigger one approved escalation or manual review. A cloud model is eligible only for the data classifications, regions, and purposes the policy permits.

## What teams can measure

The dashboard design lets teams compare model mix, token usage, latency, acceptance rate, and cost per accepted result by workflow and policy version. A decision record explains which rule selected or denied a route. The cost view includes retries, fallbacks, and rework, and flags pending outcomes and estimates so teams can see how much evidence supports the comparison.

## How this compares with existing routers

| Project | Documented capabilities |
| --- | --- |
| **LiteLLM** | Unified proxy, configurable rule- and classifier-based routing, shadow and live comparisons, and cost and quality measurement through Auto Router and Lens. [Auto Routing](https://docs.litellm.ai/docs/proxy/auto_routing) · [Model optimizations](https://docs.litellm.ai/docs/proxy/lens/model-optimizations) |
| **vLLM Semantic Router** | Policy recipes, local decision models, private and cloud routes, spend budgets, route records, shadow dispatch, and evaluation tools. [Project](https://github.com/vllm-project/semantic-router) · [v0.5 release](https://vllm-project.github.io/2026/12/02/v0.5-vllm-sr-ariadne-release.html) |
| **Portkey** | Conditional routing on request metadata and configuration, with configurable retries and fallbacks. [Conditional routing](https://portkey.ai/docs/product/ai-gateway/conditional-routing) · [Fallbacks](https://portkey.ai/docs/product/ai-gateway/fallbacks) |

Headpond's proposed distinction is **one portable workflow contract connected to a business outcome and a release decision**. The contract states which controls must hold, which application confirms acceptance, and what evidence a new route must produce. Teams should be able to run the same checks on two runtimes and carry the contract and evidence with them when they switch. A candidate route can cost less per token and still fail because it raises rework, misses the quality floor, or cannot enforce a required data boundary.

This is a design goal. A customer pilot should compare it with the incumbent on the same workflow, approved model pool, data boundaries, and measurement window.

## Start with one workflow

1. [Run the offline scorecard](docs/environment-setup.md#1-run-the-offline-scorecard). It uses Python 3 and synthetic data with no provider credentials.
2. [Set up a sandbox pilot on your current gateway](docs/environment-setup.md#2-set-up-a-pilot-environment). Configure two approved routes, write the workflow contract, and run the comparison.
3. [Use the standalone implementation checklist](docs/environment-setup.md#7-build-and-deploy-the-standalone-runtime). It describes the service boundaries and exit criteria for moving from a sandbox to staging and production.

Open an issue to propose a workflow, conformance fixture, or provider integration. Use synthetic or public data in examples.

## License

Headpond is licensed under the [Apache License, Version 2.0](LICENSE).
