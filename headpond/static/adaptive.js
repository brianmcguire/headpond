"use strict";

const controls = [...document.querySelectorAll("[data-action]")];
let token;
let busy = false;

function scores(evidence) {
  const box = $("scores");
  box.replaceChildren();
  if (!evidence) {
    box.append(link("/private-intake#routing-lab", "Check the active routing policy →"));
    return;
  }
  const scale = Math.max(evidence.local.per_nano || 1, evidence.cloud.per_nano || 1);
  for (const [key, label] of [["local", "Local"], ["cloud", "Cloud"]]) {
    const cost = evidence[key];
    const row = element("div", undefined, "score " + key);
    const heading = element("div");
    heading.append(label, element("strong", cost.per_nano == null ? "—" : usd((cost.per_nano / 1e9).toFixed(7))));
    const bar = element("progress");
    bar.max = scale;
    bar.value = cost.per_nano || 0;
    bar.setAttribute("aria-hidden", "true");
    const rate = cost.rate == null ? "" : " · " + cost.rate + "%";
    row.append(heading, bar, element("small", cost.accepted + " of " + cost.n + " accepted" + rate));
    box.append(row);
  }
}

function showTrial(trial, stale) {
  const box = $("trial");
  box.replaceChildren();
  if (!trial) {
    box.append(element("p", "Compare packets with and without Operations signoff. Both simulators must agree on the evidence and preserve the local cost advantage."));
    return;
  }
  if (stale) box.append(element("p", "Review history changed. Run a fresh comparison.", "caption"));
  for (const item of trial.cases) {
    const row = element("div", undefined, item.private.valid && item.hosted.valid ? "result" : "result failed");
    row.append(element("strong", item.case + " · " + item.characters + " characters"));
    for (const [key, label] of [["private", "Local"], ["hosted", "Cloud"]]) {
      const arm = item[key];
      const price = arm.cost == null ? "Unknown" : usd(arm.cost / 1e9);
      row.append(element("div", label + " → " + arm.result + " · " + price));
    }
    box.append(row);
  }
}

function draw(data) {
  const {mode, source, threshold, trial, evidence, dismissed, eligible, events} = data;
  token = data.token;
  const active = mode === "monitor";
  const armed = mode === "armed";
  const watching = mode === "watch";
  const example = source === "example";
  const hold = !eligible || !evidence || evidence.hold || dismissed;
  const rolled = events[0]?.event.startsWith("Automatic rollback");
  const stale = trial && trial.digest !== evidence?.digest;
  const pass = trial?.passed && !stale;
  const savings = evidence && !evidence.hold ?
    Math.round((1 - evidence.local.per_nano / evidence.cloud.per_nano) * 100) : null;

  $("switch").hidden = active || !eligible;
  $("source").textContent = !evidence ? "The current policy stays in effect. Review its routes in Vendor intake." : example
    ? "Example history · Synthetic decisions stay separate from your ledger. Changes apply only to the simulated workflow."
    : active ? "Lab reviews · Headpond monitors the local route for rejected results and changes in cost or acceptance."
    : "Lab reviews · Compare the same signed public packet on both routes. Choose Example history to try the controls immediately.";
  $("mode").textContent = active ? "Monitoring" : rolled ? "Safeguard triggered" : watching ? "Watching reviews" :
    armed ? "One automatic change enabled" : hold ? "Current policy" : "Recommendation";
  $("preview").textContent = data.preview === "private" ? "Local model" : "Cloud estimate";
  $("threshold").textContent = threshold == null ? "No length threshold" :
    "Second route at " + threshold.toLocaleString("en-US") + " characters";
  let headline, reason, next;
  if (active) {
    headline = "Local route active";
    reason = "Local cost per accepted result was " + savings + "% lower in this sample. Restricted data stays private.";
    next = "Run the packet and review its evidence. Reject the local result to see the rule return to 400.";
  } else if (!eligible) {
    headline = "Operator policy in control";
    reason = "Automatic changes require the original public local-first rule at 400 characters.";
    next = "Check the active workflow in Vendor intake before testing a policy change.";
  } else if (rolled) {
    headline = "Previous rule restored";
    reason = "The public cutoff is back at 400 characters. Review the decision history below.";
  } else if (dismissed) {
    headline = "Keeping the current rule";
    reason = "Choose a history source to revisit this decision.";
  } else if (hold) {
    headline = "More evidence needed";
    reason = evidence?.hold || "No comparable reviews available.";
  } else if (trial && !trial.passed && !stale) {
    headline = "Comparison failed";
    reason = "The paired check blocked the change. Review the evidence and costs before trying again.";
  } else {
    headline = "Try local below 1,200 characters";
    reason = savings + "% lower local cost per accepted result in this sample. The cloud spending limit stays in effect.";
  }
  $("decision").textContent = headline;
  $("why").textContent = reason;
  scores(evidence);
  showTrial(trial, stale && !active);
  $("state").textContent = active ? "Rollback protection on" : watching ? "Watching lab reviews" :
    armed ? "Auto once is on" : pass && !hold ? "Ready for review" : "Manual control";
  $("instruction").textContent = next || (watching
    ? "When the lab reviews qualify, Headpond tests both routes and raises the cutoff once if the comparison passes."
    : armed ? "Run the paired check. A pass raises the cutoff to 1,200. A failure disarms the change."
    : dismissed ? "Select a history source above to start over."
    : hold ? "Choose Example history for a guided comparison, or enable one automatic change when lab reviews qualify."
    : "Enable one automatic change before testing or apply a passing comparison manually. A policy change expires pending quotes.");

  const show = {
    ledger: eligible && !active, example: eligible && !active, manual: armed || watching,
    watch: eligible && !watching && !example && !!evidence?.hold,
    arm: !hold && !armed && !active, apply: !hold && pass && !armed && !active,
    dismiss: !hold && !armed && !active, restore: active, probe: active,
    evaluate: !hold && !active, fault: !hold && !active,
  };
  for (const button of controls) {
    const key = button.dataset.action;
    button.hidden = !show[key];
    if (["example", "ledger"].includes(key)) button.setAttribute("aria-pressed", String(key === source));
  }
  $("events").replaceChildren();
  if (!events.length) $("events").append(element("p", "No routing decisions yet."));
  for (const event of events) {
    const row = element("div", undefined, "record");
    row.append(element("time", event.stamp + " UTC"), element("strong", event.event), element("code", event.revision));
    $("events").append(row);
  }
  $("ids").textContent = evidence?.ids.length ? "Run IDs · " + evidence.ids.join(" · ") : "";
}

async function update(action) {
  if (busy) return;
  busy = true;
  notice();
  $("receipt").replaceChildren();
  const buttons = [...controls, $("refresh")];
  buttons.forEach(button => { button.disabled = true; });
  try {
    if (action === "probe") {
      const row = await api("/api/spend/request", {access: "public", fixture: "complex"});
      $("receipt").append("Run " + row.run_id + " · " + row.state + " · ", reviewLink(row));
      action = null;
    }
    draw(await api("/api/adaptive", action ? {action, token} : undefined));
  } catch (error) {
    notice(error.message + " Refresh to see current evidence.", true);
  } finally {
    busy = false;
    buttons.forEach(button => { button.disabled = false; });
  }
}

startLab(async () => {
  draw(await api("/api/adaptive"));
  for (const button of controls) button.addEventListener("click", () => update(button.dataset.action));
  $("refresh").addEventListener("click", () => update());
  window.addEventListener("pageshow", event => { if (event.persisted) update(); });
});
