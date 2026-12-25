"use strict";
const $ = id => document.getElementById(id);
const limit = 16 * 1024 * 1024;
const labels = {
  input: "Read audit file", format: "Audit format and configuration", commitments: "Independent dice commitments",
  observation: "Saved commitment snapshot", beacons: "drand beacon signatures",
  rolls: "Cryptographic rolls and sequence", game: "Game rules and final state"
};
let latestReport = null;
let busy = false;
function clearReport() {
  latestReport = null; $("empty").hidden = false; $("report").hidden = true; $("format").hidden = true;
  $("message").textContent = "";
  $("statistics-section").hidden = true; $("statistics-grid").replaceChildren();
}
const make = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
function selected() {
  clearReport();
  const file = $("audit").files[0];
  $("file-hint").textContent = file ? file.name : "Choose or drop your audit file here";
}
$("audit").addEventListener("change", selected);
$("observed").addEventListener("change", clearReport);
const drop = $("drop");
drop.addEventListener("dragover", event => {event.preventDefault();drop.classList.add("dragging");});
drop.addEventListener("dragleave", () => drop.classList.remove("dragging"));
drop.addEventListener("drop", event => {
  event.preventDefault();drop.classList.remove("dragging");
  if (!busy && event.dataTransfer.files.length === 1) {
    $("audit").files = event.dataTransfer.files;selected();
  }
});
const decimal = new Intl.NumberFormat(undefined, {minimumFractionDigits:2, maximumFractionDigits:2});
const integer = new Intl.NumberFormat(undefined, {maximumFractionDigits:0});
const number = value => value === null ? "—" : decimal.format(value);
function faceLabel(value) {
  // JSON notation keeps e.g. the number 1, the string "1", and true distinct.
  return JSON.stringify(value);
}
function statisticCard(die, title, color, overall = false) {
  const card = make("article", undefined, "dice-card");
  if (["yellow","red","blue","green"].includes(color)) card.classList.add(color);
  if (overall) card.classList.add("overall");
  const heading = make("div", undefined, "dice-heading");
  const name = make("h3", title);
  const dot = make("span", undefined, "player-dot");
  dot.setAttribute("aria-hidden", "true");
  if (["yellow","red","blue","green"].includes(color)) dot.classList.add(color);
  name.prepend(dot);
  heading.append(name, make("strong", integer.format(die.total) + (die.total === 1 ? " roll" : " rolls"), "dice-total"));
  card.append(heading);
  const meta = make("div", undefined, "dice-meta");
  if (!overall) meta.append(make("span", integer.format(die.sides) + (die.sides === 1 ? " face position" : " face positions")));
  if (die.expected_mean !== null) {
    meta.append(make("span", "Mean: " + number(die.mean)), make("span", "Expected mean: " + number(die.expected_mean)));
  }
  card.append(meta);
  const table = make("table", undefined, "dice-table");
  const thead = make("thead"), hr = make("tr");
  for (const label of ["Value", "Count", "Frequency", "Expected"]) {
    const th = make("th", label); th.scope = "col"; hr.append(th);
  }
  thead.append(hr); table.append(thead);
  const tbody = make("tbody");
  for (const face of die.faces) {
    const row = make("tr");
    const label = faceLabel(face.face);
    const th = make("th", label); th.scope = "row";
    if (face.slots > 1 && !overall) th.append(make("small", face.slots + " positions", "face-slots"));
    row.append(th, make("td", integer.format(face.count)));
    const share = make("td", undefined, "share-cell");
    const frequency = make("div", undefined, "frequency");
    const track = make("div", undefined, "frequency-track");
    const bar = make("progress");
    bar.max = 100; bar.value = face.percent ?? 0;
    bar.setAttribute("aria-label", "Value " + label + " observed frequency");
    const marker = make("span", undefined, "expected-marker");
    marker.style.left = Math.min(99.5, face.expected_percent) + "%";
    marker.setAttribute("aria-hidden", "true");
    track.append(bar, marker);
    frequency.append(track, make("span", face.percent === null ? "—" : number(face.percent) + "%", "percentage"));
    share.append(frequency); row.append(share);
    const expected = make("td", undefined, "expected-cell");
    expected.append(make("span", number(face.expected_percent) + "%"), make("small", number(face.expected_count) + " rolls"));
    row.append(expected); tbody.append(row);
  }
  table.append(tbody); card.append(table);
  return card;
}
function renderStatistics(stats, players, complete, scope, rollCount) {
  const section = $("statistics-section"), grid = $("statistics-grid");
  grid.replaceChildren();
  section.hidden = !stats;
  if (!stats) return;
  $("expected-percent-block").hidden = stats.expected_percent === null;
  $("expected-mean-block").hidden = stats.expected_mean === null;
  $("expected-percent").textContent = number(stats.expected_percent) + "%";
  $("expected-mean").textContent = number(stats.expected_mean);
  $("statistics-scope").textContent = scope === "dice"
    ? integer.format(stats.total) + " verified outcomes across " + integer.format(rollCount) + " completed roll requests."
    : (complete ? "Complete game" : "Verified history so far") +
      " · " + integer.format(stats.total) + " verified rolls, including opening rolls and tie-breaks.";
  if (!stats.overall && stats.dice.length > 1) $("statistics-scope").textContent += " Combined statistics omitted: the dice have different theoretical distributions.";
  for (const die of stats.dice) {
    const player = players.find(p => p.color === die.color);
    grid.append(statisticCard(die, player ? player.name : die.label || die.id, die.color));
  }
  if (stats.overall) grid.append(statisticCard(stats.overall, "All dice combined", null, true));
}
function display(report) {
  latestReport = report;
  $("empty").hidden = true; $("report").hidden = false;
  $("format").hidden = typeof report.format !== "string";
  $("format").textContent = report.format || "";
  const valid = report.verified === true, complete = valid && report.complete === true;
  const diceOnly = report.scope === "dice";
  $("verdict").className = "verdict" + (valid ? complete || diceOnly ? "" : " partial" : " failed");
  $("result-title").textContent = complete ? "Verified complete game" : valid ? diceOnly ? "Verified dice history" : "Verified incomplete history" : "Verification failed";
  $("result-detail").textContent = complete ? "The provided game ended legally and its cryptographic proofs are valid." :
    valid ? diceOnly ? "The supplied dice history and individual proofs are valid. No application rules have been checked." : "The supplied history is consistent, but no completed game is proven." :
    "At least one check failed. This file must not be treated as a verified audit.";
  $("overview").hidden = !valid;
  $("checks").replaceChildren();
  for (const check of report.checks || []) {
    const row = make("li", undefined, check.status);
    const status = {passed:["✓","Passed"],failed:["×","Failed"],not_checked:["—","Not checked"]}[check.status] || ["—","Unknown"];
    row.append(make("span", status[0],"check-mark"),make("strong",labels[check.id] || check.id),make("span",status[1],"state"));
    if (check.error) row.append(make("span", check.error,"error"));
    $("checks").append(row);
  }
  if (valid) {
    const players = report.players || [];
    const winner = players.find(p => p.color === report.winner);
    $("winner").textContent = winner ? winner.name : "Not decided";
    $("winner-block").hidden = diceOnly;
    $("rolls-label").textContent = diceOnly ? "Completed roll requests" : "Verified rolls";
    $("rolls").textContent = integer.format(report.roll_count);
    if (report.pending) $("result-detail").textContent += " A draw was pending.";
    if (report.observation_matched) $("result-detail").textContent += " The supplied commitment snapshot matches.";
  }
  renderStatistics(valid ? report.statistics : null, report.players || [], complete, report.scope, report.roll_count);
  $("download").hidden = false;
}
$("verify-form").addEventListener("submit", async event => {
  event.preventDefault();
  const audit = $("audit").files[0], observed = $("observed").files[0];
  if (!audit || busy) return;
  clearReport();
  if (audit.size > limit || (observed && observed.size > limit)) {
    $("message").textContent = "File exceeds the 16 MiB limit.";
    return;
  }
  busy = true; $("audit").disabled = true; $("observed").disabled = true;
  $("verify").disabled = true; $("verify").textContent = "Verifying…";
  $("message").textContent = "Checking cryptographic proofs. Large histories may take a moment.";
  try {
    const response = await fetch("/api/v1/verify", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({audit:await audit.text(),observed:observed ? await observed.text():null})
    });
    const report = await response.json();
    if (!Array.isArray(report.checks)) throw new Error("Unexpected verifier response");
    display(report);
    $("message").textContent = "";
  } catch (error) {
    display({verified:false,complete:false,checks:[{id:"input",status:"failed",error:String(error)}]});
    $("message").textContent = "Could not complete verification.";
  } finally {
    busy = false; $("audit").disabled = false; $("observed").disabled = false;
    $("verify").disabled = false; $("verify").textContent = "Verify audit";
  }
});
$("download").addEventListener("click", () => {
  if (!latestReport) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(latestReport,null,2)],{type:"application/json"}));
  const link = document.createElement("a");
  link.href = url;link.download = "verifaudit-report.json";
  document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
});
