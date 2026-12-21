"use strict";

const $ = id => document.getElementById(id);
const form = $("workflow-editor");
const panels = [...form.querySelectorAll("section")];
const steps = [...$("map").querySelectorAll("button")];
const access = {restricted: ["private"], private: ["private"], both: ["private", "hosted"], hosted: ["hosted"]};
const checks = {
  nonempty: "Require a complete, nonempty response. This check cannot verify factual accuracy.",
  ticket: "Require JSON with category incident, request or other and priority low, medium or high.",
  invoice: "Require a JSON invoice ID, subtotal, tax and total. The subtotal plus tax must equal the total.",
  vendor_intake: "Source IDs and Operations signoff must match the supplied packet. This check is required for vendor intake.",
};
let catalog, selected, step, credential = "", dirty = false, pending = false, previewed = null;
let customID = false;

function element(tag, text) {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}

function error(message = "") {
  $("error").hidden = !message;
  $("error").textContent = message;
  if (message) $("error").scrollIntoView({block: "nearest"});
}

async function request(path = "", data) {
  const headers = {};
  if (credential) headers.Authorization = "Bearer " + credential;
  if (data) headers["Content-Type"] = "application/json";
  const response = await fetch("/api/designer" + path, {
    headers, method: data ? "POST" : "GET", body: JSON.stringify(data), cache: "no-store",
  });
  const body = await response.json();
  if (!response.ok) {
    if (response.status === 401) $("unlock").hidden = false;
    throw new Error(body.error.message);
  }
  return body;
}

function changed(value) {
  dirty = value;
  previewed = null;
  $("state").textContent = dirty ? "Unpublished changes" : selected ? "Published" : "New draft";
  $("state").classList.toggle("draft", dirty || !selected);
}

function discard() {
  return !dirty || confirm("Discard the unpublished changes to this workflow?");
}

function options(id, list, value) {
  $(id).replaceChildren(...list.map(([key, text]) => new Option(text, key)));
  if (list.some(([key]) => key === value)) $(id).value = value;
}

function routes(first = $("primary").value, second = $("secondary").value) {
  const allowed = access[$("access").value];
  const choices = Object.entries(catalog.deployments).filter(([, d]) => allowed.includes(d.boundary));
  const format = ([id, d]) => [id, id + " · " + d.boundary];
  options("primary", [["", "Choose a deployment"], ...choices.map(format)], first);
  const primary = catalog.deployments[$("primary").value];
  options("secondary", [["", "None"], ...choices.filter(([id, d]) =>
    id !== $("primary").value && d.adapter === primary?.adapter).map(format)], second);
  $("auto").disabled = $("validator").value === "vendor_intake" || !allowed.includes("private");
  if ($("auto").disabled) $("auto").checked = false;
}

function summarize() {
  const auto = $("auto").checked;
  const alt = $("secondary").value;
  const classifier = catalog.intake.classifier_deployment;
  const switching = auto && catalog.deployments[$("primary").value]?.adapter === "openai" &&
    Object.keys(catalog.intake.examples).some(id => id !== selected &&
      catalog.deployments[catalog.workflows[id].routes[0]].adapter === "demo");
  $("switch-box").hidden = !switching;
  if (!switching) $("switch-intake").checked = false;
  $("matching").hidden = !auto;
  $("tuning").hidden = !!classifier;
  $("threshold-box").hidden = !alt;
  $("task-summary").textContent = $("label").value.trim() || "Name your workflow";
  $("intake-summary").textContent = auto ? "Workflow ID or local match" : "Workflow ID only";
  $("intake-help").textContent = $("validator").value === "vendor_intake" ? "Vendor intake requires an explicit workflow ID." :
    $("auto").disabled ? "Hosted-only workflows require an explicit ID." :
    auto ? "headpond.auto uses " + (classifier || "local example matching") + " and only private routes." :
      "Use the workflow ID in your application or ask OpenClaw for it by name.";
  $("route-summary").textContent = $("primary").value || "Choose a deployment";
  $("alternate").textContent = !alt ? "" : ($("threshold").value ?
    "≥ " + $("threshold").value + " chars or retry" : "Retry") + " → " + alt;
  $("checks-summary").textContent = ($("cap").value || "—") + " tokens · " + $("validator").selectedOptions[0].text;
  $("validation-help").textContent = checks[$("validator").value];
  for (const key of ["primary", "secondary"]) {
    const d = catalog.deployments[$(key).value];
    $(key + "-rate").textContent = d ? d.model + " · " + (d.adapter === "demo" ? "Simulated" : "Provider") +
      " · Input " + (d.input_usd_per_million == null ? "unknown" : "$" + d.input_usd_per_million) +
      " · Output " + (d.output_usd_per_million == null ? "unknown" : "$" + d.output_usd_per_million) : "";
  }
  $("routing-help").textContent = auto ?
    "Automatic intake skips hosted routes. A length threshold needs two eligible routes." :
    "Only a failed response check can trigger a retry. A provider error ends the run.";
}

function show(index, focus = true) {
  step = index;
  panels.forEach((panel, i) => {
    panel.hidden = i !== step;
    if (step === i) steps[i].setAttribute("aria-current", "step");
    else steps[i].removeAttribute("aria-current");
  });
  $("back").hidden = !step;
  $("review").hidden = step >= 3;
  $("next").textContent = step === 4 ? "Publish workflow" : step === 3 ? "Preview route" : "Continue →";
  $("next").disabled = step === 4 && !previewed;
  if (focus) panels[step].querySelector("h2").focus();
}

function load(id, clone = false) {
  selected = clone ? "" : id;
  const pilot = selected && catalog.routing_pilots?.[selected];
  $("routing-link").href = $("routing-edit").href = selected ? "/routing?workflow=" + encodeURIComponent(selected) : "/routing";
  error();
  const item = catalog.workflows[id];
  const intake = catalog.intake;
  $("catalog").value = selected;
  const vendor = item?.validator === "vendor_intake";
  $("copy").disabled = !selected || vendor;
  $("label").value = (item?.label || "") + (clone ? " copy" : "");
  $("alias").readOnly = !!selected;
  $("alias").value = selected;
  customID = !!selected;
  $("sample").value = item?.sample || "";
  const restricted = selected && catalog.restricted.includes(selected);
  for (const option of $("access").options) option.disabled = restricted && option.value !== "restricted";
  $("access").title = restricted ? "The host policy requires private handling for this workflow." : "";
  $("access").value = !item || item.data_class === "restricted" ? "restricted" :
    item.allowed_boundaries.length > 1 ? "both" : item.allowed_boundaries[0];
  const included = !clone && Object.hasOwn(intake.examples, id);
  $("auto").checked = included;
  $("switch-intake").checked = false;
  $("examples").value = included ? intake.examples[id].join("\n") : "";
  $("comparison").value = included && Object.hasOwn(intake.comparison_cases || {}, id) ? intake.comparison_cases[id] : "";
  $("minimum").value = intake.min_similarity ?? 0.23;
  $("margin").value = intake.min_margin ?? 0.06;
  $("threshold").value = item?.complexity_characters ?? "";
  $("cap").value = item?.max_output_tokens ?? 256;
  $("validator").querySelector('[value="vendor_intake"]')?.remove();
  if (vendor) $("validator").add(new Option("Vendor evidence and signoff", "vendor_intake"));
  $("validator").disabled = vendor;
  $("validator").value = item?.validator || "nonempty";
  routes(item?.routes[0] || "", item?.routes[1] || "");
  summarize();
  changed(clone);
  if (pilot) $("state").textContent = "Adaptive routing · " + pilot.mode + ". Stop or roll back before editing.";
  show(0, false);
}

function draft() {
  const alt = $("secondary").value;
  const workflow = {
    label: $("label").value.trim(), sample: $("sample").value,
    data_class: $("access").value === "restricted" ? "restricted" : "general",
    allowed_boundaries: access[$("access").value],
    routes: [$("primary").value, alt].filter(Boolean),
    max_output_tokens: Number($("cap").value), validator: $("validator").value,
  };
  if (alt && $("threshold").value) workflow.complexity_characters = Number($("threshold").value);
  return {
    revision: catalog.revision, seed: catalog.seed, id: $("alias").value, create: !selected, workflow,
    switch_intake: $("switch-intake").checked,
    examples: $("auto").checked ? $("examples").value.split("\n").map(t => t.trim()).filter(Boolean) : [],
    comparison: $("auto").checked ? $("comparison").value : "",
    minimum: Number($("minimum").value), margin: Number($("margin").value),
  };
}

function validate(index) {
  const data = draft();
  $("switch-intake").required = !$("switch-box").hidden;
  const field = $("alias");
  field.setCustomValidity(data.id === "headpond.auto" ? "This ID is reserved." :
    data.create && Object.hasOwn(catalog.workflows, data.id) ? "Choose an unused workflow ID." : "");
  $("examples").setCustomValidity($("auto").checked && !data.examples.length ? "Add an example for automatic intake." : "");
  $("primary").setCustomValidity($("auto").checked && data.workflow.routes.length &&
    !data.workflow.routes.some(id => catalog.deployments[id].boundary === "private") ?
      "Select a private route or turn off automatic intake." : "");
  for (const control of panels[index].querySelectorAll("input,textarea,select")) {
    if (control.closest("[hidden]:not(section)") || control.checkValidity()) continue;
    show(index);
    if (control.closest("details")) control.closest("details").open = true;
    control.reportValidity();
    return false;
  }
  return true;
}

function drawPreview(data, result) {
  $("plan").replaceChildren();
  function card(title, text, warning = false) {
    const box = document.createElement("article");
    box.classList.toggle("warning", warning);
    box.append(element("h3", title), element("p", text));
    $("plan").append(box);
  }
  const w = data.workflow;
  card(w.label + " · " + data.id, w.data_class + " · " + w.allowed_boundaries.join(" + ") +
    " · " + result.characters + " sample characters · " + w.max_output_tokens + " max tokens · " +
    $("validator").selectedOptions[0].text);
  for (const [key, title] of [["explicit", "By workflow ID"], ["automatic", "Automatic intake"]]) {
    const plan = result[key];
    if (!plan) continue;
    if (plan === "abstained") card(title, "No clear match. This sample would return HTTP 422. Try more distinctive examples.", true);
    else if (plan === "classifier_required") card(title, "Matching requires your local model. Test after publishing.", true);
    else {
      const [first, retry] = plan.routes;
      const reason = {input_threshold: "Length threshold met", private_intake: "Private routes only", workflow_default: "Default route"};
      card(title + " · " + plan.workflow, reason[first.reason] + " → " + first.deployment + " (" + first.model + "). " +
        (retry ? "If validation fails, retry on " + retry.deployment + "." : "No retry.") +
        (plan.workflow !== data.id ? " This sample matches another workflow." : ""), plan.workflow !== data.id);
    }
  }
  if (data.switch_intake) card("Automatic intake will change", "Simulated workflows will remain available by ID only.", true);
  if (data.examples.length && !catalog.intake.classifier_deployment &&
      (data.minimum !== (catalog.intake.min_similarity ?? .23) || data.margin !== (catalog.intake.min_margin ?? .06))) {
    card("Shared intake change", "All automatic workflows will use minimum " + data.minimum + " and lead " + data.margin + ".", true);
  }
}

async function run(action) {
  if (pending) return;
  pending = true;
  error();
  $("editor").inert = true;
  try { await action(); }
  catch (e) { error(e.message); }
  finally { pending = false; $("editor").inert = false; }
}

function navigate(index) {
  error();
  if (index !== 4) return show(index);
  for (let i = 0; i < 4; i++) if (!validate(i)) return;
  const data = draft();
  previewed = null;
  run(async () => {
    const result = await request("/preview", data);
    drawPreview(data, result);
    previewed = data;
    show(4, false);
  }).then(() => { if (previewed) panels[4].querySelector("h2").focus(); });
}

function historyDialog() {
  $("rows").replaceChildren();
  for (const row of [...catalog.history, {revision: catalog.original, change: "Original host policy"}]) {
    const el = document.createElement("div");
    const name = element("span", row.change);
    name.append(element("small", row.revision + (row.created_at ? " · " + row.created_at + " UTC" : "")));
    const current = row.revision === catalog.revision;
    const button = element("button", current ? "Active" : "Restore");
    button.disabled = current;
    button.onclick = () => {
      if (!confirm("Restore all workflows from " + row.revision + "? Unpublished edits will be discarded.")) return;
      $("versions").close();
      run(async () => {
        await request("/restore", {revision: catalog.revision, seed: catalog.seed, restore: row.revision});
        changed(false);
        location.assign("/");
      });
    };
    el.append(name, button);
    $("rows").append(el);
  }
  $("versions").showModal();
}

form.oninput = event => {
  if (event.target === $("alias")) customID = !!$("alias").value;
  if (event.target === $("label") && !customID) {
    $("alias").value = $("label").value.toLowerCase().replace(/[^a-z0-9]+/g, ".").slice(0, 80).replace(/^\.|\.$/g, "");
  }
  if (event.target === $("access") || event.target === $("primary")) routes();
  if (event.target === $("auto") && $("auto").checked && !$("examples").value) {
    $("examples").value = $("sample").value.split("\n")[0];
  }
  changed(true);
  summarize();
};
form.onsubmit = event => {
  event.preventDefault();
  if (step < 4) {
    if (validate(step)) navigate(step + 1);
  } else if (previewed) {
    run(async () => {
      await request("/publish", previewed);
      changed(false);
      location.assign("/?workflow=" + encodeURIComponent($("alias").value));
    });
  }
};
$("catalog").onchange = () => { if (discard()) load($("catalog").value); else $("catalog").value = selected; };
$("create").onclick = () => { if (discard()) { load(""); $("label").focus(); } };
$("copy").onclick = () => { if (discard()) { load(selected, true); $("alias").focus(); } };
$("back").onclick = () => navigate(step - 1);
$("review").onclick = () => navigate(4);
$("history").onclick = historyDialog;
steps.forEach((button, i) => button.onclick = () => navigate(i));
window.addEventListener("beforeunload", e => { if (dirty) { e.preventDefault(); e.returnValue = true; } });

async function init() {
  catalog = await request();
  $("unlock").hidden = true;
  $("revision").textContent = "Policy · " + catalog.revision;
  options("catalog", [["", "New workflow"], ...Object.entries(catalog.workflows).map(([id, w]) =>
    [id, w.label + " · " + id])], "");
  $("toolbar").hidden = $("editor").hidden = false;
  const params = new URLSearchParams(location.search);
  const requested = params.get("workflow");
  const current = requested && Object.hasOwn(catalog.workflows, requested) ? requested : Object.keys(catalog.workflows)[0];
  load(params.has("new") ? "" : current);
  if (selected && params.has("routing")) show(2, false);
  const model = params.get("model");
  if (!selected && model && Object.hasOwn(catalog.deployments, model)) {
    if (catalog.deployments[model].boundary === "hosted") $("access").value = "hosted";
    routes(model, "");
    summarize();
  }
}
$("unlock").onsubmit = event => {
  event.preventDefault();
  credential = $("token").value;
  $("token").value = "";
  run(init);
};
run(async () => {
  const features = await fetch("/api/features", {cache: "no-store"});
  if (features.ok && !(await features.json()).adaptive) $("routing-link").hidden = $("routing-hint").hidden = false;
  const response = await fetch("/api/model-access", {cache: "no-store"});
  const {designer} = await response.json();
  if (designer === "unlock") {
    $("unlock").hidden = false;
    $("revision").textContent = "Operator access";
  } else if (designer === "disabled") {
    $("revision").textContent = "Read only";
    error("Editing is disabled. Check HEADPOND_DESIGNER and set HEADPOND_DESIGNER_TOKEN for real models.");
  } else await init();
});
