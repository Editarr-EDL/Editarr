// Runs NO BLASPHEMY's matcher.js in a context without require, process or network.
// Reads {"matcher": PATH, "texts": [...]} on stdin; writes one list of [start, end]
// character ranges per text on stdout.
"use strict";
const fs = require("fs");
const vm = require("vm");

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const context = vm.createContext({});
vm.runInContext(fs.readFileSync(input.matcher, "utf8"), context, { filename: "matcher.js" });
const findMatches = vm.runInContext("globalThis.NoBlaspheme.findMatches", context);
const output = input.texts.map(text =>
  Array.from(findMatches(text), range => [range.start, range.end]));
process.stdout.write(JSON.stringify(output));
