"use strict";
const $ = id => document.getElementById(id);
const limit = 16 * 1024 * 1024;
const labels = {
  input: "Read audit file", format: "Audit format and players", commitments: "Independent dice commitments",
  observation: "Saved commitment snapshot", beacons: "drand beacon signatures",
  rolls: "Cryptographic rolls and sequence", game: "Game rules and final state"
};
let latestReport = null;
let busy = false;
function clearReport() {
  latestReport = null; $("empty").hidden = false; $("report").hidden = true; $("format").hidden = true;
  $("message").textContent = "";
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
function display(report) {
  latestReport = report;
  $("empty").hidden = true; $("report").hidden = false;
  $("format").hidden = typeof report.format !== "string";
  $("format").textContent = report.format || "";
  const valid = report.verified === true, complete = valid && report.complete === true;
  $("verdict").className = "verdict" + (valid ? complete ? "" : " partial" : " failed");
  $("result-title").textContent = complete ? "Verified complete game" : valid ? "Verified incomplete history" : "Verification failed";
  $("result-detail").textContent = complete ? "The provided game ended legally and its cryptographic proofs are valid." :
    valid ? "The supplied history is consistent, but no completed game is proven." :
    "At least one check failed. This file must not be treated as a verified game.";
  $("overview").hidden = !valid;
  $("players-section").hidden = !valid;
  $("checks").replaceChildren();
  for (const check of report.checks || []) {
    const row = make("li", undefined, check.status);
    const status = {passed:["✓","Passed"],failed:["×","Failed"],not_checked:["—","Not checked"]}[check.status] || ["—","Unknown"];
    row.append(make("span", status[0],"check-mark"),make("strong",labels[check.id] || check.id),make("span",status[1],"state"));
    if (check.error) row.append(make("span", check.error,"error"));
    $("checks").append(row);
  }
  $("players").replaceChildren();
  if (valid) {
    const players = report.players || [];
    const winner = players.find(p => p.color === report.winner);
    $("winner").textContent = winner ? winner.name : "Not decided";
    $("rolls").textContent = Object.values(report.rolls || {}).reduce((a,b)=>a+b,0);
    for (const player of players) {
      const row = make("li");
      const dot = make("span",undefined,"player-dot");
      if (["yellow","red","blue","green"].includes(player.color)) dot.classList.add(player.color);
      row.append(dot,make("span",player.name,"player-name"),make("strong",String(report.rolls[player.color] || 0)));
      $("players").append(row);
    }
    if (report.pending) $("result-detail").textContent += " A draw was pending.";
    if (report.observation_matched) $("result-detail").textContent += " The supplied commitment snapshot matches.";
  }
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
