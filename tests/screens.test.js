// The bot and routine screens, on the made-up app.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  Screen, Bots, BotsToggle, BotEditor, Editor, Output, runWindow, openRun, WorkFolder, makeSpace, runDetail, cx,
  settle, now, at, bot, space, live, job, task, routine, c, w, said, later, panel, again, sent,
} from "./made_up_app.js";

test("unsaved text outlives refreshes and closing, and a changed file is never saved over unasked", async () => {
  const file = `${at("b1")}/SOUL.md`;
  w().files[file] = "one";
  const p = await panel(), d = p.texts["SOUL.md"];
  assert.deepEqual([d.state.value(), p.texts["MEMORY.md"].base], ["one", null]);
  d.set("mine");
  await again(p);
  assert.deepEqual([d.state.value(), d.clash], ["mine", false]);
  const other = await panel();
  assert.equal(other.texts["SOUL.md"].state.value(), "mine");
  w().files[file] = "two"; // Not seen yet when it is saved.
  p.saveText("SOUL.md", cx);
  await settle();
  p.render(c);
  assert.deepEqual([w().files[file], d.state.value(), d.base, d.clash], ["two", "mine", "two", true]);
  w().files[file] = "three"; // Changed once more after the question: asked again.
  p.saveText("SOUL.md", cx);
  await settle();
  assert.deepEqual([w().files[file], d.base, d.clash], ["three", "three", true]);
  p.saveText("SOUL.md", cx);
  await settle();
  assert.deepEqual([w().files[file], d.dirty, d.clash], ["mine", false, false]);
  assert.equal(w().files[`${at("b1")}/MEMORY.md`], undefined);
});

test("text typed while saving stays unsaved, and a failed write is no clash", async () => {
  const p = await panel(), d = p.texts["MEMORY.md"], file = `${at("b1")}/MEMORY.md`;
  d.set("first");
  w().onWrite = () => d.set("first and more");
  p.saveText("MEMORY.md", cx);
  await settle();
  assert.deepEqual([w().files[file], d.base, d.state.value(), d.dirty], ["first", "first", "first and more", true]);
  w().onWrite = () => { throw new Error("read-only"); };
  p.saveText("MEMORY.md", cx);
  await settle();
  assert.deepEqual([d.clash, d.state.value(), said("notify").length], [false, "first and more", 1]);
  d.set("first");
});

test("a file that can't be read is not saved over", async () => {
  const file = `${at("b1")}/SOUL.md`;
  w().files[file] = new Error("too large");
  const p = await panel(), d = p.texts["SOUL.md"];
  p.saveText("SOUL.md", cx);
  await settle();
  assert.deepEqual([d.unread, w().files[file] instanceof Error, p.busy], [true, true, undefined]);
});

test("an answer that comes late doesn't change what was chosen since", async () => {
  w().files[`${at("b1")}/SOUL.md`] = "one";
  w().files[`${at("b2")}/SOUL.md`] = "two";
  const p = await panel();
  p.refresh(cx);
  p.show("b2");
  p.refresh(cx);
  await settle();
  assert.deepEqual([p.id, p.texts["SOUL.md"].state.value()], ["b2", "two"]);
});

test("a failed refresh keeps what was there", async () => {
  runs = [task("1", "waiting")];
  const p = await panel(), answer = w().command.bots;
  w().command.bots = { error: "core_failed" };
  await again(p);
  assert.ok(p.failed && p.checked && p.bot);
  assert.equal(p.tasks().length, 1);
  w().command.bots = answer;
  await again(p);
  assert.equal(p.failed, null);
});

test("when one list fails, the newer answer of the others wins over what was there", async () => {
  const job1 = { id: "j", bot: "b1" };
  runs = [task("1", "running"), task("2", "running"), job("j", "running", job1)];
  const p = await panel(), answer = w().command.runs;
  const state = () => [p.tasks().find((r) => r.id === "1"), p.open.find((r) => r.id === "1"), p.jobs[0]].map((r) => [r.state, r.detail]);
  runs = [task("1", "waiting", { detail: "Which one?" }), task("2", "running"), job("j", "waiting", { ...job1, detail: "May I?" })];
  w().command.runs = (args) => (args.includes("--open") ? answer(args) : { error: "bad_file" });
  await again(p);
  assert.ok(p.failed && w().ids.includes("task-1-go"));
  assert.deepEqual(state(), [["waiting", "Which one?"], ["waiting", "Which one?"], ["waiting", "May I?"]]);
  runs = [task("1", "done", { ended: now }), task("2", "running"), job("j", "done", { ...job1, ended: now })];
  w().command.runs = (args) => (args.includes("--open") ? { error: "bad_file" } : answer(args));
  await again(p);
  assert.deepEqual(state().map((x) => x[0]), ["done", "done", "done"]);
  assert.equal(p.tasks().length, 2);
});

test("every waiting task counts, however old, and routines are not among them", async () => {
  runs = [...Array.from({ length: 101 }, (_, i) => ({ ...task(`r${i}`, "waiting"), kind: undefined, routine: "r1" })), task("old", "waiting"), task("hand", "waiting", { bot: null, bot_name: null }), task("gone", "done", { bot: "b9", bot_name: "Nine" })];
  const badge = new BotsToggle({}, cx);
  await settle();
  assert.equal(badge.waiting, 2);
  w().command.runs = { error: "other" };
  badge.count(cx);
  await settle();
  assert.equal(badge.waiting, 2);
});

test("all sent work has every sender, and a bot only its own", async () => {
  runs = [task("1", "waiting"), task("2", "queued", { reason: "capacity" }), task("3", "done", { ended: now }), task("4", "waiting", { bot: null, bot_name: null }), task("5", "failed", { bot: "b9", bot_name: "Nine", reason: "folder_unset" })];
  const p = await panel();
  assert.deepEqual(p.tasks().map((r) => r.id), ["1", "2", "3"]);
  p.show("*");
  await again(p);
  assert.deepEqual(p.tasks().map((r) => r.id).sort(), ["1", "2", "3", "4", "5"]);
  assert.ok(w().ids.includes("task-2-cancel") && w().ids.includes("task-1-go") && !w().ids.includes("task-3-cancel"));
});

test("which bot is shown: the new one, what was shown, one that waits, the first", async () => {
  const bots = new Bots({ overlay: "o" }, cx);
  await settle();
  bots.render(c);
  const first = bots.panel.id;
  assert.equal(new Bots({ overlay: "o" }, cx).pick([bot("x1", "X"), bot("x2", "Y")], [task("1", "waiting", { bot: "x2" })]), "x2");
  // Made elsewhere, while the form here was given up or its bot wasn't made.
  const form = async (name) => { bots.make(); const e = new BotEditor({ ...said("open").at(-1)[1], overlay: "f" }, cx); await settle(); e.set({ name }); return e; };
  (await form("Never")).close();
  data.bots.unshift(bot("a1", "Elsewhere"));
  await again(bots.panel);
  assert.equal(bots.panel.id, first);
  w().command["bot-save"] = { error: "bad_name" };
  (await form("Bad")).save(cx);
  await settle();
  data.bots.unshift(bot("a2", "Elsewhere"));
  await again(bots.panel);
  assert.equal(bots.panel.id, first);
  w().command["bot-save"] = () => { data.bots.unshift(bot("b0", "New")); return { id: "b0" }; };
  (await form("New")).save(cx);
  await settle();
  await again(bots.panel);
  assert.equal(bots.panel.id, "b0");
  // Another of that name was made elsewhere while the form was open. The answer says which one is ours.
  const e = await form("Twin");
  data.bots.unshift(bot("a3", "Twin", { permission: "full" }));
  await again(bots.panel);
  w().command["bot-save"] = () => { data.bots.push(bot("z1", "Twin")); return { id: "z1" }; };
  e.save(cx);
  await settle();
  await again(bots.panel);
  await again(bots.panel);
  assert.equal(bots.panel.id, "z1");
  // Without an answer, the one of that name that is new since then, when there is only one.
  const lose = async (...made) => {
    const e = await form("Lost");
    data.bots.unshift(bot(`a${data.bots.length}`, "Lost"));
    w().command["bot-save"] = () => { data.bots.unshift(...made.map((x) => bot(...x))); return { error: "core_failed" }; };
    e.save(cx);
    await settle();
    await again(bots.panel);
    e.drop();
    return bots.panel.id;
  };
  assert.equal(await lose(), "z1");
  assert.equal(await lose(["l1", "Lost"], ["l0", "Other"]), "l1");
  assert.equal(await lose(["l2", "Lost"], ["l3", "Lost"]), "l1");
  data.bots = [bot("b0", "New"), bot("b1", "One"), bot("b2", "Two")];
  bots.panel.show("b0");
  await again(bots.panel);
  data.bots.shift();
  await again(bots.panel);
  assert.ok(["b1", "b2"].includes(bots.panel.id));
  data.bots = [];
  runs = [task("1", "done")];
  await again(bots.panel);
  bots.render(c);
  assert.equal(bots.panel.id, null);
  assert.ok(w().ids.includes("bot-*"));
});

test("routines and bots take each other's place and stay as they were", async () => {
  const screen = new Screen({ overlay: "o" }, cx);
  await settle();
  screen.search.set_value("words");
  screen.render(c);
  screen.swap(cx);
  await settle();
  const bots = screen.front;
  screen.render(c);
  bots.panel.toRoutines(cx);
  screen.render(c);
  assert.deepEqual([screen.front, screen.only, screen.search.value()], [null, `bot:${bots.panel.id}`, "words"]);
  screen.search.set_value("");
  assert.deepEqual(screen.shown().map((r) => r.target), ["bot:b1"]);
  screen.swap(cx);
  assert.equal(screen.front, bots);
  const alone = new Bots({ overlay: "o" }, cx);
  await settle();
  alone.swap(cx);
  await settle();
  alone.render(c);
  alone.front.swap(cx);
  assert.equal(alone.front, null);
  assert.equal(said("open").length, 0);
});

test("a chat is made once, by the id the app answers, with the panel on its left", async () => {
  let release;
  const p = await panel(), wait = new Promise((r) => { release = r; });
  w().app = async (name) => {
    if (name === "space.new") {
      await wait;
      w().spaces.push(live("other", { folder: at("b1") })); // Made by someone else at the same moment.
      w().spaces.push(live("new", { tabs: [{ id: "t1" }] }));
      w().panes.push({ pane: "x", tab: "tx", terminal: "tx1" }, { pane: "p1", tab: "t1", terminal: "a1" });
      w().agents.push({ address: "a1", space: "new", tab: "t1", pane: "p1", app: "claude-code" });
      w().focused = { tab: "elsewhere" };
      return { space: "new", tab: "t1", terminal: "a1" };
    }
    w().panes.push({ pane: "p2", tab: "t1", terminal: null });
    return { pane: "p2", terminal: null };
  };
  w().clicks["open-chat"]({}, cx);
  w().clicks["open-chat"]({}, cx);
  await settle();
  p.render(c);
  release();
  await settle();
  assert.deepEqual(said("app").map((x) => x.slice(1)), [
    ["space.new", { name: "One", folder: at("b1"), argv: ["claude"], machine: "" }],
    ["pane.split", { direction: "right", pane: "p1", mod: "herdr-extender", props: { role: "bot", id: "b1" } }],
  ]);
  assert.deepEqual(said("pane.swap")[0][1], { pane: "p2", target: "p1" });
  assert.equal(said("pane.focus").length, 0); // The person went to another tab.
  assert.deepEqual(said("close"), [["close", "o"]]);
});

test("a chat that is there is gone to, and nothing is made when that isn't sure", async () => {
  w().spaces.push(live("bs", { folder: at("b1") }));
  data.bots[0].space = "bs";
  const click = async () => { w().log = []; w().ids = []; w().clicks = {}; await panel(); w().clicks["open-chat"]?.({}, cx); await settle(); return w().log.map((x) => x[0] === "app" ? x[1] : x[0]); };
  w().agents = [{ address: "a1", space: "bs", tab: "t1", pane: "p1", app: "claude-code" }];
  assert.deepEqual(await click(), ["pane.focus", "close"]);
  w().agents.push({ address: "a2", space: "bs", tab: "t2", pane: "p3", app: "codex" });
  assert.deepEqual(await click(), ["space.select", "close"]);
  w().agents = [{ address: "a1", space: "bs", tab: "t1", pane: "p1", app: "claude-code" }];
  w().terminals = [{ address: "a1", labels: { "herdr-extender.routine": "r1" } }]; // Only a routine's.
  assert.deepEqual(await click(), ["tab.new", "notify"]);
  data.bots[0].space_error = "ambiguous";
  assert.deepEqual(await click(), []);
  data.bots[0].space_error = null;
  data.core_error = "down";
  assert.deepEqual(await click(), []);
});

test("a space whose making got no answer isn't made again", async () => {
  w().app = async () => { throw new Error("timeout"); };
  assert.equal((await makeSpace({ name: "x" })).error, "start_unknown");
  assert.equal(said("app").length, 1);
  w().program = "";
  assert.equal((await makeSpace({ name: "x" })).error, "no_app");
});

test("only a window that is surely the run's is gone to", async () => {
  const here = { "herdr.space": "s1", "herdr.tab": "tab-s1" }, labels = { ...here, "herdr-extender.routine": "_sent", "herdr-extender.run": "1" };
  w().panes = [{ pane: "p", tab: "tab-s1", terminal: "a1" }];
  const check = async (run, facts) => { w().facts = { a1: { state: "live", labels, created_ms: 5, ...facts } }; return await runWindow({ ...task("1", "running", { terminal: "a1" }), ...run }) === "a1"; };
  assert.equal(await check({}, {}), true);
  assert.equal(await check({ created_ms: 5 }, {}), true);
  assert.equal(await check({ created_ms: 4 }, {}), false);
  assert.equal(await check({}, { labels: { ...labels, "herdr-extender.run": "2" } }), false);
  assert.equal(await check({ kind: undefined, routine: undefined }, { labels: {} }), false);
  assert.equal(await check({ kind: undefined, routine: "r1" }, { labels: { "herdr-extender.routine": "r1" } }), true);
  assert.equal(await check({ owned: false, created_ms: 5 }, { labels: here }), true);
  assert.equal(await check({ owned: false }, { labels: here }), false);
  assert.equal(await check({}, { state: "exited" }), false);
  w().panes = [];
  assert.equal(await check({}, {}), false);
});

test("what a click on a task opens", async () => {
  const labels = { "herdr.space": "s1", "herdr.tab": "tab-s1", "herdr-extender.routine": "_sent", "herdr-extender.run": "1" };
  w().panes = [{ pane: "p", tab: "tab-s1", terminal: "a1" }];
  w().facts = { a1: { state: "live", labels, created_ms: 5 } };
  const click = async (state, more = {}) => { w().log = []; openRun(task("1", state, { terminal: "a1", ...more }), "o", cx); await settle(); return w().log.map((x) => x[0]); };
  assert.deepEqual(await click("waiting"), ["pane.focus", "close"]);
  assert.deepEqual(await click("running", { phase: "active" }), ["pane.focus", "close"]);
  assert.deepEqual(await click("running", { phase: "starting" }), ["open"]);
  assert.deepEqual(await click("queued", { terminal: null }), ["open"]);
  assert.deepEqual(await click("done"), ["open"]);
  assert.deepEqual(await click("done", { owned: false, created_ms: 5 }), ["pane.focus", "close"]);
  assert.deepEqual(await click("waiting", { terminal: "gone" }), ["open"]);
});

test("the record of a task", async () => {
  const show = async (run) => { runs = [run]; w().ids = []; w().calls = []; const o = new Output({ run, overlay: "o" }, cx); await settle(); o.render(c); return o; };
  const queued = await show(task("1", "queued", { reason: "folder_busy" }));
  assert.ok(w().ids.includes("output-cancel") && !w().calls.some((x) => x[0] === "output"));
  w().command.cancel = { error: "already_started" };
  queued.cancel(cx);
  await settle();
  queued.render(c);
  assert.ok(queued.refused);
  await show(task("1", "failed", { reason: "folder_unset", ended: now }));
  assert.ok(w().ids.includes("output-folder"));
  w().command.output = { error: "bad_file" };
  const failed = await show(task("1", "done", { ended: now }));
  assert.ok(failed.problem && w().ids.includes("output-again"));
  w().command.output = { output: null };
  assert.equal((await show(task("1", "done", { ended: now, owned: false, output_source: "session" }))).text, "");
});

test("a detail that is a code is put in words", () => {
  assert.equal(runDetail({ state: "done", reason: null, detail: "output_unavailable" }), "reason.output_unavailable");
  assert.ok(runDetail({ state: "failed", reason: "timeout", detail: "still_working" }).endsWith("reason.not_stopped"));
  assert.equal(runDetail({ state: "done", reason: null, detail: "window_kept" }), "reason.window_kept");
  assert.equal(runDetail({ state: "waiting", reason: null, detail: "Which one?" }), "Which one?");
  // Of a routine it is how many times were missed; a bot's job says why.
  assert.equal(runDetail({ state: "missed", reason: null, detail: "3" }), "");
  assert.equal(runDetail({ kind: "bot_job", state: "missed", reason: "core_unavailable", detail: "" }), "error.other (core_unavailable)"); // No words are loaded here.
});

test("a working folder: chosen, taken from the space, cleared only when asked", async () => {
  data.spaces[0].work_folder = "/me/work";
  const open = async (id = "s1") => { const f = new WorkFolder({ space: id, overlay: "o" }, cx); await settle(); f.render(c); return f; };
  const sent = () => w().calls.filter((x) => x[0] === "space-folder").map((x) => x.slice(1));
  w().command["space-folder"] = { id: "s1" };
  const f = await open();
  assert.equal(f.path.value(), "~/work");
  f.path.set_value("~/typed");
  w().clicks["work-browse"]({}, cx); // Nothing picked.
  await settle();
  assert.equal(f.path.value(), "~/typed");
  f.save(cx, "");
  assert.ok(f.problem && !sent().length);
  w().clicks["work-here"]({}, cx);
  await settle();
  assert.deepEqual([sent(), said("close").length], [[["s1", "/src/s1"]], 1]);
  const g = await open();
  w().clicks["work-clear"]({}, cx);
  g.render(c);
  assert.equal(sent().length, 1);
  w().clicks["work-clear-yes"]({}, cx);
  await settle();
  assert.deepEqual(sent()[1], ["s1", ""]);
  data.spaces[1].bot = "b1";
  for (const id of ["s2", "gone"]) assert.ok((await open(id)).problem);
  data.spaces_error = "bad";
  assert.equal((await open()).space, null);
});

test("deleting a bot a routine uses names the routine", async () => {
  const p = await panel();
  w().command["bot-delete"] = { error: "bot_in_use", detail: "Daily" };
  w().clicks["bot-menu"]({}, cx);
  p.render(c);
  w().clicks["bot-trash"]({}, cx);
  p.render(c);
  w().clicks["delete-yes"]({}, cx);
  await settle();
  p.render(c);
  assert.deepEqual([p.inUse, p.sure], ["Daily", false]);
  data.bots.shift();
  await again(p);
  assert.equal(p.bot, undefined);
});

test("a new bot needs a name and is made once, in the language shown", async () => {
  const e = new BotEditor({ overlay: "o" }, cx);
  e.save(cx);
  assert.equal(w().calls.length, 0);
  w().command["bot-save"] = { id: "n" };
  e.name.set_value("  New ");
  e.save(cx);
  e.save(cx);
  await settle();
  assert.deepEqual(sent("bot-save"), [['{"name":"New","agent":"claude"}', "--language", "en"]]);
});

test("a routine's target: spaces, bots, and one that is gone", async () => {
  data.spaces.push(space("bs", { bot: "b1" }));
  const open = async (target) => { w().command.list = { routines: [routine("r1", target)], spaces: data.spaces, core_error: null }; const e = new Editor({ id: "r1", overlay: "o" }, cx); await settle(); e.render(c); return e; };
  const e = await open("space:s1");
  assert.deepEqual(e.targets.map((x) => x.key), ["space:s1", "space:s2", "bot:b1", "bot:b2"]);
  e.pickTarget(e.targets[2]);
  assert.equal(e.folder.value(), "~/typed");
  w().ids = [];
  e.render(c);
  assert.ok(w().ids.includes("folder-bot"));
  e.folder.set_value("");
  e.pickTarget(e.targets[2]);
  assert.equal(e.folder.value(), "~/.config/herdr-extender/bots/b1");
  e.pickTarget(e.targets[0]);
  assert.equal(e.folder.value(), "/src/s1");
  const gone = await open("bot:b9");
  assert.deepEqual([gone.values.target, gone.targets[0].key, gone.folder.value()], ["bot:b9", "bot:b9", "~/typed"]);
  w().command.bots = { error: "other" };
  assert.deepEqual((await open("space:s1")).targets.map((x) => x.key), ["space:s1", "space:s2", "space:bs"]);
});

test("a folder's color may be a name, a code, none or unknown", async () => {
  data.folders = ["ansi4", "#ff8800", null, "mauve", 7].map((color, i) => ({ id: `f${i}`, name: `F${i}`, color, spaces: [`c${i}`] }));
  data.spaces.push(...data.folders.map((f, i) => space(`c${i}`, { folder_id: f.id })));
  await panel();
  for (const f of data.folders) assert.ok(w().ids.includes(`group-${f.id}`));
});

test("the panel is only put beside a chat that is where it was made", async () => {
  data.bots[0].space = "bs";
  w().spaces.push(live("bs", { folder: at("b1"), tabs: [{ id: "t1" }] }), live("else", { tabs: [{ id: "t9" }] }));
  const open = async (answer, tab, split = tab) => {
    Object.assign(w(), { log: [], panes: [{ pane: "p1", tab, terminal: "a1" }], agents: [], focused: { tab } });
    w().app = async (name) => {
      if (name === "tab.new") return answer;
      w().panes = [{ pane: "p1", tab: split, terminal: "a1" }, { pane: "p2", tab, terminal: null }];
      return { pane: "p2" };
    };
    await panel();
    w().clicks["open-chat"]({}, cx);
    await settle();
    return w().log.map((x) => x[0] === "app" ? x[1] : x[0]);
  };
  const made = { space: "bs", tab: "t1", terminal: "a1" };
  assert.deepEqual(await open(made, "t9"), ["tab.new", "notify"]);
  assert.deepEqual(await open({ ...made, tab: "t9", space: "else" }, "t9"), ["tab.new", "notify"]);
  assert.deepEqual(await open({ ...made, tab: undefined }, "t1"), ["tab.new", "notify"]);
  assert.deepEqual(await open(made, "t1", "t9"), ["tab.new", "pane.split", "close"]); // Moved while it was split.
  assert.deepEqual(await open(made, "t1"), ["tab.new", "pane.split", "pane.swap", "pane.focus", "close"]);
});

test("a panel nobody types in leaves another's unsaved text alone", async () => {
  const file = `${at("b1")}/MEMORY.md`;
  w().files[file] = "one";
  const [mine, other] = [await panel(), await panel()];
  mine.texts["MEMORY.md"].set("mine");
  w().files[file] = "theirs";
  await again(other);
  assert.equal(other.texts["MEMORY.md"].state.value(), "theirs");
  mine.show("b2");
  mine.show("b1");
  await again(mine);
  const d = mine.texts["MEMORY.md"];
  assert.deepEqual([d.state.value(), d.base, d.clash], ["mine", "theirs", true]);
  // A copy of an older text doesn't replace a newer one, nor take it away.
  const older = await panel();
  d.set("mine, longer");
  w().files[file] = "theirs again";
  await again(older);
  older.texts["MEMORY.md"].set("theirs again");
  assert.equal((await panel()).texts["MEMORY.md"].state.value(), "mine, longer");
  d.set(d.base);
  assert.equal((await panel()).texts["MEMORY.md"].state.value(), "theirs again");
});

test("nothing is written for a bot that is gone, and its unsaved text stays in sight", async () => {
  const file = `${at("b1")}/MEMORY.md`;
  w().files[file] = "one";
  const bots = new Bots({ overlay: "o" }, cx);
  await settle();
  bots.panel.show("b1");
  await again(bots.panel);
  bots.panel.texts["MEMORY.md"].set("mine");
  const answer = w().command.bots;
  w().command.bots = { error: "core_failed" };
  bots.panel.saveText("MEMORY.md", cx);
  await settle();
  assert.deepEqual([w().files[file], said("notify").length], ["one", 1]);
  w().command.bots = answer;
  data = { ...data, bots: [bot("b2", "Two")] };
  bots.panel.saveText("MEMORY.md", cx);
  await settle();
  w().ids = [];
  bots.render(c);
  assert.deepEqual([w().files[file], bots.panel.id, bots.panel.bot, bots.panel.busy], ["one", "b1", undefined, false]);
  assert.ok(w().ids.includes("left-MEMORY.md") && !w().ids.includes("left-SOUL.md"));
  bots.panel.texts["MEMORY.md"].set("one");
  await again(bots.panel);
  assert.equal(bots.panel.id, "b2");
});

test("a task's window that was moved elsewhere is not gone to", async () => {
  w().spaces = [live("s1", { tabs: [{ id: "t1" }, { id: "t2" }] }), live("s2", { tabs: [{ id: "t9" }] })];
  const click = async (tab, more) => {
    const labels = { "herdr.space": tab === "t9" ? "s2" : "s1", "herdr.tab": tab, "herdr-extender.routine": "_sent", "herdr-extender.run": "1" };
    Object.assign(w(), { log: [], panes: [{ pane: "p", tab, terminal: "a1" }], facts: { a1: { state: "live", labels, created_ms: 5 } } });
    openRun(task("1", "waiting", { terminal: "a1", created_ms: 5, ...more }), "o", cx);
    await settle();
    return w().log.map((x) => x[0]);
  };
  assert.deepEqual(await click("t1", { tab: "t1" }), ["pane.focus", "close"]);
  assert.deepEqual(await click("t2", { tab: "t1" }), ["open"]);
  assert.deepEqual(await click("t9", { tab: "t1" }), ["open"]);
  assert.deepEqual(await click("t9", { owned: false }), ["open"]);
  assert.deepEqual(await click("t2", { owned: false }), ["pane.focus", "close"]); // From before its tab was kept.
  assert.deepEqual(await click("t2", { owned: false, tab: "t1" }), ["open"]);
  assert.deepEqual(await click("t1", { owned: false, tab: "t1" }), ["pane.focus", "close"]);
});

test("a window is not gone to when its labels say another place, or when it moves while that is asked", async () => {
  const mine = { "herdr-extender.routine": "_sent", "herdr-extender.run": "1" }, here = { "herdr.space": "s1", "herdr.tab": "t1" };
  w().spaces = [live("s1", { tabs: [{ id: "t1" }, { id: "t2" }] }), live("s2", { tabs: [{ id: "t9" }] })];
  const click = async (more, labels, to = "t1") => {
    Object.assign(w(), { log: [], panes: [{ pane: "p", tab: "t1", terminal: "a1" }] });
    // The answer comes once the window has moved.
    w().facts = { get a1() { w().panes = to ? [{ pane: "p", tab: to, terminal: "a1" }] : []; return { state: "live", labels: { ...mine, ...labels }, created_ms: 5 }; } };
    openRun(task("1", "waiting", { terminal: "a1", created_ms: 5, ...more }), "o", cx);
    await settle();
    return w().log.map((x) => x[0]).join(" ");
  };
  for (const more of [{ tab: "t1" }, { tab: "t1", owned: false }, { owned: false }]) {
    assert.equal(await click(more, here), "pane.focus close");
    assert.equal(await click(more, { ...here, "herdr.tab": "t2" }), "open");
    assert.equal(await click(more, { ...here, "herdr.space": "s2" }), "open");
    for (const to of ["t2", "t9", null]) assert.equal(await click(more, here, to), "open");
  }
  // A routine's window may be put anywhere, but it has to be there still.
  const routine = { kind: undefined, routine: "_sent" };
  assert.deepEqual([await click(routine, here, "t9"), await click(routine, here, null)], ["pane.focus close", "open"]);
});

test("only the folder asked for last is taken, unless the field was changed since", async () => {
  const work = new WorkFolder({ space: "s1", overlay: "o" }, cx), routines = new Editor({ id: "r1", overlay: "o" }, cx);
  await settle();
  work.render(c);
  routines.render(c);
  for (const [field, key] of [[work.path, "work-browse"], [routines.folder, "folder-choose"]]) {
    const ask = () => { const x = later(); w().picked = () => x.wait; w().clicks[key]({}, cx); return x; };
    for (const order of [[0, 1], [1, 0]]) {
      const asked = [ask(), ask()];
      for (const i of order) { asked[i].end(["/old", "/new"][i]); await settle(); }
      assert.equal(field.value(), "/new");
      field.set_value("");
    }
    const late = ask();
    field.set_value("/typed");
    late.end("/old");
    await settle();
    assert.equal(field.value(), "/typed");
  }
});

test("a slow look at the routines doesn't undo a newer one", async () => {
  const slow = later(), listed = w().command.list;
  let asked = 0;
  w().command.list = async () => { asked += 1; if (asked === 1) { const old = listed(); await slow.wait; return old; } return { ...listed(), routines: [routine("r3", "space:s1")] }; };
  const screen = new Screen({ overlay: "o" }, cx);
  await settle();
  screen.refresh(cx);
  await settle();
  slow.end();
  await settle();
  assert.deepEqual([screen.data.routines.map((r) => r.id), screen.reading, asked], [["r3"], false, 2]);
});

test("a slow count of waiting tasks doesn't undo a newer one, and a cancelled task is read again", async () => {
  const slow = later(), listed = w().command.runs;
  let asked = 0;
  w().command.runs = async (args) => { asked += 1; const answer = listed(args); if (asked === 1) await slow.wait; return answer; };
  const badge = new BotsToggle({}, cx);
  await settle();
  runs = [task("1", "waiting")];
  badge.count(cx);
  await settle();
  slow.end();
  await settle();
  assert.equal(badge.waiting, 1);
  const wait = later();
  runs = [task("2", "queued")];
  w().command.runs = async (args) => { const answer = listed(args); await wait.wait; return answer; };
  w().command.cancel = () => { runs = [task("2", "failed", { reason: "cancelled", ended: now })]; return { results: [] }; };
  const record = new Output({ run: runs[0], overlay: "o" }, cx);
  record.cancel(cx);
  await settle();
  wait.end();
  await settle();
  assert.equal(record.run.reason, "cancelled");
});

test("what is over can be reached, however much is still going on", async () => {
  runs = [...Array.from({ length: 12 }, (_, i) => task(`q${i}`, "queued")), ...Array.from({ length: 11 }, (_, i) => task(`d${i}`, "done", { ended: now }))];
  const p = await panel(), over = () => p.tasks().filter((r) => r.state === "done").length;
  assert.equal(over(), 10);
  assert.ok(w().ids.includes("more"));
  w().clicks.more({}, cx);
  await settle();
  w().ids = [];
  p.render(c);
  assert.deepEqual([over(), w().ids.includes("more")], [11, false]);
});

test("the working folders are those of every space the command says is no bot's", async () => {
  data.spaces = [space("own", { made: at("b1"), bot: "b1" }), space("slash", { made: `${at("b1")}/`, bot: "b1" }), space("deep", { made: `${at("b1")}/project` }), space("odd", { made: at("Not an id") })];
  await panel();
  assert.deepEqual(w().ids.filter((x) => x.startsWith("work-")), ["work-deep", "work-odd"]);
});

test("in a narrow panel a task's state and buttons go below its question", async () => {
  runs = [task("1", "waiting", { detail: "Which one of the two should it be?" })];
  await panel("b1", undefined);
  const row = w().nodes["task-1"], [, words, rest] = row.inside;
  assert.ok(row.calls.flex_wrap && words.calls.min_w[0] >= 150);
  assert.ok(words.inside.includes(w().nodes["task-1-ask"]));
  assert.ok(rest.calls.flex_none && rest.inside.includes(w().nodes["task-1-go"]) && rest.inside.some((x) => String(x.inside?.[0]).startsWith("state.waiting")));
  const place = w().nodes["work-s1"] && w().nodes["path-s1"];
  assert.ok(place.calls.min_w[0] >= 100);
});
