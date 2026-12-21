"use strict";

let catalog, fixtures, busy = false;

function details(label, data) {
  const box = element("details");
  box.append(element("summary", label), element("pre", JSON.stringify(data, null, 2)));
  return box;
}

function runCard(run) {
  const card = element("article", undefined, "panel");
  card.id = run.id;
  const review = run.review;
  const eligible = review?.evidence_status === "ready_for_human_review";
  const title = run.outcome ? "Outcome " + run.outcome : review ?
    (eligible ? "Ready for human review" : "Needs evidence") : "Run " + statusText(run.status);
  const header = element("div", undefined, "section-top");
  header.append(element("h3", title, eligible && run.outcome !== "rejected" ? "ready" : "gap"),
    element("span", run.workflow, "status"));
  card.append(header, element("p", "Run " + run.id + " · " + run.policy_revision, "caption"));
  if (run.status === "awaiting_approval") card.append(link("/spend#" + run.id, "Review spending request →"));
  if (review) {
    card.append(element("p", "Extraction " + statusText(run.status) + " · Operations signoff " +
      review.operations_signoff + " · " + (run.outcome || "No decision yet")));
    if (review.routing) {
      const route = review.routing;
      card.append(element("p", route.served_deployment + " · " + route.explanation));
      card.append(details("Why this model?", route));
    }
    const evidence = element("details");
    evidence.append(element("summary", "Verified sources · " + review.source_refs.join(", ")));
    const lines = fixtures.complex.split("\n").filter(line =>
      review.source_refs.some(id => line.includes(id + " | ")));
    evidence.append(element("pre", lines.join("\n")));
    card.append(evidence);
    const tasks = element("ul");
    for (const item of review.checklist) tasks.append(element("li", item));
    card.append(tasks, details("Evidence receipt and packet fingerprint", review));
  }
  card.append(details("Attempts, validation, tokens and costs", run.attempts));
  if (review && !run.outcome && run.status === "validated") {
    const actions = element("div", undefined, "actions");
    if (eligible) {
      const label = element("label");
      const check = element("input");
      check.type = "checkbox";
      label.append(check, "I checked the cited sources and Operations signoff.");
      card.append(label);
      const accept = element("button", "Accept outcome", "primary");
      accept.disabled = true;
      check.addEventListener("change", () => { accept.disabled = !check.checked; });
      accept.addEventListener("click", () => {
        if (check.checked) record(run.id, {status: "accepted", evidence_checked: true});
      });
      actions.append(accept);
    } else {
      card.append(element("p", "Acceptance requires a new packet with verified signoff."));
    }
    const reject = element("button", "Reject outcome", "secondary");
    reject.addEventListener("click", () => record(run.id, {status: "rejected"}));
    actions.append(reject);
    card.append(actions);
  }
  return card;
}

async function refresh() {
  const {runs} = await api("/api/vendor/reviews");
  $("runs").replaceChildren(...runs.map(runCard));
  if (!runs.length) $("runs").append(element("p", "Run either packet to begin reviewing the evidence.", "panel"));
}

function focusRun(id) {
  if (!/^[a-f0-9]{32}$/.test(id)) return;
  const card = $(id);
  if (card) {
    history.replaceState(null, "", "#" + id);
    card.scrollIntoView({block: "start"});
  } else {
    notice("That run is outside the recent evidence list. Check the dashboard for the full run ID.");
  }
}

function strategyHelp() {
  const strategy = $("route-strategy").value;
  $("route-threshold").disabled = strategy === "standard" || catalog.read_only;
  $("strategy-help").textContent = {
    "local-first": "Start locally. At or above the threshold, request a cloud estimate. An eligible retry can also require a quote.",
    economy: "Start with the eligible model with the lowest combined input and output rates. At the threshold, use the standard private model.",
    standard: "Send every packet directly to the standard private simulator.",
  }[strategy];
}

function applyCatalog(data) {
  catalog = data;
  const workflow = $("route-workflow").value;
  const active = catalog.workflows.find(item => item.id === workflow);
  $("route-strategy").querySelector('[value="local-first"]').disabled = workflow !== "vendor.intake.public";
  $("route-strategy").value = active.strategy;
  $("route-threshold").value = active.threshold || 400;
  $("route-save").disabled = $("route-strategy").disabled = catalog.read_only;
  $("route-run").disabled = !catalog.simulated;
  strategyHelp();
}

async function preview() {
  const plan = await api("/api/vendor/routing/preview", {
    workflow: $("route-workflow").value, fixture: $("route-fixture").value,
  });
  const box = $("route-plan");
  box.replaceChildren(element("h3", "Selected model · " + plan.selected_model),
    element("p", plan.explanation + " " + plan.fallback),
    element("p", plan.policy_revision + " · " + plan.characters + " characters · Threshold " +
      (plan.complexity_threshold ?? "off") + " · " + statusText(plan.reason), "caption"));
  const table = element("table");
  const head = table.createTHead().insertRow();
  for (const item of ["Model and boundary", "Eligibility", "Input / output per million", "Estimated attempt"]) {
    const cell = element("th", item);
    cell.scope = "col";
    head.append(cell);
  }
  const tbody = table.createTBody();
  for (const item of plan.candidates) {
    const row = tbody.insertRow();
    if (item.status === "selected") row.className = "selected";
    for (const value of [item.model + " · " + item.boundary, item.status,
        usd(item.input_usd_per_million) + " / " + usd(item.output_usd_per_million),
        usd(item.estimated_max_request_usd)]) row.insertCell().textContent = value;
  }
  const wrap = element("div", undefined, "table-scroll");
  wrap.tabIndex = 0;
  wrap.setAttribute("role", "region");
  wrap.setAttribute("aria-label", "Candidate deployments");
  wrap.append(table);
  box.append(wrap, element("p", plan.pricing_notice, "caption"));
}

async function runAction(fn) {
  if (busy) return;
  busy = true;
  notice();
  $("content").inert = true;
  try {
    await fn();
  } catch (err) {
    notice(err.message + " Refresh traces to check the current state.", true);
  } finally {
    $("content").inert = false;
    busy = false;
  }
}

function record(id, decision) {
  return runAction(async () => {
    await api("/api/runs/" + id + "/outcome", decision, "PUT");
    $("message").textContent = "Outcome " + decision.status + " · " + id;
    await refresh();
    focusRun(id);
  });
}

async function runPacket(fixture, access, target) {
  const row = await api("/api/spend/request", {fixture, access});
  const status = $(target);
  if (row.state === "pending") {
    status.replaceChildren("Paused before dispatch. " + usd(row.estimated_usd) + " exceeds " +
      usd(row.threshold_usd) + ". ", reviewLink(row));
  } else {
    status.replaceChildren("Recorded run " + row.run_id + " · ", reviewLink(row));
  }
  await refresh();
  if (row.state !== "pending") focusRun(row.run_id);
}

async function runScenario() {
  const workflow = $("route-workflow").value;
  const data = await api("/api/vendor/routing");
  const active = data.workflows.find(item => item.id === workflow);
  if (active.strategy !== $("route-strategy").value ||
      (active.threshold != null && active.threshold !== Number($("route-threshold").value))) {
    $("route-message").textContent = "Apply the edited rules or refresh the current policy before running.";
    return;
  }
  await runPacket($("route-fixture").value, workflow === "vendor.intake.public" ? "public" : "restricted", "route-message");
}

async function savePolicy() {
  if (!$("route-threshold").reportValidity()) return;
  const data = await api("/api/vendor/routing", {
    workflow: $("route-workflow").value,
    strategy: $("route-strategy").value,
    threshold: $("route-threshold").disabled ? 400 : Number($("route-threshold").value),
  }, "PUT");
  applyCatalog(data);
  $("route-message").textContent = "Routing policy updated. No model was called.";
  await preview();
}

async function reload() {
  applyCatalog(await api("/api/vendor/routing"));
  $("route-message").textContent = "";
  await preview();
  await refresh();
}

startLab(async () => {
  fixtures = await api("/api/vendor/fixtures");
  $("difference").textContent = "Both packets\n" + fixtures["needs-evidence"] +
    "\nOnly the signed packet adds\n+ " + fixtures.ready.split("\n")[2];
  await reload();
  for (const key of ["ready", "needs-evidence"]) {
    $(key).addEventListener("click", () => runAction(() => runPacket(key, "restricted", "message")));
  }
  $("refresh").addEventListener("click", () => runAction(reload));
  $("route-workflow").addEventListener("change", () => runAction(reload));
  $("route-fixture").addEventListener("change", () => runAction(preview));
  $("route-preview").addEventListener("click", () => runAction(preview));
  $("route-strategy").addEventListener("change", strategyHelp);
  $("route-save").addEventListener("click", () => runAction(savePolicy));
  $("route-run").addEventListener("click", () => runAction(runScenario));
  requestAnimationFrame(() => {
    if (location.hash === "#routing-lab") {
      $("routing-lab").open = true;
      $("routing-lab").scrollIntoView({block: "start"});
    } else focusRun(location.hash.slice(1));
  });
});
