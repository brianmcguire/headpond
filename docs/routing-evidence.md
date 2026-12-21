# What the routing walkthrough demonstrates

[Use automatic adaptive routing on a real workflow](live-routing.md) to compare local and hosted models with your own rates and human reviews. The standard gateway tracks paired test spend separately from business outcomes.

[Watch the 1:49 walkthrough](https://youtu.be/u2SMFIHZnME) · [Reproduce the decision locally](adaptive-routing.md) · [Inspect the original RC19 release](https://github.com/brianmcguire/headpond-for-openclaw/tree/v0.1.0-rc.19)

Headpond uses a business outcome as the unit of comparison. If the first reply fails a check and a second attempt succeeds, both attempts cost money. The denominator grows only when a reviewer accepts the work. That distinction matters when deciding which model should receive the next request.

The [updated recording and English captions](https://github.com/brianmcguire/headpond-for-openclaw/tree/9df3f9e2af6ccbdba5befbabcc89eeca21a187cd) use the same routing code as RC19. The walkthrough opens with the cost of a successful business outcome. When an agent works unattended, an inexpensive call can become expensive if it needs retries or produces work that nobody accepts.

## From the OpenClaw challenge to Headpond v1.2

| Capability in the recording or challenge build | Where to find it in Headpond |
| --- | --- |
| Select a route from business rules, explain it and account for retries | [Standard gateway](workflows.md), [visual designer](designer.md), [cost previews and receipts](agent-costs.md) |
| Plan for retries, hold an eligible hosted attempt for one decision, expire it or decline it | [Spending approvals](adaptive-routing.md#4-approve-a-single-hosted-attempt). A hard estimate limit still wins. |
| Check claims against source lines, identify missing signoff, separate a correct extraction from a usable result | [Intake and evidence review](adaptive-routing.md). Try the same fictional packet with one line removed. |
| Compare routes using reviewed results, test a signed and unsigned pair, change one public cutoff and roll it back | [Automatic adaptive routing](adaptive-routing.md#5-test-a-rule-change-and-see-it-roll-back). Use example history or build your own reviewed history in the simulator. |
| Request a quote or check which model would get the next example from chat | [OpenClaw instructions](openclaw.md#try-automatic-adaptive-routing). The helper returns the run ID and a link for review. It cannot approve its own request. |

The gateway and the skill have different roles. Run the gateway on the helper host first. The **standard gateway** connects to your own providers and applies the policies you publish. The **simulator** exercises the new review and routing loop with fictional data and separate storage. It takes no provider credentials. Its automatic decision cannot modify your normal gateway’s model catalog or workflows.

## What the separate experiments established

- **Agent permissions.** In a [recorded OpenClaw session](https://github.com/brianmcguire/headpond-for-openclaw/blob/v0.1.0-rc.19/docs/AGENT-SESSION.md), the protected tool could request a quote and report missing evidence. The sandbox denied self-approval and a test export. The [OpenShell policies, offline test and records](https://github.com/brianmcguire/headpond-for-openclaw/tree/v0.1.0-rc.19/security) belong to that setup. Installing Headpond or the ClawHub skill alone does not install OpenShell or restrict the other tools available to an agent.
- **Local and hosted models.** The [recorded hardware trial](https://github.com/brianmcguire/headpond-for-openclaw/tree/v0.1.0-rc.19/live-routing) used the same fictional public input ten times each on Qwen4 on DGX Spark and hosted GPT-6.3 Astra. All twenty extractions validated. A paired check also tested each model with the signoff removed. For one subsequent OpenClaw request the trial temporarily raised the cutoff, ran the request locally, then restored the earlier rule.
- **Evidence limits.** The trial assumed $0.001 per local extraction and estimated $0.004968 for the hosted extraction. Repeated technical validation on one example provides no human acceptance rate. The trial did not establish production savings. The simulator’s illustrative rates are independent of those figures.

## How to evaluate your own workflow

Choose a task with a clear acceptance decision. Define the minimum data boundary, required fields, quality target and latency limit before comparing models. Use the same representative, authorized inputs for each eligible route. Review outputs under the same criteria. Count all attempts, including failed runs, and record missing prices as unknown. Calculate **total estimated inference cost ÷ accepted outcomes** for each route. With no acceptances, that metric is undefined.

Check review time, operating cost and error rates before moving traffic. Keep the previous revision available in the [workflow designer](designer.md#edit-and-recover). See the [pilot methodology](../README.md#how-to-test-whether-routing-saves-money) for a worked example.
