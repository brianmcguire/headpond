"use strict";

const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat();
const currency = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 9,
});
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const reasonLabels = {
  workflow_classification: "Local workflow decision",
  private_intake: "Private intake boundary",
  workflow_default: "Workflow default",
  adaptive_local: "Adaptive routing · local threshold expanded",
  input_threshold: "Input length met the threshold",
  validation_escalation: "Escalated after validation failed",
};
const statuses = {
  classified: "Workflow selected",
  classifier_error: "Classifier unavailable",
  abstained: "Needs an explicit workflow",
  policy_denied: "Blocked by policy",
  validated: "Validated",
  validation_failed: "Validation failed",
  provider_error: "Provider error",
  running: "Running",
  dispatching: "Dispatching",
  interrupted: "Interrupted",
  awaiting_approval: "Awaiting spending approval",
  approval_expired: "Quote expired",
  approval_declined: "Spending declined",
  approval_policy_changed: "Quote canceled by policy change",
  approval_changed: "Quote changed",
  pricing_unavailable: "Price unavailable",
};
let catalog = [];
let intake = null;
let refreshing = 0;
let busy = false;
let routingLab = false;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

async function api(path, method = "GET", data) {
  const settings = { method, cache: "no-store" };
  if (data !== undefined) {
    settings.headers = { "Content-Type": "application/json" };
    settings.body = JSON.stringify(data);
  }
  const response = await fetch(path, settings);
  const body = await response.json();
  const run = response.headers.get("X-Headpond-Run-Id");
  if (!response.ok) {
    const error = new Error(body.error?.message || "The request failed.");
    error.run = run;
    error.approval = response.status === 402 && body.error?.code === "approval_required";
    throw error;
  }
  return { body, run };
}

function dollars(value) {
  return value === null || value === undefined ? "—" : currency.format(value / 1e9);
}

function tokens(value) {
  return value === null ? "—" : number.format(value);
}

function announce(message, error = false) {
  byId("notice").textContent = message;
  byId("notice").classList.toggle("error", error);
}

function reviewLink(id, pending) {
  const link = node("a", pending ? "Review spending request →" : "Review evidence →");
  link.href = (pending ? "/spend#" : "/private-intake#") + id;
  return link;
}

function explainStop(error) {
  if (error.approval && error.run) {
    announce("Hosted call paused for a spending decision. ");
    byId("notice").append(reviewLink(error.run, true));
  } else announce(error.message, true);
}

function metric(name, value) {
  const item = node("div", undefined, "metric");
  item.append(node("dt", name), node("dd", value));
  return item;
}

function updateTotals(totals) {
  const coverage = totals.attempts + " attempts · " + totals.measured + " metered · " + totals.priced + " priced";
  const pending = totals.validated - totals.accepted - totals.rejected;
  const knownCost = totals.priced === totals.attempts;
  byId("metering").textContent = coverage + " · " + pending + " awaiting outcome";
  const total = totals.input_tokens === null ? null : totals.input_tokens + totals.output_tokens;
  byId("metrics").replaceChildren(
    metric("Requests", number.format(totals.runs)),
    metric(totals.measured === totals.attempts ? "Input + output tokens" : "Metered tokens only", tokens(total)),
    metric(knownCost ? "Estimated inference spend" : "Spend on priced attempts", dollars(totals.cost_nano)),
    metric("Accepted outcomes", number.format(totals.accepted)),
    metric("Cost per accepted result", dollars(knownCost && totals.accepted ? totals.cost_nano / totals.accepted : null)),
  );
}

function renderMix(mix, attempts) {
  const list = byId("mix");
  if (!attempts) {
    list.replaceChildren(node("li", "Deployment usage will appear here.", "empty"));
    return;
  }
  list.replaceChildren(...mix.map((item) => {
    const row = node("li");
    const label = node("div", undefined, "mix-label");
    label.append(node("strong", item.deployment), node("span", item.attempts + " · " + dollars(item.cost_nano)));
    const progress = node("progress");
    progress.max = attempts;
    progress.value = item.attempts;
    progress.setAttribute("aria-label", item.deployment + " share of attempts");
    row.append(label, progress);
    return row;
  }));
}

function attemptRow(attempt) {
  const detail = node("div", undefined, "attempt");
  detail.append(node("strong", (attempt.number === 0 ? "Classifier · " : attempt.number + ". ") + attempt.deployment + " · " + attempt.model));
  const sources = { simulated: "Simulated", provider_reported: "Provider reported", local_cpu: "Local CPU" };
  const amount = attempt.usage_source ? sources[attempt.usage_source] + " · " + tokens(attempt.input_tokens) +
    " in / " + tokens(attempt.output_tokens) + " out" : "Usage unavailable";
  const cached = attempt.cached_input_tokens === null ? "" : " · " + tokens(attempt.cached_input_tokens) + " cached in";
  const latency = attempt.latency_ms === null ? "—" : attempt.latency_ms + " ms";
  detail.append(node("small", reasonLabels[attempt.reason] + " · " + attempt.boundary + " · " +
    (statuses[attempt.status] || attempt.status)));
  detail.append(node("small", amount + cached + " · " + dollars(attempt.cost_nano) + " · " + latency));
  return detail;
}

async function markOutcome(button, run, status) {
  const buttons = Array.from(button.parentElement.querySelectorAll("button"));
  buttons.forEach((item) => { item.disabled = true; });
  try {
    await api("/api/runs/" + run + "/outcome", "PUT", { status });
    announce("Outcome recorded as " + status + ".");
    const inReceipt = byId("receipt").contains(button);
    if (currentReceipt?.run_id === run) {
      currentReceipt.outcome = status;
      renderCard(currentReceipt, false);
    }
    await refresh();
    if (inReceipt) byId("receipt").querySelector("a").focus();
    else document.getElementById("run-" + run)?.querySelector("summary")?.focus();
  } catch (error) {
    announce(error.message, true);
    buttons.forEach((item) => { item.disabled = false; });
  }
}

function renderTrialSpend(trials) {
  const note = byId("trial-spend");
  note.hidden = !trials?.attempts;
  if (note.hidden) return;
  const cost = trials.priced === trials.attempts && trials.cost_nano != null
    ? dollars(trials.cost_nano) + " estimated" : "total cost unknown";
  const link = node("a", "Adaptive routing");
  const id = byId("workflow-filter").value;
  link.href = id ? "/routing?workflow=" + encodeURIComponent(id) : "/routing";
  note.replaceChildren(link, " · " + trials.attempts + " trial attempts · " + cost +
    ". Comparison calls are excluded from the business totals above.");
}

function renderHistory(runs, focusRun) {
  const history = byId("history");
  const expanded = new Set(Array.from(history.querySelectorAll("details[open]"), (item) => item.id));
  if (!runs.length) {
    history.replaceChildren(node("p", "No requests for these filters.", "empty"));
    return;
  }
  history.replaceChildren(...runs.map((run) => {
    const details = node("details");
    details.id = "run-" + run.id;
    details.open = run.id === focusRun || expanded.has(details.id);
    const summary = node("summary");
    const trial = {trial_local: "Local trial", trial_baseline: "Baseline trial"}[run.strategy];
    summary.append(node("strong", run.workflow + (trial ? " · " + trial : "")), node("span", (statuses[run.status] || run.status.replaceAll("_", " ")) +
      (run.outcome ? " · " + run.outcome : "") + " · " + dateFormat.format(new Date(run.created_at))));
    details.append(summary);
    details.append(node("p", (run.strategy === "automatic" ? "Inferred workflow" : "Explicit workflow") + (run.pair_id ? " · benchmark" : "") + " · " + run.data_class + " · " + run.policy_revision + " · " + run.id, "empty"));
    for (const attempt of run.attempts) details.append(attemptRow(attempt));
    if (run.status === "awaiting_approval") details.append(reviewLink(run.id, true), node("br"));
    if (trial && !run.outcome) details.append(node("p", "Review both replies together in the original adaptive routing tab.", "empty"));
    else if (run.status === "validated" && run.outcome === null) details.append(outcomeButtons(run.id, run.workflow));
    details.append(receiptLink(run.id));
    return details;
  }));
}

const pilotModes = {learning: "In review", active: "Expanded local route", paused: "Pilot paused"};

function routingStatus(selected) {
  if (routingLab) return;
  const status = pilotModes[selected?.pilot_mode];
  byId("routing-setup").href = selected?.mode === "openai" ? "/routing?workflow=" + encodeURIComponent(selected.id) : "/routing";
  byId("routing-setup").textContent = status ? "View pilot" : "Configure routing";
  byId("lab-copy").textContent = status
    ? selected.label + " · " + status + " · Current threshold " + selected.threshold.toLocaleString() + " characters."
    : "Compare your approved models and route more work locally when quality and cost targets hold.";
}

function updateRouting(policy) {
  const changes = [];
  for (const item of catalog) {
    const fresh = policy.workflows.find(w => w.id === item.id);
    if (!fresh) continue;
    if (item.pilot_mode === "active" && fresh.pilot_mode === "off") {
      changes.push(item.label + " · Adaptive routing rolled back to " + fresh.threshold + " characters.");
    }
    item.pilot_mode = fresh.pilot_mode;
    item.threshold = fresh.threshold;
  }
  if (changes.length) byId("notice").append(" " + changes.join(" "));
  byId("policy-status").textContent = "Provider · " + policy.revision;
  routingStatus(catalog.find(item => item.id === byId("workflow").value));
}

async function refresh(focusRun) {
  const request = ++refreshing;
  try {
    const query = new URLSearchParams({ mode: byId("mode-filter").value });
    if (byId("workflow-filter").value) query.set("workflow", byId("workflow-filter").value);
    const { body } = await api("/api/dashboard?" + query);
    if (request !== refreshing) return;
    updateTotals(body.totals);
    renderTrialSpend(body.trials);
    renderMix(body.mix, body.totals.attempts);
    renderHistory(body.runs, focusRun);
    const latest = body.runs.find(row => row.id === currentReceipt?.run_id);
    if (latest && latest.outcome !== currentReceipt.outcome) {
      currentReceipt.outcome = latest.outcome;
      renderCard(currentReceipt, false);
    }
    renderComparisons(body.comparisons);
    // A provider failure or rejected result may have restored the previous threshold.
    if (!routingLab && catalog.some(w => w.mode === "openai")) {
      const policy = await api("/api/workflows");
      if (request === refreshing) updateRouting(policy.body);
    }
  } catch (error) {
    if (request === refreshing) announce(error.message, true);
  }
}

let currentPlan, currentReceipt;

function requestBody(workflow, content) {
  const body = { model: workflow, messages: [{ role: "user", content }] };
  const amount = byId("estimate-limit").value.trim();
  if (amount) body.headpond_max_estimate_usd = amount;
  if (currentPlan) body.headpond_policy_revision = currentPlan.revision;
  return body;
}

function resetPreview() {
  currentPlan = null;
  byId("route-plan").hidden = true;
  byId("send").disabled = busy;
}

function renderCard(data, planning) {
  const card = byId(planning ? "route-plan" : "receipt");
  const blocked = ["over_limit", "unpriced"].includes(data.decision);
  const total = planning ? data.estimated_cost_nano : data.cost_nano;
  const header = node("header");
  const mixed = data.mode === "demo" && data.attempts?.some(a => a.usage_source === "provider_reported");
  const mode = mixed ? "Simulated execution + provider classifier" : data.mode === "demo" ? "Simulated" : "Provider";
  header.append(node("h3", (planning ? "Route estimate" : "Run receipt") + " · " + data.workflow),
    node("strong", total === null ? "Cost unknown" : dollars(total)));
  card.replaceChildren(header);
  card.hidden = false;
  card.classList.toggle("blocked", blocked);
  let note;
  if (planning) {
    const state = {
      over_limit: "Over the " + dollars(data.limit_nano) + " limit. Sending blocked.",
      unpriced: "Missing prices. Sending blocked.",
      within_limit: "Within the " + dollars(data.limit_nano) + " limit.",
      no_limit: "No estimate limit.",
    }[data.decision];
    note = state + " About " + tokens(data.estimated_input_tokens) + " input tokens and up to " +
      tokens(data.max_output_tokens) + " output tokens per attempt. Includes any eligible retry.";
  } else {
    const count = data.input_tokens === null ? "Token total unknown" :
      tokens(data.input_tokens + data.output_tokens) + " total tokens";
    note = count + " · " + data.attempts.length + (data.attempts.length === 1 ? " attempt" : " attempts") +
      " · " + (statuses[data.status] || data.status) + " · " + (data.outcome || "Awaiting review");
  }
  card.append(node("p", mode + " · " + note, "decision"));
  for (const item of planning ? data.routes : data.attempts) {
    const row = node("div", undefined, "run-row");
    const left = node("div");
    const description = planning && item.reason === "validation_escalation"
      ? "Only if validation fails" : reasonLabels[item.reason];
    left.append(node("strong", item.model + " · " + item.boundary),
      node("small", description + (planning ? "" : " · " + (statuses[item.status] || item.status))));
    const cost = planning ? item.estimated_cost_nano : item.cost_nano;
    const right = node("div", cost === null ? "Cost unknown" : dollars(cost));
    if (!planning) right.append(node("small", tokens(item.input_tokens) + " in / " + tokens(item.output_tokens) + " out"));
    row.append(left, right);
    card.append(row);
  }
  const foot = node("div", undefined, "run-foot");
  if (planning) {
    foot.append(node("small", "Policy " + data.revision + " · " + data.data_class +
      " · " + (data.strategy === "automatic" ? "Private routes only" : "Explicit workflow") + " · No calls made"));
  } else {
    foot.append(receiptLink(data.run_id));
    if (!data.outcome && data.status === "validated") foot.append(outcomeButtons(data.run_id, data.workflow));
  }
  card.append(foot);
}

function receiptLink(id) {
  const link = node("a", "View JSON receipt ↗", "receipt-link");
  link.href = "/api/runs/" + id + "/receipt";
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}

function outcomeButtons(runId, workflow) {
  const options = node("div", undefined, "outcomes");
  if (routingLab && ["vendor.intake", "vendor.intake.public"].includes(workflow)) {
    options.append(reviewLink(runId, false));
    return options;
  }
  for (const [label, status] of [["Accept outcome", "accepted"], ["Reject outcome", "rejected"]]) {
    const button = node("button", label, "secondary");
    button.type = "button";
    button.addEventListener("click", () => markOutcome(button, runId, status));
    options.append(button);
  }
  return options;
}

async function previewRequest() {
  if (busy || !byId("request-form").reportValidity()) return;
  resetPreview();
  showResult(null);
  setBusy(true);
  try {
    const {body} = await api("/api/preview", "POST", requestBody(byId("workflow").value, byId("prompt").value));
    currentPlan = body;
    renderCard(body, true);
    announce("Estimate ready. No model calls made.");
    byId("route-plan").scrollIntoView({block: "nearest"});
  } catch (error) {
    announce(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function send(workflow, content) {
  return api("/v1/chat/completions", "POST", {
    model: workflow, messages: [{ role: "user", content }],
  });
}

function showResult(body) {
  byId("response-body").textContent = body?.choices[0]?.message?.content || "";
  byId("response").hidden = !body;
  currentReceipt = body?.headpond_receipt;
  byId("receipt").hidden = !currentReceipt;
  if (currentReceipt) renderCard(currentReceipt, false);
}

function setBusy(value) {
  busy = value;
  byId("guide").disabled = value;
  if (value) byId("guide-tip").hidden = true;
  byId("send").disabled = value || ["over_limit", "unpriced"].includes(currentPlan?.decision);
  for (const id of ["workflow", "prompt", "estimate-limit", "preview"]) byId(id).disabled = value;
  byId("planner").inert = value;
  byId("compare").disabled = value || !intake?.cases.length;
  byId("samples").disabled = value || !catalog.some((item) => item.mode === "demo");
}

function fillPrompt() {
  resetPreview();
  showResult(null);
  const selected = catalog.find((item) => item.id === byId("workflow").value);
  const id = byId("workflow").value;
  routingStatus(selected);
  const sample = selected?.sample || catalog.find(item => intake?.sample_id === item.id)?.sample || "";
  byId("prompt").value = sample;
  byId("chat-example").textContent = "Preview this Headpond request with " + id +
    " without running it. Show the route and estimated cost including retries. Wait for my approval.\n\n" +
    "[Your approved request]\n\nAfter reviewing the estimate, send a separate message:\nUse Headpond with " + id +
    ". Use the preview revision and estimate as the limit. Send once and return the full receipt.";
  if (routingLab) {
    byId("chat-help").textContent = "Set HEADPOND_PORT=" + (location.port || "80") +
      " for the installed Headpond helper. Use fictional data. If a quote is pending, open the review link and avoid resubmitting.";
    if (["vendor.intake", "vendor.intake.public"].includes(id)) {
      const access = id.endsWith(".public") ? "public" : "restricted";
      byId("chat-example").textContent = "Use Headpond to run the " + access +
        " routing demo once with its built-in long packet. Return the run ID and the review link. Leave decisions to me.";
    }
  }
  byId("body-example").textContent = JSON.stringify({
    model: id, messages: [{role: "user", content: sample || "[Your approved request]"}],
  }, null, 2);
}

async function runPlayground(event) {
  event.preventDefault();
  if (busy || byId("send").disabled) return;
  const workflow = catalog.find((item) => item.id === byId("workflow").value) || intake;
  let run;
  setBusy(true);
  showResult(null);
  announce(workflow.mode === "demo" ? "Routing request…" : "Sending to a configured provider…");
  try {
    const result = await api("/v1/chat/completions", "POST", requestBody(workflow.id, byId("prompt").value));
    resetPreview();
    run = result.run;
    showResult(result.body);
    announce((result.body.headpond_workflow ? "Inferred " + result.body.headpond_workflow + ". " : "") + "Validated on " + result.body.model + ".");
  } catch (error) {
    resetPreview();
    run = error.run;
    explainStop(error);
  } finally {
    byId("mode-filter").value = workflow.mode;
    if (byId("workflow-filter").value !== workflow.id) byId("workflow-filter").value = "";
    await refresh(run);
    setBusy(false);
  }
}

async function runDemos() {
  if (busy) return;
  setBusy(true);
  showResult(null);
  resetPreview();
  announce("Running demo requests…");
  try {
    let completed = 0;
    const held = [];
    for (const item of catalog.filter((workflow) => workflow.mode === "demo")) {
      const samples = [item.sample];
      if (item.id === "summarize" && item.sample.length < 180) {
        samples.push(item.sample + " " + item.sample);
      }
      for (const sample of samples) {
        try {
          await send(item.id, sample);
          completed += 1;
        } catch (error) {
          if (!error.approval || !error.run) throw error;
          held.push(error.run);
        }
      }
    }
    announce(completed + " demo requests completed." + (held.length ? " " + held.length + " awaiting approval. " : ""));
    if (held.length) byId("notice").append(reviewLink(held[0], true));
  } catch (error) {
    explainStop(error);
  } finally {
    byId("mode-filter").value = "demo";
    byId("workflow-filter").value = "";
    await refresh();
    setBusy(false);
  }
}

function comparisonTable(pair) {
  const box = node("details");
  const left = pair.explicit;
  const right = pair.automatic;
  box.append(node("summary", pair.expected + " · " + dateFormat.format(new Date((left || right).created_at))));
  const table = node("table");
  const head = table.createTHead().insertRow();
  for (const label of ["Measure", "Current routing", "Local intake"]) head.append(node("th", label));
  const body = table.createTBody();
  const rows = [
    ["Workflow", (a) => a.workflow],
    ["Execution deployments", (a) => a.deployments || "—"],
    ["Matches expected workflow", (a) => a.strategy === "explicit" ? "Given label" : a.workflow === pair.expected ? "Yes" : "No"],
    ["Result", (a) => statuses[a.status] || a.status],
    ["Business outcome", (a) => a.outcome || "Unreviewed"],
    ["Total tokens", (a) => tokens(a.tokens)],
    ["Measured dispatch time", (a) => a.dispatch_ms == null ? "—" : number.format(a.dispatch_ms) + " ms"],
    ["Execution cost", (a) => dollars(a.execution_cost_nano)],
    ["Classifier cost", (a) => a.strategy === "explicit" ? "No classifier" : dollars(a.classifier_cost_nano)],
    ["Total inference cost", (a) => dollars(a.cost_nano)],
  ];
  for (const [label, format] of rows) {
    const row = body.insertRow();
    row.append(node("th", label));
    for (const arm of [left, right]) row.append(node("td", arm ? format(arm) : "Incomplete"));
  }
  box.append(table);
  if (left?.status === "validated" && right?.status === "validated" && right.workflow === pair.expected &&
      left.cost_nano !== null && right.cost_nano !== null) {
    const delta = right.cost_nano - left.cost_nano;
    box.append(node("p", delta === 0 ? "Same measured inference cost." :
      "Local intake cost " + dollars(Math.abs(delta)) + (delta > 0 ? " more" : " less") + " on this request."));
  }
  return box;
}

function renderComparisons(pairs) {
  const target = byId("comparisons");
  const opened = new Set(Array.from(target.querySelectorAll("details[open]"), (element) => element.dataset.pair));
  target.replaceChildren(...pairs.map((pair, index) => {
    const row = comparisonTable(pair);
    row.dataset.pair = pair.id;
    row.open = index === 0 || opened.has(pair.id);
    return row;
  }));
  if (!pairs.length) target.append(node("p", "No paired runs for the current activity filters.", "empty"));
}

async function runComparison(event) {
  event.preventDefault();
  if (busy) return;
  setBusy(true);
  const output = byId("pair-output");
  output.hidden = true;
  announce("Running the labeled baseline and local intake on the same request…");
  try {
    const {body} = await api("/api/comparisons", "POST", {workflow: byId("case").value});
    output.replaceChildren();
    let pending;
    for (const [key, label] of [["explicit", "Current response"], ["automatic", "Local intake response"]]) {
      const details = node("details");
      const arm = body.arms[key];
      details.append(node("summary", label));
      if (arm.error === "approval_required" && arm.run_id) {
        pending = arm.run_id;
        details.append(reviewLink(arm.run_id, true));
        details.open = true;
      } else details.append(node("pre", arm.content ?? arm.error));
      output.append(details);
    }
    output.hidden = false;
    byId("mode-filter").value = intake.mode;
    byId("workflow-filter").value = body.expected;
    if (pending) explainStop({approval: true, run: pending});
    else announce("Comparison recorded. Review each response before accepting an outcome.");
    await refresh();
  } catch (error) {
    announce(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function openInvoice(invoice) {
  if (busy) return;
  setBusy(true);
  resetPreview();
  showResult(null);
  try {
    const {run} = await send(invoice.id, invoice.sample);
    byId("mode-filter").value = "demo";
    byId("workflow-filter").value = invoice.id;
    await refresh(run);
    announce("Invoice demo recorded. Review the attempts under Recorded activity.");
    byId("guide-tip").hidden = false;
    byId("guide-tip").scrollIntoView({block: "start"});
  } catch (err) {
    explainStop(err);
  } finally {
    setBusy(false);
  }
}

async function loadLab() {
  // A gateway without the optional lab can still run ordinary workflows.
  try {
    routingLab = (await api("/api/features")).body.adaptive === true;
  } catch { return; }
  byId("routing-link").hidden = routingLab;
  if (!routingLab) return;
  byId("lab-setup").hidden = true;
  byId("lab-tools").hidden = false;
  byId("model-link").textContent = "View simulated models";
  byId("lab-copy").textContent = "Routing lab · Test a local-first rule with simulated models and review the outcome.";
  const invoice = catalog.find(item => item.id === "invoice.extract" && item.mode === "demo");
  if (invoice) {
    byId("guide").hidden = false;
    byId("guide").addEventListener("click", () => openInvoice(invoice));
    for (const id of ["mode-filter", "workflow-filter"]) {
      byId(id).addEventListener("change", () => { byId("guide-tip").hidden = true; });
    }
  }
  async function countPending() {
    if (document.hidden) return;
    const link = byId("approvals");
    try {
      const {body} = await api("/api/spend");
      const count = body.rows.filter(row => row.state === "pending").length;
      link.textContent = "Spending approvals" + (count ? " (" + count + ")" : "");
    } catch { link.textContent = "Spending approvals"; }
  }
  countPending();
  setInterval(countPending, 5000);
}

async function start() {
  try {
    const { body } = await api("/api/workflows");
    catalog = body.workflows;
    intake = body.intake;
    await loadLab();
    byId("policy-status").textContent = (body.demo ? "Demo" : "Local preview") + " · " + body.revision;
    for (const workflow of catalog) {
      byId("workflow").add(new Option(workflow.label + " · " + workflow.data_class, workflow.id));
      byId("workflow-filter").add(new Option(workflow.label, workflow.id));
    }
    if (intake) {
      byId("workflow").add(new Option("Infer workflow locally", intake.id));
      byId("comparison-panel").hidden = false;
      byId("compare-help").textContent = "Run the same configured sample twice, once with its known workflow and once using " +
        intake.classifier + ". Automatic intake stays private. The explicit baseline may use its configured hosted route. Both responses are shown for review.";
      for (const id of intake.cases) byId("case").add(new Option(id, id));
      byId("compare-form").hidden = !intake.cases.length;
      byId("compare-form").addEventListener("submit", runComparison);
    }
    byId("mode-filter").value = body.demo ? "demo" : "openai";
    if (body.estimate_limit_nano != null) {
      byId("server-limit").hidden = false;
      byId("server-limit").textContent = "Gateway estimate limit · " + dollars(body.estimate_limit_nano) + " per request";
    }
    byId("preview").addEventListener("click", previewRequest);
    byId("estimate-limit").addEventListener("keydown", event => {
      if (event.key === "Enter") {
        event.preventDefault();
        previewRequest();
      }
    });
    byId("plan-link").addEventListener("click", () => { byId("planner").open = true; });
    for (const id of ["prompt", "estimate-limit"]) {
      byId(id).addEventListener("input", () => { resetPreview(); showResult(null); announce(""); });
    }
    byId("workflow").addEventListener("change", fillPrompt);
    byId("request-form").addEventListener("submit", runPlayground);
    byId("samples").addEventListener("click", runDemos);
    byId("mode-filter").addEventListener("change", () => refresh());
    byId("workflow-filter").addEventListener("change", () => refresh());
    byId("refresh").addEventListener("click", () => refresh());
    const target = new URLSearchParams(location.search).get("workflow");
    const current = catalog.find(item => item.id === target);
    if (current) {
      byId("workflow").value = current.id;
      byId("workflow-filter").value = current.id;
      byId("mode-filter").value = current.mode;
      if (intake?.cases.includes(current.id)) byId("case").value = current.id;
    }
    fillPrompt();
    setBusy(false);
    announce((current ? current.id + " is active. " : "") + (body.demo
      ? "Execution deployments are simulated. Each classifier attempt identifies its own usage source."
      : "Provider requests may incur charges. Estimated spend uses configured token prices."));
    await refresh();
  } catch (error) {
    announce(error.message, true);
    byId("policy-status").textContent = "Policy unavailable";
  }
}

start();
