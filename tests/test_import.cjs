"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("import creates the original JSON files and submits the ordinary verify form",()=>{
  const audit = '{"unicode":"ñ","duplicate":1,"duplicate":2}\r\n';
  const observed = '{"observations":[]}';
  const fields = {
    "imported-audit":{value:Buffer.from(audit).toString("base64"),remove(){}},
    "imported-observed":{value:Buffer.from(observed).toString("base64"),remove(){}},
    audit:{},
    observed:{closest:()=>({open:false})},
    "verify-form":{requestSubmit:()=>submitted++},
  };
  let submitted=0, selectedCount=0;
  class File {
    constructor(parts,name,options) {this.bytes=Buffer.from(parts[0]);this.name=name;this.type=options.type;}
  }
  class DataTransfer {
    constructor() {this.files=[];this.items={add:file=>this.files.push(file)};}
  }
  const source=fs.readFileSync(path.join(__dirname,"../verifaudit/web/app.js"),"utf8");
  // Exercise the import bootstrap independently of the already-tested renderers.
  const marker="// Imported files use the exact same input and verification path as an upload.";
  assert.ok(source.includes(marker));
  vm.runInNewContext(marker+source.split(marker)[1],{
    $:id=>fields[id], File, DataTransfer, atob, Uint8Array, selected:()=>selectedCount++,
  });
  assert.equal(submitted,1);
  assert.equal(selectedCount,1);
  assert.equal(fields.audit.files[0].name,"parchis-audit.json");
  assert.equal(fields.audit.files[0].bytes.toString("utf8"),audit);
  assert.equal(fields.observed.files[0].name,"parchis-observations.json");
  assert.equal(fields.observed.files[0].bytes.toString("utf8"),observed);
});
