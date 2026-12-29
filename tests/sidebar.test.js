// The sidebar's list, menus and folder dialog, with stand-ins for the app: node --test tests/sidebar.test.js
import assert from "node:assert/strict";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, beforeEach, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const MODULES = {
  // An element remembers its id, handlers, children and what was set on it.
  "gpui-kit": `
    export function el(tag) {
      const node = { tag, id: null, on: {}, kids: [], set: {} };
      const self = new Proxy(node, { get: (_t, k) => k === "node" ? node : typeof k === "symbol" || k === "then" ? undefined : (...a) => {
        if (k === "id") node.id = a[0];
        else if (k === "child") node.kids.push(a[0]);
        else if (k === "children") node.kids.push(...a[0]);
        else if (k === "when") { if (a[0]) a[1](self); }
        else if (k.startsWith("on_")) node.on[typeof a[0] === "string" ? k + ":" + a[0] : k] = a.at(-1);
        else node.set[k] = a.length ? a[0] : true;
        return self;
      } });
      return self;
    }
    export const div = () => el("v"), svg = () => el("svg"), image = () => el("svg");
    export class View {}`,
  "gpui-base": `
    import { el } from "gpui-kit";
    export const h_flex = () => el("h"), v_flex = () => el("v"), ScrollHandle = { new: () => ({ scroll_to_item() {} }) }, Input = { new: () => el("v") }, Textarea = Input;
    export const InputState = { new: ({ value = "" }) => ({ text: value, value() { return this.text; }, set_value(x) { this.text = x; }, on() {}, focus() {} }) }, TextareaState = InputState;`,
  herdr: `
    const w = () => globalThis.world;
    export const home = () => "/me", appHome = () => "/app", window = () => null, theme = () => ({}), panes = () => [], terminals = () => [], focused = () => null, props = () => null;
    export const spaces = () => w().spaces, agents = () => w().agents, layout = () => ({ id: "sidebar", size: { px: w().width } });
    export const machines = () => [{ name: null, layout: "ready" }], hc = async () => ({ code: 1, stdout: "", stderr: "" });
    export const shared = (k) => w().shared[k], setShared = (k, v) => { w().shared[k] = v; };
    export const run = (name, args) => { w().log.push([name, args]); }, notify = (n) => { w().log.push(["notify", n.title]); };
    export const openOverlay = (o) => { w().log.push(["open", o.props]); }, closeOverlay = (id) => { w().log.push(["close", id]); };
    export const pickFolder = async () => null, watchFolder = () => Object.assign(new Promise(() => {}), { cancel() {} });
    export const exec = async (program) => program === "ls" ? { code: 0, stdout: w().packs.join("\\n") } : { code: 1, stdout: "", stderr: "not a git repository" };
    export const readTextFile = async (path) => path.includes("/locales/") ? w().pack(path.split("/").pop()) : w().file;
    export const writeTextFile = async (_path, text, expected) => {
      if (w().file !== expected) throw new Error("stale");
      w().file = text;
      w().writes += 1;
    };
    globalThis.localStorage = { getItem: () => null, setItem() {} };`,
};

const folder = mkdtempSync(join(tmpdir(), "sidebar-"));
after(() => rmSync(folder, { recursive: true, force: true }));
const mod = fileURLToPath(new URL("../mods/herdr-extender/", import.meta.url));
for (const name of readdirSync(mod).filter((x) => x.endsWith(".js"))) cpSync(join(mod, name), join(folder, name));
writeFileSync(join(folder, "package.json"), '{"type": "module"}');
for (const [name, text] of Object.entries(MODULES)) {
  mkdirSync(join(folder, "node_modules", name), { recursive: true });
  writeFileSync(join(folder, "node_modules", name, "package.json"), '{"type": "module", "main": "index.js"}');
  writeFileSync(join(folder, "node_modules", name, "index.js"), text);
}
const load = (name) => import(pathToFileURL(join(folder, name)));
const { SpaceList } = await load("spaces.js");
const { FolderEditor } = await load("folder-edit.js");
const { loadLocales, setLanguage } = await load("i18n.js");

const settle = async () => { for (let i = 0; i < 60; i++) await null; };
const cx = { notify() {}, sleep: async () => {}, spawn: (body) => { body(cx); }, stop_propagation() {}, timer: { every() {} }, focus_handle: () => ({ focus() {} }) };
const c = new Proxy({}, { get: (_t, k) => String(k) });
const space = (id, more = {}) => ({ id, name: id, folder: `/${id}`, machine: null, tabs: [], status: null, active: false, ...more });
const world = (globalThis.world = { packs: ["en.json", "ko.json"], pack: (name) => readFileSync(join(mod, "locales", name), "utf8"), shared: {}, log: [] });
await loadLocales();

let list;
beforeEach(async () => {
  Object.assign(world, {
    file: JSON.stringify({ list: [{ id: "a", name: "A" }, { id: "b", name: "B" }], of: { s1: "a" } }),
    writes: 0, shared: {}, log: [], agents: [], width: 268, spaces: [space("s1"), space("s2"), space("s3")],
  });
  list = new SpaceList({}, cx);
  await settle();
});
const saved = () => JSON.parse(world.file);

// The element with this id and those around it, inside out.
function trail(root, id, around = []) {
  const node = root?.node;
  if (!node) return null;
  if (node.id === id) return [node, ...around];
  for (const kid of node.kids) {
    const found = trail(kid, id, [node, ...around]);
    if (found) return found;
  }
  return null;
}
const text = (x) => (x?.node ?? x)?.kids ? (x.node ?? x).kids.map(text).join(" ") : String(x ?? "");
const event = (y) => ({ position: { x: 0, y }, pressed_button: "left", local_position: { x: 0, y: 20 }, bounds: { x: 0, y: 0, width: 200, height: 30 } });
const fire = (id, name, e) => { for (const node of trail(list.render(c), id)) node.on[name]?.(e, cx); };

// Presses on one row, moves the pointer over others, and lets go on the last.
async function drag(from, ...over) {
  fire(from, "on_mouse_down:left", event(0));
  for (const id of over) {
    fire(id, "on_mouse_move", event(40));
    list.render(c).node.on.on_window_mouse_move(event(40), cx);
  }
  fire(over.at(-1) ?? from, "on_mouse_up:left", event(40));
  await settle();
}

test("only a press that stays put is a click", async () => {
  await drag("folder-a");
  assert.equal(saved().list[0].folded, true);
  await drag("space-s2");
  assert.deepEqual(world.log, [["space.select", { id: "s2" }]]);
});

test("a row put back where it was does nothing", async () => {
  await drag("folder-a", "folder-a");
  await drag("folder-a", "folder-b", "folder-a");
  await drag("space-s2", "space-s2");
  await drag("space-s2", "space-s3", "space-s2");
  assert.deepEqual([world.writes, world.log], [0, []]);
});

test("a real drag still files, orders and reorders", async () => {
  await drag("space-s2", "folder-b");
  assert.equal(saved().of.s2, "b");
  await drag("space-s3", "space-s1");
  assert.equal(saved().of.s3, "a");
  assert.deepEqual(world.log, [["space.move", { id: "s3", index: 2 }]]);
  await drag("folder-a", "folder-b");
  assert.deepEqual(saved().list.map((f) => f.id), ["b", "a"]);
});

test("a hand that shakes on the edge of a row moves nothing", async () => {
  fire("space-s2", "on_mouse_down:left", event(0));
  fire("space-s3", "on_mouse_move", event(2));
  fire("space-s3", "on_mouse_up:left", event(2));
  await settle();
  assert.deepEqual([world.writes, world.log], [0, []]);
});

test("two folders made in the same millisecond are two folders", async (t) => {
  t.mock.method(Date, "now", () => 1766700000000);
  t.mock.method(Math, "random", () => 0.5);
  const editors = ["One", "Two"].map((name, i) => {
    const editor = new FolderEditor({ space: `s${i + 2}`, overlay: name });
    editor.name.set_value(name);
    return editor;
  });
  for (const editor of editors) editor.save(cx);
  await settle();
  const made = saved().list.slice(2);
  assert.deepEqual(made.map((f) => f.name).sort(), ["One", "Two"]);
  assert.equal(new Set(saved().list.map((f) => f.id)).size, 4);
  assert.deepEqual(["s2", "s3"].map((id) => made.find((f) => f.id === saved().of[id]).name), ["One", "Two"]);
  assert.deepEqual(world.log.map(([what]) => what), ["close", "close"]);
});

// The least width an element can shrink to; text that may be cut needs none.
const letters = (s, size) => [...s].reduce((sum, ch) => sum + size * (ch > "\u1100" ? 0.95 : 0.58), 0);
function least(x, size = 13) {
  const node = x?.node;
  if (!node) return letters(String(x ?? ""), size);
  const { set, kids, tag } = node;
  if (set.absolute) return 0;
  const own = set.text_size ?? size, pad = (set.pl ?? set.px ?? 0) + (set.pr ?? set.px ?? 0) + (set.ml ?? 0);
  if (set.size !== undefined || set.w !== undefined || tag === "svg") return (set.size ?? set.w ?? 0) + (set.ml ?? 0);
  if (set.min_w !== undefined && !set.flex_none) return set.min_w + (set.ml ?? 0);
  const inside = kids.filter((k) => !k?.node?.set.absolute).map((k) => least(k, own));
  return pad + (tag === "h" ? inside.reduce((a, b) => a + b, 0) + (set.gap ?? 0) * Math.max(0, inside.length - 1) : Math.max(0, ...inside));
}

test("states and counts fit from 160 px on", () => {
  const long = "A very long name that has to be cut";
  world.spaces = [
    space("s1", { name: long, status: "blocked" }), space("w1", { name: long, status: "working", folder: "/w1" }), space("s4", { name: long, status: "done" }),
    space("bot", { name: long, status: "blocked", folder: "/me/.config/herdr-extender/bots/one" }), space("s5", { name: long, status: "blocked" }),
  ];
  world.agents = world.spaces.flatMap((s) => Array.from({ length: 12 }, () => ({ space: s.id, status: s.status })));
  world.shared["herdr-extender.folders"] = { list: [{ id: "a", name: long }, { id: "b", name: long, folded: true }], of: { s1: "a", w1: "a", s5: "b" } };
  const info = { name: "some-long-repo", branch: "some/long-branch", ahead: 12, behind: 34, repo: "r", linked: false };
  for (const s of world.spaces) { list.shown.add(s.id); list.git[JSON.stringify([null, s.folder])] = { ...info, linked: s.id === "w1" }; }
  for (const code of ["en", "ko"]) {
    setLanguage(code);
    for (const width of [160, 180, 259, 260, 268, 318]) {
      world.width = width;
      const root = list.render(c);
      for (const id of ["space-s1", "space-w1", "space-s4", "space-bot", "folder-a", "folder-b"]) {
        const [node] = trail(root, id), room = width - 16;
        assert.ok(least({ node }) <= room, `${code} ${id} needs ${Math.ceil(least({ node }))} of ${room}`);
        const said = id === "folder-b" ? /! .*1\s+1$/ : id === "folder-a" ? /2$/ : /12$/;
        assert.match(text({ node }), said);
        // Without room for the words, the tooltip has them.
        if (width < 260 && id !== "folder-a") assert.match(node.set.tooltip, code === "en" ? /Needs you|Working|Done/ : /답 대기|작업 중|완료/);
      }
    }
    assert.match(text(root()), code === "en" ? /Needs you 12/ : /내 답 대기 12/);
  }
  function root() { return list.render(c); }
});
