"use strict";

const $ = id => document.getElementById(id);
const form = $("editor");
const currency = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", maximumFractionDigits: 9,
});
let token = "", catalog, selected, busy = false, dirty = false;

function message(text = "", error = false) {
  const target = $("workspace").hidden ? $("notice") : $("feedback");
  target.hidden = !text;
  target.textContent = text;
  target.classList.toggle("error", error);
  if (text) target.scrollIntoView({ block: "nearest" });
}

async function request(path, data) {
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  if (data) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {method: data ? "POST" : "GET",
    headers, body: JSON.stringify(data), cache: "no-store", redirect: "error"});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || "Request failed.");
  return result;
}

async function run(action) {
  if (busy) return;
  busy = true;
  message();
  $("workspace").inert = $("unlock").inert = $("new").disabled = true;
  try { await action(); }
  catch (error) { message(error.message, true); }
  finally { busy = false; $("workspace").inert = $("unlock").inert = $("new").disabled = false; }
}

function discard() {
  return !dirty || confirm("Discard unsaved changes to this model?");
}

function changed(value) {
  dirty = value;
  $("test").disabled = dirty || selected?.credential === "locked";
  $("remove").disabled = dirty || !!selected?.workflows.length;
  $("use").hidden = !selected || dirty || selected.credential === "locked";
  $("status").textContent = !selected ? "New deployment" : dirty ? "Unsaved changes" :
    {none: "No key", saved: "Key saved", locked: "Key locked"}[selected.credential];
}

function pricing() {
  const input = $("input").valueAsNumber;
  const output = $("output").valueAsNumber;
  $("estimate").textContent = [input, output].every(n => Number.isFinite(n) && n >= 0 && n <= 10000)
    ? currency.format((input * 1000 + output * 250) / 1000000) : "Unknown";
}

function authOptions(initial = false) {
  const same = selected?.endpoint === $("endpoint").value.trim();
  const keep = same && selected.credential === "saved";
  const old = $("auth").value;
  const options = [new Option("No authentication", "none"), new Option("Bearer API key", "replace")];
  if (keep) options.unshift(new Option("Keep saved key", "keep"));
  $("auth").replaceChildren(...options);
  if (initial) {
    $("auth").value = keep ? "keep" : selected?.credential === "locked" ||
      (!selected && form.elements.boundary.value === "hosted") ? "replace" : "none";
  } else {
    $("auth").value = old === "keep" && !keep ? "replace" : old;
  }
  showKey();
}

function showKey() {
  const entering = $("auth").value === "replace";
  $("key-field").hidden = !entering;
  $("key").required = entering;
  if (!entering) $("key").value = "";
  let help = "";
  if (entering && !catalog.encryption) help = "Install requirements.txt on the server to enable credential storage.";
  else if (selected?.credential === "locked") help = "The gateway could not unlock the saved key. Replace it or restore the original designer token.";
  else if (selected?.credential === "saved" && $("auth").value === "none") help = "Saving will remove the key.";
  else if (selected?.credential === "saved" && selected.endpoint !== $("endpoint").value.trim()) help = "A saved key cannot move to a different endpoint. Enter a new key or choose no authentication.";
  $("credential-help").textContent = help;
  $("credential-help").hidden = !help;
  $("save").disabled = entering && !catalog.encryption;
}

function boundaryHelp() {
  const local = form.elements.boundary.value === "private";
  $("endpoint").placeholder = local ? "http://127.0.0.1:11434/v1/chat/completions" :
    "https://provider.example/v1/chat/completions";
  $("endpoint-help").textContent = local ?
    "Verify this server is private. For a model on the Docker Desktop host, use host.docker.internal. Use HTTPS for remote keys." :
    "Use an HTTPS base URL such as https://provider.example/v1. Hosted models require an explicit workflow ID.";
}

function renderList() {
  const mine = catalog.models.filter(m => m.managed);
  $("count").textContent = mine.length;
  $("registered").replaceChildren();
  $("fixed").replaceChildren();
  if (!mine.length) {
    const empty = document.createElement("p");
    empty.textContent = "Register your first model to make it available in Workflow designer.";
    $("registered").append(empty);
  }
  for (const model of catalog.models) {
    const row = document.createElement(model.managed ? "button" : "div");
    row.textContent = model.id;
    const label = document.createElement("small");
    label.textContent = model.model + " · " + (model.adapter === "demo" ? "Simulated" : model.boundary);
    row.append(label);
    if (model.managed) {
      const info = document.createElement("small");
      info.textContent = model.workflows.length + (model.workflows.length === 1 ? " workflow · " : " workflows · ") +
        {saved: "Key saved", locked: "Key locked", none: "No key"}[model.credential];
      row.append(info);
      if (selected?.id === model.id) row.setAttribute("aria-current", "true");
      row.onclick = () => { if (discard()) edit(model, true); };
    }
    $(model.managed ? "registered" : "fixed").append(row);
  }
}

function edit(model, scroll = false) {
  selected = model;
  form.reset();
  resetDiscovery();
  suggestedId = "";
  overrides.clear();
  $("key").value = "";
  $("form-title").textContent = model ? "Edit " + model.id : "Register model";
  $("save").textContent = model ? "Save changes" : "Register model";
  $("id").readOnly = !!model;
  for (const field of ["id", "model", "endpoint"]) $(field).value = model?.[field] || "";
  for (const rate of ["input", "output"]) $(rate).value = model?.[rate + "_usd_per_million"] ?? "";
  form.elements.boundary.value = model?.boundary || "private";
  $("remove").hidden = $("test").hidden = !model;
  $("impact").hidden = !model?.workflows.length;
  $("impact").textContent = "Changes apply to new requests for " + (model?.workflows || []).join(", ") +
    ". Reassign these workflows before removing this model.";
  $("use").href = "/designer?new&model=" + encodeURIComponent(model?.id || "");
  message();
  authOptions(true);
  boundaryHelp();
  presets();
  pricing();
  changed(false);
  renderList();
  if (scroll) form.scrollIntoView({block: "start"});
}

async function load(id) {
  catalog = await request("/api/models");
  $("revision").textContent = "Policy · " + catalog.revision;
  $("unlock").hidden = true;
  $("workspace").hidden = $("new").hidden = false;
  edit(catalog.models.find(m => m.managed && m.id === id));
}

function identity() {
  return {id: $("id").value.trim(), seed: catalog.seed, revision: catalog.revision};
}

const providers = {
  private: [["Ollama", "http://127.0.0.1:11434/v1"], ["LM Studio", "http://127.0.0.1:1234/v1"]],
  hosted: [["OpenAI", "https://api.openai.com/v1"], ["OpenRouter", "https://openrouter.ai/api/v1"]],
};
const rates = ["input", "output"];
const initialHint = $("progress").textContent;
let discovery, suggestedId;
const automatic = new Set();
const overrides = new Set();

function presets() {
  const options = providers[form.elements.boundary.value];
  $("preset").replaceChildren(new Option("Custom · OpenAI-compatible", ""),
    ...options.map(([label, base]) => new Option(label, base + "/chat/completions")));
  matchPreset();
}

function matchPreset() {
  $("preset").value = $("endpoint").value.trim();
  if ($("preset").selectedIndex < 0) $("preset").value = "";
}

function normalizeEndpoint() {
  const field = $("endpoint");
  let url = field.value.trim().replace(/\/+$/, "");
  if (!url || /[?#]/.test(url)) return;
  if (/^https?:\/\/[^/]+$/i.test(url)) url += "/v1";
  if (!url.endsWith("/chat/completions")) url += "/chat/completions";
  field.value = url;
  matchPreset();
}

function clearSuggested() {
  for (const rate of automatic) $(rate).value = "";
  automatic.clear();
  $("quote").hidden = true;
}

function resetDiscovery() {
  discovery = null;
  $("picker").hidden = true;
  $("filter").value = "";
  $("choices").replaceChildren();
  $("progress").textContent = initialHint;
  $("progress").classList.remove("error");
  $("discover").textContent = "Connect & discover";
  clearSuggested();
}

function listChoices() {
  const query = $("filter").value.toLowerCase().trim();
  const matches = discovery.models.filter(m => m.id.toLowerCase().includes(query));
  const prompt = matches.length ? "Choose a model (" + matches.length + ")" : "No matches";
  $("choices").replaceChildren(new Option(prompt, ""), ...matches.map(m => new Option(m.id, m.id)));
  const current = $("model").value.trim();
  if (matches.some(m => m.id === current)) $("choices").value = current;
}

function suggestId(name) {
  if (selected || ($("id").value && $("id").value !== suggestedId)) return;
  const slug = name.replace(/[^A-Za-z0-9_.-]+/g, "-").replace(/^[^A-Za-z0-9]+/, "").slice(0, 74) || "model";
  const used = new Set(["local-intake", "headpond.auto", ...catalog.models.map(m => m.id)]);
  suggestedId = slug;
  for (let i = 2; used.has(suggestedId); ++i) suggestedId = slug + "-" + i;
  $("id").value = suggestedId;
}

function showQuote(apply = false) {
  const name = $("model").value.trim();
  const model = discovery?.models.find(m => m.id === name);
  $("quote").hidden = !model;
  if (!model) return;
  let differs = false;
  const display = rates.map(rate => {
    const price = model[rate + "_usd_per_million"];
    if (price === null) return rate + " unknown";
    const field = $(rate);
    if (apply || automatic.has(rate) || (!field.value && !overrides.has(rate) && name !== selected?.model)) {
      if (field.value !== price) changed(true);
      field.value = price;
      automatic.add(rate);
      overrides.delete(rate);
    }
    if (field.value === "" || Number(field.value) !== Number(price)) differs = true;
    return rate + " $" + price;
  });
  const label = model.source ? model.source + " · " + display.join(" / ") + " per 1M" :
    "No published rate for this model. Enter your own rates or leave them unknown.";
  $("source").textContent = label + " · Checked " + new Date(discovery.checked_at).toLocaleString();
  $("apply").hidden = !differs;
  pricing();
}

function chooseModel(name) {
  if (!name) { listChoices(); return; }
  if (name !== $("model").value) {
    if ($("model").value) {
      if (overrides.size && !confirm("Switch models and discard the custom rates for this model?")) {
        listChoices();
        return;
      }
      overrides.clear();
      for (const rate of rates) {
        $(rate).value = name === selected?.model ? selected[rate + "_usd_per_million"] ?? "" : "";
      }
    }
    clearSuggested();
    $("model").value = name;
    suggestId(name);
    changed(true);
  }
  $("choices").value = name;
  showQuote();
}

$("discover").onclick = () => {
  normalizeEndpoint();
  if (!$("endpoint").reportValidity() || !$("key").reportValidity()) return;
  const data = {...identity(), id: selected?.id || "", endpoint: $("endpoint").value,
    boundary: form.elements.boundary.value, auth: $("auth").value, key: $("key").value};
  run(async () => {
    $("progress").textContent = "Reading provider catalog…";
    $("progress").classList.remove("error");
    try {
      discovery = await request("/api/models/discover", data);
    } catch (error) {
      $("progress").textContent = error.message;
      $("progress").classList.add("error");
      return;
    }
    const items = discovery.models;
    const priced = items.filter(m => m.input_usd_per_million !== null && m.output_usd_per_million !== null);
    $("progress").textContent = items.length + (items.length === 1 ? " model" : " models") +
      " found · " + priced.length + " with both rates";
    $("discover").textContent = "Refresh catalog";
    $("picker").hidden = false;
    $("filter").value = "";
    $("filter-label").hidden = items.length <= 8;
    $("warning").textContent = discovery.warning || "Choose a chat model. Verify prices for your plan and context length.";
    listChoices();
    if (items.length === 1 && !$("model").value) chooseModel(items[0].id);
    else {
      if (automatic.size) { clearSuggested(); changed(true); pricing(); }
      showQuote();
    }
    $("choices").scrollIntoView({block: "nearest"});
  });
};
$("filter").oninput = listChoices;
$("filter").onkeydown = e => {
  if (e.key === "Enter") {
    e.preventDefault();
    if ($("choices").options.length === 2) chooseModel($("choices").options[1].value);
  }
};
$("choices").onchange = () => chooseModel($("choices").value);
$("apply").onclick = () => showQuote(true);

form.oninput = e => {
  if (e.target.closest("#picker")) return;
  changed(true);
  message();
  const field = e.target.id;
  if (e.target.name === "boundary") {
    resetDiscovery();
    if ($("preset").value) {
      $("endpoint").value = "";
      $("key").value = "";
      authOptions();
    }
    boundaryHelp();
    presets();
    if (!selected && !$("key").value) authOptions(true);
  }
  if (["preset", "endpoint", "auth", "key"].includes(field)) resetDiscovery();
  if (field === "preset" || field === "endpoint") {
    if (field === "preset") $("endpoint").value = $("preset").value;
    else matchPreset();
    $("key").value = "";
    authOptions(field === "preset" && !selected);
  }
  if (field === "auth") showKey();
  if (field === "model") {
    clearSuggested();
    if (discovery) { listChoices(); showQuote(); }
  }
  if (rates.includes(field)) {
    automatic.delete(field);
    overrides.add(field);
    showQuote();
  }
  pricing();
};
form.onsubmit = event => {
  event.preventDefault();
  if (selected?.workflows.length && !confirm("Update this deployment for all listed workflows?")) return;
  normalizeEndpoint();
  const data = {...identity(), create: !selected, model: $("model").value.trim(),
    endpoint: $("endpoint").value.trim(), boundary: form.elements.boundary.value,
    input_usd_per_million: $("input").value || null, output_usd_per_million: $("output").value || null,
    auth: $("auth").value, key: $("key").value};
  $("key").value = "";
  run(async () => {
    await request("/api/models/save", data);
    await load(data.id);
    message("Model saved. Test the connection or select this deployment in a workflow.");
  });
};
$("new").onclick = () => { if (discard()) { edit(null, true); $("preset").focus(); } };
$("remove").onclick = () => {
  if (!confirm("Remove " + selected.id + " and its saved key? Older workflows requiring this deployment cannot be restored while it is missing.")) return;
  run(async () => {
    await request("/api/models/remove", identity());
    await load();
    message("Model removed.");
  });
};
$("test").onclick = () => {
  if (!confirm("Send “Reply with OK.” to the saved model with a 16-token output limit? The provider may charge for this diagnostic. It is excluded from workflow metrics.")) return;
  run(async () => {
    message("Testing the saved endpoint…");
    const result = await request("/api/models/test", identity());
    message("Connected · " + (result.usage ? result.usage.total_tokens + " tokens" : "usage unavailable") +
      " · " + (result.cost_nano === null ? "cost unknown" : currency.format(result.cost_nano / 1e9) + " estimated"));
  });
};
$("unlock").onsubmit = event => {
  event.preventDefault();
  token = $("token").value;
  $("token").value = "";
  run(() => load());
};
window.addEventListener("beforeunload", e => { if (dirty) { e.preventDefault(); e.returnValue = true; } });
run(async () => {
  if ((await request("/api/features")).adaptive) {
    const {deployments} = await request("/api/designer");
    $("revision").textContent = "Simulated models";
    $("subtitle").textContent = "Compare simulated input and output prices per million tokens.";
    const rate = amount => amount == null ? "Unknown" : currency.format(amount);
    for (const [id, model] of Object.entries(deployments)) {
      const row = document.createElement("div");
      const label = document.createElement("strong");
      label.textContent = id;
      const detail = document.createElement("small");
      detail.textContent = model.model + " · " + model.boundary;
      const rates = document.createElement("p");
      rates.textContent = rate(model.input_usd_per_million) + " input · " + rate(model.output_usd_per_million) + " output";
      row.append(label, detail, rates);
      $("simulators").append(row);
    }
    $("simulated").hidden = false;
    return;
  }
  $("routing-link").hidden = false;
  const {mode} = await request("/api/model-access");
  if (mode === "disabled") message("Editing is disabled by the gateway operator.", true);
  else $(mode).hidden = false;
});
