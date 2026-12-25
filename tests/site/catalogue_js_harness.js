// Calls one function of site/assets/catalogue.js and prints its result as JSON.
// Used by tests/site/test_catalogue_js.py:  node catalogue_js_harness.js <script> <function> <args JSON>
// The function "globals" instead runs the script as a <script> tag would and lists what it adds.
"use strict";
const fs = require("fs");
const vm = require("vm");

const [script, name, argsJson] = process.argv.slice(2);
let result;
if (name === "globals") {
  const ctx = {};
  ctx.window = ctx;
  vm.runInNewContext(fs.readFileSync(script, "utf8"), ctx);
  result = { added: Object.keys(ctx).filter((k) => k !== "window"), functions: Object.keys(ctx.CropCatalogue || {}) };
} else {
  result = require(script)[name](...JSON.parse(argsJson));
}
process.stdout.write(JSON.stringify(result));
