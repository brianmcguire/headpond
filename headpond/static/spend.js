"use strict";

const states = {
  pending: "Awaiting approval", approved_once: "Approved once", declined: "Declined",
  automatic: "Within limit", expired: "Expired", policy_changed: "Policy changed",
  dispatch_failed: "Attempt failed",
};
const reasons = {
  input_threshold: "Input threshold met", validation_escalation: "Validation retry",
  workflow_default: "Workflow default",
};
let latest, localRun, submitting = false, generation = 0;

function renderQuote(row, key) {
  const card = $("detail");
  card.replaceChildren();
  if (!key && localRun) {
    card.append(element("span", localRun.workflow, "kicker"), element("h2", "Local run recorded"),
      element("p", "This packet ran on " + localRun.model + " and needed no hosted approval."),
      element("p", "Run " + localRun.run_id, "caption"), reviewLink(localRun));
    return;
  }
  if (!row) {
    card.append(element("span", "Simulated models", "kicker"),
      element("h2", key ? "Quote unavailable" : "No pending spending request"),
      element("p", key ? "This run has no quote in the current session. Choose another recent decision." :
        "Try a public packet to see its estimated cost. If it exceeds the session limit, the hosted attempt waits here for your decision."),
      link("/adaptive", "Test when this packet can stay local →"));
    return;
  }
  const pending = row.state === "pending";
  const header = element("div", undefined, "section-top");
  header.append(element("strong", row.workflow), element("span", states[row.state] || row.state,
    pending ? "status wait" : "status"));
  card.append(header,
    element("h2", pending ? "Approve one hosted call?" : row.dispatched ? "Hosted call recorded" : "No hosted call sent"),
    element("p", row.model + " · Attempt " + row.attempt + " · " + (reasons[row.reason] || statusText(row.reason))));
  const costs = element("dl", undefined, "amounts");
  for (const [label, price] of [["Estimated cost", row.estimated_usd],
      row.dispatched ? ["Recorded cost", row.actual_usd] : ["Automatic limit", row.threshold_usd]]) {
    const group = element("div");
    group.append(element("dt", label), element("dd", usd(price)));
    costs.append(group);
  }
  card.append(costs, element("p", row.input_tokens + " estimated input tokens at " + usd(row.input_rate) +
    " per million and up to " + row.output_cap + " output tokens at " + usd(row.output_rate) + " per million.", "caption"));
  if (pending) {
    const until = new Date(row.expires_at * 1000).toLocaleTimeString();
    card.append(element("p", "The quote exceeds your limit. This attempt is on hold until " + until + "."));
    const actions = element("div", undefined, "actions");
    for (const [label, decision] of [["Approve once", "approve"], ["Decline", "decline"]]) {
      const button = element("button", label, decision === "approve" ? "primary" : "secondary");
      button.addEventListener("click", () => update("decision", {
        run_id: row.run_id, decision, quote_id: row.quote_id,
      }));
      actions.append(button);
    }
    card.append(actions, element("p", "This decision covers only the quoted attempt. A reviewer decides separately whether to accept the work.", "caption"));
  } else {
    card.append(element("p", row.dispatched ? "Limit at dispatch " + usd(row.threshold_usd) + " · " +
      statusText(row.status) + " · " + (row.outcome || "Unreviewed") : "This quote can no longer authorize spending."));
    card.append(row.dispatched && ["vendor.intake", "vendor.intake.public"].includes(row.workflow) ?
      reviewLink(row) : link("/", "Open routing dashboard →"));
  }
  card.append(element("p", "Run " + row.run_id + " · Policy " + row.policy, "caption"),
    element("p", "Request SHA-256 · " + row.request_hash, "caption"));
}

function display(data) {
  latest = data;
  if (!$("cap").dataset.edited) $("cap").value = data.threshold_usd;
  $("rule").textContent = "A hosted quote of " + usd(data.threshold_usd) +
    " or less runs automatically. Higher quotes wait up to " + data.ttl + " seconds for approval.";
  const key = location.hash.slice(1);
  const chosen = localRun && !key ? null : key ? data.rows.find(r => r.run_id === key) :
    data.rows.find(r => r.state === "pending") || data.rows[0];
  // Pin the quote under review so a newly arriving request cannot replace it.
  if (!key && chosen?.state === "pending") window.history.replaceState(null, "", "#" + chosen.run_id);
  renderQuote(chosen, key);
  const history = $("rows");
  history.replaceChildren();
  if (!data.rows.length) history.append(element("p", "No hosted requests in this session."));
  for (const row of data.rows) {
    const line = element("div", undefined, row === chosen ? "record selected" : "record");
    const anchor = link("#" + row.run_id, row.run_id.slice(0, 12) + "…");
    anchor.addEventListener("click", () => $("detail").scrollIntoView({block: "start"}));
    line.append(anchor, element("span", row.workflow), element("strong", states[row.state] || row.state),
      element("span", "Estimate " + usd(row.estimated_usd)),
      element("span", row.dispatched ? "Recorded " + usd(row.actual_usd) : "No dispatch"));
    history.append(line);
  }
}

async function update(action, body, polling = false) {
  if (submitting) return;
  const request = ++generation;
  if (action) {
    submitting = true;
    $("receipt").replaceChildren();
    document.querySelectorAll("button").forEach(button => { button.disabled = true; });
  }
  try {
    let data = await api("/api/spend" + (action ? "/" + action : ""), body);
    if (request !== generation) return;
    if (!polling) notice();
    if (action === "request") {
      localRun = data.state === "local" ? data : null;
      history.replaceState(null, "", localRun ? "/spend" : "#" + data.run_id);
      data = await api("/api/spend");
    } else if (action === "decision") {
      history.replaceState(null, "", "#" + body.run_id);
    } else if (action === "limit") {
      delete $("cap").dataset.edited;
      $("receipt").textContent = "Session limit set to " + usd(data.threshold_usd) + " per hosted attempt.";
    }
    if (action || JSON.stringify(latest) !== JSON.stringify(data)) display(data);
    if (action === "request") $("detail").scrollIntoView({block:"nearest"});
  } catch (error) {
    if (request !== generation) return;
    notice(error.message, true);
    if (action) {
      // A retry can create a second quote. Never reuse the earlier decision.
      try { display(await api("/api/spend")); } catch { $("detail").replaceChildren(); }
    }
  } finally {
    if (action) {
      submitting = false;
      document.querySelectorAll("button").forEach(button => { button.disabled = false; });
      calculate();
    }
  }
}

function calculate() {
  try {
    const remaining = budgetAmount($("budget").value.trim()) - budgetAmount($("spent").value.trim());
    const available = formatAllowance(remaining > 0n ? remaining : 0n);
    const plan = planBudget(available, $("requests").value.trim(), $("retry").value.trim());
    $("left").textContent = usd(available);
    $("allowance").textContent = usd(plan.perRequest);
    $("limit").textContent = usd(plan.perAttempt);
    $("explain").textContent = remaining <= 0n ? "No funds remain. A zero limit pauses all positive-cost hosted calls." :
      "Divide the remaining budget across " + plan.attempts.toLocaleString("en-US") + " hosted attempts and round down.";
    $("use").disabled = submitting;
    return plan;
  } catch (error) {
    for (const id of ["left", "allowance", "limit"]) $(id).textContent = "—";
    $("explain").textContent = error.message;
    $("use").disabled = true;
    return null;
  }
}

startLab(async () => {
  display(await api("/api/spend"));
  $("cap").addEventListener("input", () => { $("cap").dataset.edited = "1"; });
  $("settings").addEventListener("submit", event => {
    event.preventDefault();
    update("limit", {threshold_usd: $("cap").value.trim()});
  });
  $("planner").addEventListener("input", calculate);
  $("planner").addEventListener("submit", event => {
    event.preventDefault();
    const plan = calculate();
    if (plan) update("limit", {threshold_usd: plan.perAttempt});
  });
  calculate();
  $("ask").addEventListener("click", () => update("request", {fixture: "complex", access: "public"}));
  $("local").addEventListener("click", () => update("request", {fixture: "ready", access: "restricted"}));
  $("refresh").addEventListener("click", () => update());
  window.addEventListener("hashchange", () => display(latest));
  setInterval(() => { if (!document.hidden) update(null, null, true); }, 5000);
});
