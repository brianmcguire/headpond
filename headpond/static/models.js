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
    "Use the full HTTPS URL for an OpenAI-compatible chat endpoint. Hosted models require an explicit workflow ID.";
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

form.oninput = e => {
  changed(true);
  message();
  if (e.target.name === "boundary") {
    boundaryHelp();
    if (!selected && !$("key").value) authOptions(true);
  }
  if (e.target === $("endpoint")) {
    $("key").value = "";
    authOptions();
  }
  if (e.target === $("auth")) showKey();
  pricing();
};
form.onsubmit = event => {
  event.preventDefault();
  if (selected?.workflows.length && !confirm("Update this deployment for all listed workflows?")) return;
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
$("new").onclick = () => { if (discard()) { edit(null, true); $("id").focus(); } };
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
  const {mode} = await request("/api/model-access");
  if (mode === "disabled") message("Editing is disabled by the gateway operator.", true);
  else $(mode).hidden = false;
});
