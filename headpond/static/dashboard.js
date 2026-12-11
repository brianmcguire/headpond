"use strict";

const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat();
const currency = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 9,
});
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const reasonLabels = {
  workflow_default: "Workflow default",
  input_threshold: "Input length met the threshold",
  validation_escalation: "Escalated after validation failed",
};
const statuses = {
  validated: "Validated",
  validation_failed: "Validation failed",
  provider_error: "Provider error",
  running: "Running",
  dispatching: "Dispatching",
  interrupted: "Interrupted",
};
let catalog = [];
let refreshing = 0;
let busy = false;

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
    metric("Input + output tokens", tokens(total)),
    metric(byId("mode-filter").value === "demo" ? "Simulated spend" : "Estimated spend", dollars(totals.cost_nano)),
    metric("Accepted outcomes", number.format(totals.accepted)),
    metric("Spend / accepted so far", dollars(knownCost && totals.accepted ? totals.cost_nano / totals.accepted : null)),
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
  detail.append(node("strong", attempt.number + ". " + attempt.deployment + " · " + attempt.model));
  const amount = attempt.usage_source ? tokens(attempt.input_tokens) + " in / " +
    tokens(attempt.output_tokens) + " out" : "Usage unavailable";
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
    await refresh();
    document.getElementById("run-" + run)?.querySelector("summary")?.focus();
  } catch (error) {
    announce(error.message, true);
    buttons.forEach((item) => { item.disabled = false; });
  }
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
    summary.append(node("strong", run.workflow), node("span", statuses[run.status] +
      (run.outcome ? " · " + run.outcome : "") + " · " + dateFormat.format(new Date(run.created_at))));
    details.append(summary);
    details.append(node("p", run.data_class + " · " + run.policy_revision + " · " + run.id, "empty"));
    for (const attempt of run.attempts) details.append(attemptRow(attempt));
    if (run.status === "validated" && run.outcome === null) {
      const options = node("div", undefined, "outcomes");
      for (const [label, status] of [["Accept outcome", "accepted"], ["Reject outcome", "rejected"]]) {
        const button = node("button", label, "secondary");
        button.type = "button";
        button.addEventListener("click", () => markOutcome(button, run.id, status));
        options.append(button);
      }
      details.append(options);
    }
    return details;
  }));
}

async function refresh(focusRun) {
  const request = ++refreshing;
  try {
    const query = new URLSearchParams({ mode: byId("mode-filter").value });
    if (byId("workflow-filter").value) query.set("workflow", byId("workflow-filter").value);
    const { body } = await api("/api/dashboard?" + query);
    if (request !== refreshing) return;
    updateTotals(body.totals);
    renderMix(body.mix, body.totals.attempts);
    renderHistory(body.runs, focusRun);
  } catch (error) {
    if (request === refreshing) announce(error.message, true);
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
}

function setBusy(value) {
  busy = value;
  byId("send").disabled = value;
  byId("samples").disabled = value || !catalog.some((item) => item.mode === "demo");
}

function fillPrompt() {
  const selected = catalog.find((item) => item.id === byId("workflow").value);
  byId("prompt").value = selected?.sample || "";
}

async function runPlayground(event) {
  event.preventDefault();
  if (busy) return;
  const workflow = catalog.find((item) => item.id === byId("workflow").value);
  let run;
  setBusy(true);
  showResult(null);
  announce(workflow.mode === "demo" ? "Routing request…" : "Sending to a configured provider…");
  try {
    const result = await send(workflow.id, byId("prompt").value);
    run = result.run;
    showResult(result.body);
    announce("Validated on " + result.body.model + ".");
  } catch (error) {
    run = error.run;
    announce(error.message, true);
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
  announce("Running demo requests…");
  try {
    let count = 0;
    for (const item of catalog.filter((workflow) => workflow.mode === "demo")) {
      await send(item.id, item.sample);
      count += 1;
      if (item.id === "summarize") {
        await send(item.id, item.sample + " " + item.sample);
        count += 1;
      }
    }
    announce(count + " demo requests recorded.");
  } catch (error) {
    announce(error.message, true);
  } finally {
    byId("mode-filter").value = "demo";
    byId("workflow-filter").value = "";
    await refresh();
    setBusy(false);
  }
}

async function start() {
  try {
    const { body } = await api("/api/workflows");
    catalog = body.workflows;
    byId("policy-status").textContent = (body.demo ? "Demo" : "Local preview") + " · " + body.revision;
    for (const workflow of catalog) {
      byId("workflow").add(new Option(workflow.label + " · " + workflow.data_class, workflow.id));
      byId("workflow-filter").add(new Option(workflow.label, workflow.id));
    }
    byId("mode-filter").value = body.demo ? "demo" : "openai";
    byId("workflow").addEventListener("change", fillPrompt);
    byId("request-form").addEventListener("submit", runPlayground);
    byId("samples").addEventListener("click", runDemos);
    byId("mode-filter").addEventListener("change", () => refresh());
    byId("workflow-filter").addEventListener("change", () => refresh());
    byId("refresh").addEventListener("click", () => refresh());
    fillPrompt();
    setBusy(false);
    announce(body.demo
      ? "Demo usage and prices are simulated. Activity is stored on this machine."
      : "Provider requests may incur charges. Estimated spend uses configured token prices.");
    await refresh();
  } catch (error) {
    announce(error.message, true);
    byId("policy-status").textContent = "Policy unavailable";
  }
}

start();
