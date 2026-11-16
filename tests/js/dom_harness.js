// Runs small scenarios against web/app.js with a minimal fake DOM.
// stdin: JSON {"scenario": "..."}   stdout: JSON result.
const fs = require("fs"), vm = require("vm"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "..", "web", "app.js"), "utf8");

function el(attrs) {
  const listeners = {};
  const e = {
    _attrs: Object.assign({}, attrs || {}), _html: "", className: "", tagName: "DIV",
    classList: {
      _set: new Set(),
      toggle(c) { if (this._set.has(c)) { this._set.delete(c); return false; } this._set.add(c); return true; },
      remove(c) { this._set.delete(c); },
      contains(c) { return this._set.has(c); },
    },
    getAttribute(n) { return n in this._attrs ? this._attrs[n] : null; },
    setAttribute(n, v) { this._attrs[n] = String(v); },
    addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
    fire(t, ev) { (listeners[t] || []).forEach(f => f(ev || { target: e })); },
    listenerCount(t) { return (listeners[t] || []).length; },
    set innerHTML(v) { this._html = v; }, get innerHTML() { return this._html; },
  };
  return e;
}

function load(doc) {
  const win = {};
  const ctx = vm.createContext({ window: win, document: doc, console, navigator: {},
    location: { href: "http://localhost/" }, fetch() { throw new Error("no network"); } });
  vm.runInContext(src, ctx);
  return win.SD;
}

let buf = "";
process.stdin.on("data", d => buf += d);
process.stdin.on("end", () => {
  const { scenario } = JSON.parse(buf);
  let out;
  if (scenario === "nav_twice") {
    const toggle = el(), links = el();
    const doc = { addEventListener() {}, querySelectorAll() { return []; },
      querySelector(s) { return s === ".nav-toggle" ? toggle : s === ".nav-links" ? links : null; } };
    const SD = load(doc);
    SD.mobileNav(); SD.mobileNav(); SD.mobileNav();
    toggle.fire("click");
    out = { listeners: toggle.listenerCount("click"), open: links.classList.contains("open"),
            expanded: toggle.getAttribute("aria-expanded") };
    toggle.fire("click");
    out.openAfterSecond = links.classList.contains("open");
  } else if (scenario === "say_sanitizes") {
    const SD = load({ addEventListener() {}, querySelectorAll() { return []; } });
    const target = el();
    SD.say(target, "err", 'bad <img src=x onerror=alert(1)><script>alert(2)</script> <strong>ok</strong>' +
                          '<span class="spinner"></span>');
    out = { html: target.innerHTML, className: target.className };
  } else if (scenario === "date_limits") {
    const inputs = [el(), el({ min: "1950-01-01", max: "2000-01-01" })];
    const doc = { addEventListener() {},
      querySelectorAll(s) { return s.indexOf("date") >= 0 ? inputs : []; } };
    const SD = load(doc);
    SD.limitBirthDates();
    const d = new Date();
    out = { a: inputs[0]._attrs, b: inputs[1]._attrs,
            today: d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0") };
  }
  process.stdout.write(JSON.stringify(out));
});
