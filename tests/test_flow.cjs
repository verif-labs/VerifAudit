"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function renderFixture() {
  const source = fs.readFileSync(path.join(__dirname, "../verifaudit/web/app.js"), "utf8");
  const fields = new Map();
  function make(tag, text, cls) {
    return {
      tag, textContent: text, className: cls, children: [], attrs: {}, hidden: false,
      classList: {toggle(name, enabled) {this[name] = enabled;}},
      append(...children) {this.children.push(...children);},
      replaceChildren() {this.children = [];},
      setAttribute(name, value) {this.attrs[name] = value;},
    };
  }
  const context = vm.createContext({
    $: id => {
      if (!fields.has(id)) fields.set(id, make("element"));
      return fields.get(id);
    },
    make,
  });
  const copy = source.slice(source.indexOf("const evidenceCopy ="), source.indexOf("let evidenceLanguage ="));
  const renderer = source.slice(source.indexOf("function renderEvidenceFlow("), source.indexOf("function renderEvidence(report)"));
  vm.runInContext(copy + renderer + "; this.render = (language, game, perRoll) => renderEvidenceFlow({dice: [{}, {}], beacons: [{}, {}, {}]}, game, perRoll, evidenceCopy[language], 4, (n, singular, plural) => n + ' ' + (n === 1 ? singular : plural));", context);
  return {render: context.render, fields};
}

for (const language of ["es", "en"]) {
  test("Parchis request and return directions: " + language, () => {
    const {render, fields} = renderFixture();
    render(language, true, true);
    const flow = fields.get("evidence-flow");
    assert.deepEqual(flow.children.map(n => n.children[0].textContent), ["Parchis", "VerifDices", "VerifRand", "drand · Quicknet / Evmnet"]);
    assert.equal(flow.attrs["aria-label"], language === "es" ? "Cadena de peticiones" : "Request chain");
    assert.equal(fields.get("evidence-flow-direction").textContent, flow.attrs["aria-label"]);
    const reverse = fields.get("evidence-flow-return");
    assert.equal(reverse.hidden, false);
    assert.ok(reverse.textContent.includes("drand → VerifRand → VerifDices → Parchis"));
    assert.ok(flow.children[1].children[2].textContent.startsWith("4 "));
    assert.ok(flow.children[2].children[2].textContent.startsWith("4 "));
    assert.ok(flow.children[3].children[2].textContent.startsWith("3 "));
    assert.equal(flow.classList["dice-only"], false);

    // Direct dice audits keep the randomness-source order and hide the game return line.
    render(language, false, false);
    assert.deepEqual(flow.children.map(n => n.children[0].textContent), ["drand · Quicknet / Evmnet", "VerifRand", "VerifDices"]);
    assert.equal(reverse.hidden, true);
    assert.equal(reverse.textContent, "");
    assert.equal(flow.classList["dice-only"], true);
  });
}
