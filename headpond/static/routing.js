"use strict";

// Shared by the three simulation pages. Review actions require a same-origin request.
const $ = id => document.getElementById(id);

function element(tag, text, className) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  if (className) result.className = className;
  return result;
}

function link(href, label) {
  const a = element("a", label);
  a.href = href;
  return a;
}

function notice(message = "", error = false) {
  const area = $("notice");
  area.hidden = !message;
  area.textContent = message;
  area.classList.toggle("error", error);
  if (error && area.getBoundingClientRect().top < 0) area.scrollIntoView({block: "center"});
}

async function api(path, body, method = body ? "POST" : "GET") {
  const options = {method, cache: "no-store"};
  if (body) {
    options.headers = {"Content-Type": "application/json", "X-HeadPond-Review": "browser"};
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || "Request failed. Refresh to check the latest status.");
  return result;
}

function reviewLink(row) {
  return row.state === "pending" ? link("/spend#" + row.run_id, "Review spending request →") :
    link("/private-intake#" + row.run_id, "Review evidence →");
}

function usd(value) {
  return value == null ? "Unknown" : "$" + value;
}

function statusText(status) {
  return status.replaceAll("_", " ");
}

async function startLab(init) {
  try {
    if (!(await api("/api/features")).adaptive) {
      notice("The routing lab is off for this gateway. ");
      $("notice").append(link("https://github.com/brianmcguire/headpond/blob/main/docs/adaptive-routing.md",
        "Set up the routing lab ↗"));
      return;
    }
    await init();
    $("content").hidden = false;
  } catch (err) {
    notice(err.message + " Reload this page to try again.", true);
  }
}
