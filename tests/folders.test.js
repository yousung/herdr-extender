// Run by test_layout.py, next to copies of the mod's files.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { beforeEach, test } from "node:test";
import { app } from "herdr";
import * as f from "./folders.js";

const ROOT = "/home/me/.config/herdr-extender/bots/";
const data = () => ({ list: [{ id: "a", name: "A", icon: "x" }, { id: "b", name: "B", match: "~/b" }, { id: "c", name: "C" }], of: { s1: "a", s2: "b", s3: "gone" }, extra: 1 });
const row = (id) => ({ w: { id } });
const saved = () => JSON.parse(app.file);
const ids = (rows) => rows.map((r) => r.w.id);

beforeEach(() => Object.assign(app, { file: null, shared: {}, spaces: [], ran: [], said: [], writes: 0, before: null, slow: null }));

// Bots, another machine, a space that is gone, an unknown folder, rules, worktrees in and out of their checkout's folder.
const everything = () => ({
  all: [["w1"], ["s1"], ["bot", `${ROOT}one`], ["vps/s1", null, "vps"], ["w2"], ["s2"], ["s3"], ["s4"], ["s5"]].map(([id, folder = `/${id}`, machine = null]) => ({ id, folder, machine })),
  file: { ...data(), of: { s2: "b", s1: "a", w1: "a", closed: "a", bot: "a", "vps/s1": "a", s3: "gone", s5: "" } },
});

test("a folder has the spaces the file puts there, in Herdr's order, and reading writes nothing", async () => {
  const { all, file } = everything(), bots = f.botSpaces(all, ROOT);
  app.file = JSON.stringify(file);
  await f.readFolders();
  const inside = (id) => f.members(f.folders(), all, bots, id).map((s) => s.id);
  assert.deepEqual([inside("a"), inside("b"), inside("c")], [["w1", "s1"], ["s2"], []]);
  const shown = f.arrange(all.filter((s) => !s.machine).map((w) => ({ w })), f.folders(), bots);
  assert.deepEqual(shown.folders.map((g) => ids(g.rows)), [["w1", "s1"], ["s2"], []]);
  assert.deepEqual([ids(shown.bots), ids(shown.rest)], [["bot"], ["w2", "s3", "s4", "s5"]]);
  assert.equal(app.writes, 0);
});

test("a bot's spaces are those made in a bot's folder on this computer", () => {
  const all = [["x", `${ROOT}one`, "vps"], ["y", `${ROOT}one`], ["z", `${ROOT}one`], ["q", `${ROOT}one/deeper`], ["r", ROOT], ["n", null], ["t", `${ROOT}two/`], ["u", `${ROOT}two//`], ["v", `${ROOT}Two`], ["o", `/other${ROOT}one`]];
  assert.deepEqual([...f.botSpaces(all.map(([id, folder, machine = null]) => ({ id, folder, machine })), ROOT)], ["y", "z", "t", "u"]);
});

test("however its path is written, a bot's folder is the one the command takes it for", () => {
  const cases = JSON.parse(readFileSync(new URL("./bot_paths.json", import.meta.url), "utf8")); // test_layout.py has the command's side.
  for (const [folder, bot] of cases) assert.equal(f.botSpaces([{ id: "s", folder, machine: null }], ROOT).has("s"), bot !== null, folder);
});

test("only a color that is one is drawn", () => {
  const c = { dim: "#111111" };
  assert.deepEqual(["ansi4", "#A1b2c3"].map((x) => f.paint(c, x)), ["#5b8def", "#A1b2c3"]);
  for (const other of ["mauve", "constructor", "toString", "__proto__", "", null, undefined, 4, ["ansi4"], ["#a1b2c3"], {}]) assert.equal(f.paint(c, other), c.dim);
});

test("the most urgent state and how many have it", () => {
  assert.deepEqual(f.mostUrgent(["idle", "working", "done", null, "done"]), { state: "done", count: 2 });
  assert.deepEqual(f.mostUrgent(["done", "blocked"]), { state: "blocked", count: 1 });
  assert.equal(f.mostUrgent([null]), null);
});

test("where a space lands: counted without it, from 1", () => {
  const all = ["a", "b", "c", "d"], put = (id, to, after) => f.landing(all, id, to, after);
  assert.deepEqual([put("a", "c", false), put("a", "c", true), put("d", "b", false), put("d", "b", true), put("a", "d", true)], [2, 3, 2, 3, 4]);
  assert.deepEqual([put("a", "b", false), put("b", "a", true), put("a", "a", true), put("a", "x", true), put("x", "a", true)], [null, null, null, null, null]);
});

test("drops: into a folder, out of it, and a folder before or after another", () => {
  assert.deepEqual(f.putSpace(data(), "s4", "a").of, { s1: "a", s2: "b", s3: "gone", s4: "a" });
  assert.equal(f.putSpace(data(), "s1", null).of.s1, "");
  const same = data();
  assert.equal(f.putSpace(same, "s1", "gone"), same);
  const order = (...args) => f.moveFolder(data(), ...args).list.map((x) => x.id).join("");
  assert.deepEqual([order("a", "c", true), order("a", "c", false), order("c", "a", false), order("a", "a", true), order("a", "gone", true)], ["bca", "bac", "cab", "abc", "abc"]);
});

test("deleting a folder lets its spaces go", () => {
  const left = f.removeFolder(data(), "a");
  assert.deepEqual([left.list.map((x) => x.id), left.of], [["b", "c"], { s2: "b", s3: "gone" }]);
});

test("a change keeps the fields it doesn't know", async () => {
  app.file = JSON.stringify(data());
  assert.equal(await f.changeFolders((d) => f.setFolder(d, "a", { folded: true })), null);
  assert.deepEqual(saved().list[0], { id: "a", name: "A", icon: "x", folded: true });
  assert.deepEqual([saved().list[1].match, saved().extra, typeof saved().at], ["~/b", 1, "number"]);
  app.file = JSON.stringify({ ...data(), at: 9e15 });
  await f.changeFolders((d) => f.moveFolder(d, "a", "b", true));
  assert.equal(saved().at, 9e15 + 1);
  assert.deepEqual(f.folders(), saved());
});

test("no file means no folders, and the first change makes it", async () => {
  await f.readFolders();
  assert.deepEqual([f.folders().list, f.foldersBroken(), app.writes], [[], false, 0]);
  await f.changeFolders((d) => f.addFolder(d, { id: "n", name: "N" }));
  assert.equal(saved().list[0].id, "n");
});

test("a file that can't be used is never written over", async () => {
  const twice = JSON.stringify({ list: [{ id: "a" }, { id: "a" }], of: {} });
  for (const bad of ["", "{", "[]", "null", "{}", '{"list": []}', '{"of": {}}', '{"list": "x", "of": {}}', '{"list": [1], "of": {}}', '{"list": [{"id": ""}], "of": {}}', '{"list": [], "of": []}', '{"list": [], "of": {"s": 1}}', twice, new Error("not UTF-8")]) {
    Object.assign(app, { file: bad, shared: {} });
    assert.ok(await f.changeFolders((d) => f.addFolder(d, { id: "n" })));
    assert.deepEqual([app.file, app.writes, f.foldersBroken(), f.folders().list], [bad, 0, true, []]);
  }
  app.file = JSON.stringify(data());
  await f.readFolders();
  assert.equal(f.foldersBroken(), false);
});

test("two screens at once: both changes stay", async () => {
  app.file = JSON.stringify(data());
  await Promise.all([f.changeFolders((d) => f.setFolder(d, "a", { name: "New" })), f.changeFolders((d) => f.setFolder(d, "a", { color: "ansi4" })), f.changeFolders((d) => f.putSpace(d, "s4", "b"))]);
  assert.deepEqual([saved().list[0].name, saved().list[0].color, saved().of.s4], ["New", "ansi4", "b"]);
});

test("a read that began before a later write or read isn't shown", async () => {
  const slowRead = () => {
    let end;
    app.slow = () => new Promise((done) => { end = done; });
    const read = f.readFolders();
    app.slow = null;
    return async () => { end(); await read; };
  };
  app.file = JSON.stringify(data());
  let finish = slowRead();
  await f.changeFolders((d) => f.setFolder(d, "a", { name: "Fresh" }));
  await finish();
  assert.deepEqual([f.folders().list[0].name, f.folders()], ["Fresh", saved()]);
  app.before = () => { finish = slowRead(); }; // While it is being written.
  await f.changeFolders((d) => f.setFolder(d, "a", { name: "Fresher" }));
  app.before = null;
  await finish();
  assert.equal(f.folders().list[0].name, "Fresher");
  finish = slowRead();
  app.file = JSON.stringify(f.setFolder(data(), "a", { name: "Elsewhere" }));
  await f.readFolders();
  await finish();
  assert.equal(f.folders().list[0].name, "Elsewhere");
  app.file = "{";
  finish = slowRead();
  app.file = JSON.stringify(data());
  await f.readFolders();
  await finish();
  assert.equal(f.foldersBroken(), false);
});

test("a folder or space that is gone by then stays gone", async () => {
  app.spaces = [{ id: "s4" }];
  app.file = JSON.stringify(data());
  app.before = () => { app.before = null; app.file = JSON.stringify(f.removeFolder(data(), "a")); };
  await f.changeFolders(f.filing("s4", "a"));
  assert.deepEqual([saved().list.length, saved().of], [2, { s2: "b", s3: "gone" }]);
  await f.changeFolders(f.filing("closed", "b"));
  assert.equal(saved().of.closed, undefined);
});

test("nothing to do writes nothing, and a change that never lands says why", async () => {
  app.file = JSON.stringify(data());
  await f.changeFolders((d) => f.setFolder(d, "gone", { name: "x" }));
  assert.equal(app.writes, 0);
  let n = 0;
  app.before = () => { app.file = JSON.stringify({ ...data(), n: n++ }); };
  assert.equal(await f.saveFolders((d) => f.removeFolder(d, "a")), false);
  assert.deepEqual([app.said, saved().list.length, n], [["folders.conflict"], 3, 3]);
  app.before = () => { throw new Error("disk full"); };
  assert.equal(await f.changeFolders((d) => f.removeFolder(d, "a")), "folders.unsaved");
  assert.equal(f.folders().list.length, 3);
});
