"use strict";

const $ = id => document.getElementById(id);
const labels = {local: "Local candidate", baseline: "Baseline"};
const currency = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", maximumFractionDigits: 9,
});
const money = nano => nano == null ? "Unknown" : currency.format(nano / 1e9);
const pct = n => n == null ? "—" : n.toLocaleString(undefined, {maximumFractionDigits: 2}) + "%";
const query = id => "?workflow=" + encodeURIComponent(id);
let token = "", catalog, job, previewText, pair, busy = false;

function node(tag, text, style) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (style) el.className = style;
  return el;
}

function notice(text, error = false) {
  const line = $("notice");
  line.hidden = !text;
  line.textContent = text;
  line.classList.toggle("error", error);
  if (text && line.getBoundingClientRect().top < 0) line.scrollIntoView({block: "nearest"});
}

async function run(action, progress = "") {
  if (busy) return;
  busy = $("workspace").inert = $("unlock").inert = true;
  notice(progress);
  try {
    await action();
  } catch (error) {
    notice(error.message, true);
  } finally {
    busy = $("workspace").inert = $("unlock").inert = false;
  }
}

async function request(path, body) {
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method: body ? "POST" : "GET", cache: "no-store", redirect: "error",
    headers, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 401) token = "";
    throw new Error(data.error?.message || "Could not contact the gateway. Reload to check the current policy.");
  }
  return data;
}

function post(action, fields = {}) {
  return request("/api/routing/" + action, {
    seed: catalog.seed, revision: catalog.revision, workflow: job.id, ...fields,
  });
}

function resetInput() {
  previewText = null;
  $("send-consent").checked = false;
  $("compare").hidden = true;
  const length = Array.from($("text").value).length;
  $("length").textContent = length.toLocaleString() + " characters";
  $("text").setCustomValidity(!length || (length >= job.base && length < job.target) ? "" :
    "Use " + job.base + " to " + (job.target - 1) + " characters.");
}

function changeCopy() {
  $("enable-consent").checked = false;
  const base = job.threshold;
  const end = $("target").valueAsNumber;
  $("change-copy").textContent = $("target").checkValidity() ?
    "Authorize one automatic change to " + job.id + ". Requests of " + base + " to " + (end - 1) +
      " characters will start on " + job.routes[0].deployment + " if the pilot passes. The configured validation retry still applies." :
    "Choose a higher threshold to define the requests that could move.";
}

function setupForm() {
  $("enable").reset();
  $("target").min = job.threshold + 1;
  $("target").value = Math.min(32000, job.threshold * 2);
  $("min-pairs").value = job.min_pairs || 10;
  $("min-acceptance").value = job.min_acceptance || 90;
  $("min-savings").value = job.min_savings || 10;
  $("limit").value = job.max_estimate_usd || "";
  changeCopy();
}

function scores() {
  const stats = job.stats;
  const previous = job.mode === "off";
  $("score-title").textContent = previous ? "Previous pilot · Cost per accepted result" : "Cost per accepted result";
  $("meter").hidden = previous;
  $("meter").max = job.min_pairs;
  $("meter").value = Math.min(stats.pairs, job.min_pairs);
  $("progress").textContent = stats.pairs + (stats.pairs === 1 ? " pair" : " pairs") + " reviewed" +
    (previous ? " · A new pilot starts with fresh evidence." : " · " + job.min_pairs + " required");
  $("metrics").replaceChildren();
  for (const side of ["local", "baseline"]) {
    const row = stats[side];
    const metric = node("div", null, "score");
    const upper = node("div");
    upper.append(node("span", labels[side]), node("strong", row.per_nano == null ? "—" : money(row.per_nano)));
    metric.append(upper, node("small", row.accepted + " accepted · " + pct(row.rate) +
      (row.total_nano == null ? "" : " · " + money(row.total_nano) + " spent")));
    $("metrics").append(metric);
  }
  const saving = stats.savings;
  $("savings").textContent = saving == null ? "Waiting for comparable results" :
    saving === 0 ? "Equal cost per accepted result" :
    "Local cost is " + pct(Math.abs(saving)) + (saving > 0 ? " lower" : " higher") + (previous ? " in the previous pilot." : " in this pilot.");
}

function draw() {
  const {mode, routes} = job;
  const active = mode === "active";
  const off = mode === "off";
  const learning = mode === "learning";
  $("workflow").value = job.id;
  $("edit").textContent = off ? "Edit workflow" : "View workflow";
  $("configure").href = $("edit").href = "/designer" + query(job.id) + "&routing";
  $("traffic").href = "/" + query(job.id);
  $("history-panel").hidden = !job.history.length;
  $("events").replaceChildren(...job.history.map(item => {
    const row = node("div", null, "record");
    row.append(node("time", item.created_at + " UTC"), node("span", item.event));
    return row;
  }));
  $("problem").hidden = !job.problem;
  $("problem-text").textContent = job.problem || "";
  $("rule").hidden = $("details").hidden = !!job.problem && off;
  if ($("details").hidden) return;

  $("mode").textContent = {off: "Off", learning: "Pilot running", active: "Live · Monitoring", paused: "Paused"}[mode];
  $("headline").textContent = active ? "Local threshold raised from " + job.base + " to " + job.target + " characters" :
    mode === "paused" ? "Automatic changes paused" : learning ?
      "Testing a move from " + job.base + " to " + job.target + " characters" :
      "Choose when more work stays local";
  $("reason").textContent = job.reason || "The published policy determines the model for every request.";
  if (learning && job.pending && !pair && job.reason !== "Comparison running.") {
    $("reason").textContent = "A comparison needs review. Finish it in the original tab. If you lost the replies, stop this pilot and start again.";
  }
  $("threshold").textContent = job.threshold.toLocaleString() + " characters";
  $("classification").textContent = job.data_class === "restricted" ? "Restricted · private only" :
    routes[1].boundary === "hosted" ? "General · private and hosted" : "General · private only";
  for (const [i, role] of ["local", "baseline"].entries()) {
    const route = routes[i];
    $(role + "-id").textContent = route.deployment;
    $(role + "-model").textContent = route.model + " · " + route.boundary;
  }
  $("enable").hidden = !off;
  $("control").hidden = off;
  $("results").hidden = off && !job.stats.pairs;
  if (!$("results").hidden) scores();
  $("testing").hidden = !learning || job.pending || !!pair;
  $("stop").textContent = active ? "Roll back" : "Stop pilot";
  if (off) return setupForm();

  $("rules").textContent = "Targets · " + job.min_acceptance + "% local acceptance · " +
    job.min_savings + "% lower cost · $" + job.max_estimate_usd + " estimate limit per pair";
  $("instructions").textContent = "Enter " + job.base + " to " + (job.target - 1) +
    " characters. Previewing makes no model calls. Use a different input for each comparison.";
}

function render(data, id = job?.id || new URLSearchParams(location.search).get("workflow")) {
  catalog = data;
  job = catalog.workflows.find(w => w.id === id) || catalog.workflows.find(w => w.mode !== "off") ||
    catalog.workflows.find(w => !w.problem) || catalog.workflows[0];
  history.replaceState(null, "", "/routing" + query(job.id));
  $("workflow").replaceChildren(...catalog.workflows.map(w => new Option(
    w.label + " · " + w.id + " · " + (w.problem ? "Needs setup" : w.mode), w.id)));
  $("revision").textContent = "Policy · " + catalog.revision;
  $("entry").hidden = true;
  $("workspace").hidden = false;
  pair = null;
  $("review").hidden = true;
  $("outputs").replaceChildren();
  $("original").textContent = $("text").value = "";
  $("workflow").disabled = $("refresh").disabled = false;
  resetInput();
  draw();
  notice("");
}

function showEstimate(plan) {
  const box = $("estimate");
  box.replaceChildren(node("h3", "Estimated cost · " + plan.characters + " characters"));
  for (const role of ["local", "baseline"]) {
    const route = plan[role].routes[0];
    box.append(node("p", route.deployment + " · " + route.boundary + " · " + money(route.estimated_cost_nano)));
  }
  box.append(node("strong", money(plan.estimated_cost_nano) + " combined · $" + job.max_estimate_usd + " limit"));
  $("send-copy").textContent = "Send this text once to each real model above. Both calls may incur charges. " +
    (job.routes[1].boundary === "hosted" ? "I authorize the hosted provider to receive this input." :
      "I confirm both private deployments can process this input.");
  $("compare").hidden = false;
  $("compare").scrollIntoView({block: "nearest"});
}

function reviewField(role, answer) {
  const side = node("fieldset");
  const receipt = answer.receipt;
  side.append(node("legend", labels[role] + " · " + job.routes[role === "local" ? 0 : 1].deployment),
    node("small", money(receipt.cost_nano) + " · " + (receipt.input_tokens == null ? "Missing usage" :
      receipt.input_tokens + " in / " + receipt.output_tokens + " out")),
    node("pre", answer.content ?? (answer.error || receipt.status).replaceAll("_", " ")),
    node("small", "Run " + answer.run_id));
  const choices = node("div", null, "actions");
  for (const [value, name] of [["accepted", "Accept"], ["rejected", "Reject"]]) {
    const label = node("label");
    const radio = node("input");
    radio.type = "radio";
    radio.name = role;
    radio.required = true;
    radio.value = value;
    label.append(radio, name);
    choices.append(label);
  }
  side.append(choices);
  return side;
}

function showAnswers(result) {
  pair = result.pair_id;
  $("original").textContent = $("text").value;
  $("text").value = "";
  resetInput();
  $("testing").hidden = true;
  $("workflow").disabled = true;
  $("outputs").replaceChildren(...["local", "baseline"].map(role => reviewField(role, result[role])));
  $("review-note").textContent = "Both responses passed the workflow check. Saving can change live routing if all targets are met.";
  $("review").hidden = false;
  $("review").scrollIntoView({block: "nearest"});
}

$("unlock").onsubmit = e => {
  e.preventDefault();
  token = $("token").value;
  $("token").value = "";
  run(async () => render(await request("/api/routing")), "Checking access…");
};
$("lock").onclick = () => {
  if (pair && !confirm("Locking clears the displayed answers. Losing a review can require restarting the pilot. Continue?")) return;
  token = "";
  pair = null;
  location.reload();
};
$("workflow").onchange = () => render(catalog, $("workflow").value);
$("refresh").onclick = () => run(async () => {
  const fresh = await request("/api/routing");
  // An unrelated workflow edit may invalidate the revision while replies are on screen.
  if (pair && fresh.workflows.find(w => w.id === job.id)?.pending) {
    catalog.revision = fresh.revision;
    $("revision").textContent = "Policy · " + catalog.revision;
    notice("Policy refreshed. You can save the pending review.");
  } else render(fresh);
}, "Refreshing…");
$("enable").oninput = e => { if (e.target !== $("enable-consent")) changeCopy(); };
$("enable").onsubmit = e => {
  e.preventDefault();
  run(async () => {
    render(await post("enable", {
      target: $("target").valueAsNumber, min_pairs: $("min-pairs").valueAsNumber,
      min_acceptance: $("min-acceptance").valueAsNumber, min_savings: $("min-savings").valueAsNumber,
      max_estimate_usd: $("limit").value.trim(), enabled: true,
    }));
    notice("Pilot enabled. Preview a sample before making any model calls.");
  });
};
$("text").oninput = resetInput;
$("preview").onsubmit = e => {
  e.preventDefault();
  run(async () => {
    resetInput();
    const text = $("text").value;
    const plan = await post("preview", {text});
    previewText = text;
    showEstimate(plan);
  });
};
$("compare").onsubmit = e => {
  e.preventDefault();
  run(async () => {
    const text = previewText;
    resetInput();
    if (!text || text !== $("text").value) throw new Error("Preview the current input again before sending.");
    const result = await post("compare", {text, confirm: true});
    notice("");
    catalog.revision = result.revision;
    if (result.paused) {
      render(await request("/api/routing"));
      notice("The pilot paused. Check recent runs for a provider error, failed validation or missing usage.", true);
      return;
    }
    showAnswers(result);
  }, "Comparing both models. Wait for the results before navigating.").then(() => {
    if (pair) $("review-title").focus({preventScroll: true});
  });
};
$("review").onsubmit = e => {
  e.preventDefault();
  const form = new FormData(e.currentTarget);
  run(async () => {
    render(await post("review", {pair_id: pair, local: form.get("local"), baseline: form.get("baseline")}));
    notice(job.mode === "active" ? "All targets met. The new rule applies to this workflow." : "Both reviews saved.");
  });
};
$("stop").onclick = () => {
  const active = job.mode === "active";
  const prompt = active ? "Restore the " + job.base + "-character threshold for " + job.id + "?" :
    "Stop the pilot for " + job.id + "? A new pilot starts with fresh comparisons. Previous calls still count toward spend.";
  if (confirm(prompt)) run(async () => {
    render(await post(active ? "rollback" : "stop"));
    notice(active ? "The previous threshold is restored." : "Pilot stopped.");
  });
};
// Browser history must not restore an unlocked operator page or one-time replies.
window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });
window.addEventListener("pagehide", () => {
  token = "";
  pair = previewText = null;
  $("workspace").hidden = true;
  $("text").value = $("token").value = $("original").textContent = "";
  $("outputs").replaceChildren();
});
window.addEventListener("beforeunload", e => {
  if (pair || busy) {
    e.preventDefault();
    e.returnValue = true;
  }
});
run(async () => {
  if ((await request("/api/features")).adaptive) {
    $("simulator").hidden = false;
  } else {
    const {mode} = await request("/api/model-access");
    if (mode === "disabled") throw new Error("The gateway operator has disabled editing.");
    $("entry").hidden = $(mode).hidden = false;
  }
  notice("");
});
