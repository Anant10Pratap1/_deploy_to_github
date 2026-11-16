// Loads web/app.js in a bare VM context and exposes SD for tests.
// stdin: JSON {"fn": "sanitizeHtml"|"renderMarkdown", "inputs": [...]}
// stdout: JSON list of outputs. No network, no DOM.
const fs = require("fs"), vm = require("vm"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "..", "web", "app.js"), "utf8");
const win = {};
const ctx = vm.createContext({
  window: win,
  document: { addEventListener() {}, querySelectorAll() { return []; } },
  console, navigator: {}, location: { href: "http://localhost/" },
  fetch() { throw new Error("no network in tests"); },
});
vm.runInContext(src, ctx);
const SD = win.SD;
let buf = "";
process.stdin.on("data", d => buf += d);
process.stdin.on("end", () => {
  const req = JSON.parse(buf);
  process.stdout.write(JSON.stringify(req.inputs.map(x => SD[req.fn](x))));
});
