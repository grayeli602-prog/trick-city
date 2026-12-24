// Run the real session setup and document shortcut handler against isolated controls.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const main = readFileSync(new URL("../js/app/main.js", import.meta.url), "utf8");
const source = main.slice(main.indexOf('const session = $("#session")'), main.indexOf('document.addEventListener("keyup"'));
function mount(localStorage) {
  const events = {};
  const rows = Array.from({length: 3}, () => ({
    name: {value: "", maxLength: 64}, done: {checked: false},
    querySelector(selector) { return selector.includes("checkbox") ? this.done : this.name; },
  }));
  const status = {};
  const form = {
    querySelectorAll: () => rows, querySelector: () => status,
    addEventListener(type, fn) { events[type] = fn; },
  };
  const session = {open: true, matches(selector) { return selector === ":popover-open" && this.open; }, querySelector: () => form};
  const document = {querySelector: () => session, addEventListener: form.addEventListener};
  const actions = [];
  runInNewContext(source, {
    document, localStorage, queueMicrotask, $: (sel, root = document) => root.querySelector(sel),
    friendView: {isOpen: false}, pal: null, sel: new Set(["ollie"]), spaceHeld: false,
    removeSelected: () => actions.push("remove"), openPalette: () => actions.push("search"),
  });
  return {events, rows, status, session, actions};
}

test("plan blocks destructive shortcuts and search, preserving browser key handling", () => {
  const {events, actions, session} = mount({getItem: () => null});
  const press = key => events.keydown({key, target: {closest: () => null}, preventDefault() {}});
  for (const key of ["Backspace", "Delete", "/", " ", "Escape"]) press(key);
  assert.deepEqual(actions, []);
  session.open = false;
  press("Backspace");
  press("/");
  assert.deepEqual(actions, ["remove", "search"]);
});

test("all names and checkmarks survive remount, reset saves empty values before native reset", () => {
  const data = new Map([["trickmap", "untouched"]]);
  const storage = {getItem: k => data.get(k) ?? null, setItem: (k,v) => data.set(k,v)};
  const first = mount(storage);
  first.rows.forEach((r,i) => { r.name.value = "Test " + i; r.done.checked = i !== 1; });
  first.events.input();
  const next = mount(storage);
  const values = panel => panel.rows.map(r => [r.name.value, r.done.checked]);
  assert.deepEqual(values(next), values(first));
  // The reset listener still sees the previous input values on a browser click.
  next.events.reset();
  assert.deepEqual(values(next), values(first));
  assert.deepEqual(values(mount(storage)), [["",false],["",false],["",false]]);
  assert.equal(data.get("trickmap"), "untouched");
});

test("a damaged plan or blocked storage cannot stop the map from loading", () => {
  const panel = mount({getItem: () => "{", setItem() { throw Error("blocked"); }});
  assert.match(panel.status.textContent, /Could not load/);
  panel.events.input();
  assert.match(panel.status.textContent, /unavailable/);
});
