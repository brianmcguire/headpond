"use strict";

// Keep the same precision as the ledger. Count a whole attempt for a partial retry.
function budgetAmount(remaining) {
  if (!/^(?:0|[1-9]\d{0,5})(?:\.\d{1,9})?$/.test(remaining)) {
    throw new Error("Enter the remaining USD amount with up to nine decimal places.");
  }
  const [whole, fraction = ""] = remaining.split(".");
  const funds = BigInt(whole) * 1000000000n + BigInt(fraction.padEnd(9, "0"));
  if (funds > 999999000000000n) throw new Error("Use a remaining budget of $999,999 or less.");
  return funds;
}

function formatAllowance(amount) {
  const decimals = String(amount % 1000000000n).padStart(9, "0").replace(/0{1,7}$/, "");
  return (amount / 1000000000n) + "." + decimals;
}

function planBudget(remaining, volume, retry) {
  const funds = budgetAmount(remaining);
  if (!/^[1-9]\d{0,8}$/.test(volume)) throw new Error("Enter 1 to 999,999,999 remaining requests.");
  if (!/^(?:0|[1-9]\d?|100)$/.test(retry)) throw new Error("Enter a whole retry percentage from 0 to 100.");

  const requests = BigInt(volume);
  const attempts = requests + (requests * BigInt(retry) + 99n) / 100n;
  return { attempts: Number(attempts), perAttempt: formatAllowance(funds / attempts), perRequest: formatAllowance(funds / requests) };
}

function setupPlanner(panel, limit) {
  function add(parent, tag, text) {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    parent.append(el);
    return el;
  }

  add(panel, "p", "Adjust the example values to plan for one extra attempt per retry. The planner does not reserve funds or enforce a shared budget.");
  const fields = add(panel, "div");
  fields.className = "plan-fields";
  const inputs = [
    ["Remaining budget (USD)", "50.00", "decimal"],
    ["Remaining requests", "1000", "numeric"],
    ["Requests needing a retry (%)", "10", "numeric"],
  ].map(([name, value, mode]) => {
    const label = add(fields, "label", name);
    const input = add(label, "input");
    input.value = value;
    input.inputMode = mode;
    input.autocomplete = "off";
    return input;
  });

  const output = add(panel, "div");
  output.setAttribute("role", "status");
  output.setAttribute("aria-atomic", "true");
  const totals = add(output, "dl");
  const amounts = ["Planned attempts", "USD per attempt", "USD per request"].map(label => {
    const metric = add(totals, "div");
    add(metric, "dt", label);
    return add(metric, "dd");
  });
  const hint = add(output, "p");
  const apply = add(panel, "button", "Use per-request amount");
  apply.className = "secondary";
  apply.type = "button";

  function calculate() {
    try {
      const plan = planBudget(...inputs.map(input => input.value.trim()));
      amounts[0].textContent = plan.attempts.toLocaleString("en-US");
      amounts[1].textContent = "$" + plan.perAttempt;
      amounts[2].textContent = "$" + plan.perRequest;
      hint.textContent = "The request allowance includes retries. Applying it fills the estimate limit for one request.";
      hint.classList.remove("plan-error");
      apply.disabled = false;
      return plan;
    } catch (error) {
      amounts.forEach(amount => { amount.textContent = "—"; });
      hint.textContent = error.message;
      hint.classList.add("plan-error");
      apply.disabled = true;
    }
  }
  fields.addEventListener("input", calculate);
  apply.addEventListener("click", () => {
    const plan = calculate();
    if (!plan) return;
    const section = limit.closest("details");
    if (section) section.open = true;
    limit.value = plan.perRequest;
    limit.dispatchEvent(new Event("input", {bubbles: true}));
    limit.focus();
  });
  calculate();
}

if (typeof document !== "undefined") {
  const field = document.getElementById("estimate-limit");
  if (field) setupPlanner(document.getElementById("planner"), field);
} else if (typeof module !== "undefined") {
  module.exports = { planBudget };
}
