// The settings of a bot, what it does by itself, and its news, on the made-up app.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  Screen, BotPanel, BotsToggle, BotEditor, ModelPicker, Output, cx, settle, now, at, bot, space, live, task, job, c,
  w, said, later, panel, again, sent,
} from "./made_up_app.js";

const SETTINGS = {
  description: "", model: null, effort: null, permission: "full", active: true, schedules: { look_around: false, every_hours: 4, memory: false },
  notifications: { mute: false, permission: true, done: true, failed: true }, language: "en", next: { look_around: null, memory: null }, unread: 0,
};
const editor = async (id = "b1", more = {}) => { const e = new BotEditor({ id, overlay: "o", ...more }, cx); await settle(); e.render(c); return e; };
// The ids of what is in it, without what was built but is folded away.
const drawn = (el) => { const ids = [], walk = (n) => { if (n?.id) ids.push(n.id); n?.inside?.forEach(walk); }; walk(el.node); return ids; };
const click = async (id) => { assert.ok(w().clicks[id], id); w().clicks[id]({}, cx); await settle(); };

test("only the settings that were changed are saved, and a model goes with its agent and level", async () => {
  Object.assign(data.bots[0], structuredClone(SETTINGS), { model: "opus", effort: "high" });
  w().command["bot-save"] = { id: "b1" };
  const e = await editor();
  e.save(cx);
  assert.equal(sent("bot-save").length, 0); // Nothing was changed.
  await click("set-notifications.mute");
  e.name.set_value(" Uno ");
  e.save(cx);
  e.save(cx);
  await settle();
  assert.deepEqual(sent("bot-save"), [['{"name":"Uno","notifications":{"mute":true}}', "--id", "b1"]]);
  assert.equal(said("close").length, 1);
  const f = await editor();
  await click("set-notifications.permission");
  f.render(c);
  f.set({ effort: "low" });
  f.save(cx);
  await settle();
  assert.deepEqual(JSON.parse(sent("bot-save")[1][0]), { notifications: { permission: false }, agent: "claude", model: "opus", effort: "low" });
});

test("a muted kind of notice keeps its choice, and turning the first job on brings the language", async () => {
  Object.assign(data.bots[0], structuredClone(SETTINGS));
  data.bots[0].notifications.mute = true;
  w().command["bot-save"] = { id: "b1" };
  const e = await editor();
  await click("set-notifications.done");
  assert.deepEqual(e.changed, []);
  await click("set-schedules.look_around");
  e.render(c);
  await click("every-6");
  e.save(cx);
  await settle();
  assert.deepEqual(sent("bot-save"), [['{"schedules":{"look_around":true,"every_hours":6}}', "--id", "b1", "--language", "en"]]);
  data.bots[0].schedules.look_around = true;
  const f = await editor();
  await click("set-schedules.memory");
  f.save(cx);
  await settle();
  assert.deepEqual(sent("bot-save")[1], ['{"schedules":{"memory":true}}', "--id", "b1"]);
});

test("a setting changed elsewhere shows up, but not over what the person changed here", async () => {
  Object.assign(data.bots[0], structuredClone(SETTINGS));
  const e = await editor();
  e.set({ description: "mine" });
  Object.assign(data.bots[0], { name: "Other", description: "theirs", permission: "ask" });
  e.load(cx);
  await settle();
  assert.deepEqual([e.now.name, e.now.description, e.now.permission, e.changed], ["Other", "mine", "ask", ["description"]]);
  data.bots.shift();
  e.load(cx);
  await settle();
  e.render(c);
  e.save(cx);
  assert.ok(e.trouble && e.now.description === "mine" && w().ids.includes("bot-again"));
  assert.equal(sent("bot-save").length, 0);
  e.drop();
});

test("what was typed for a bot is there again after closing, unless it was cancelled", async () => {
  const e = await editor(null);
  e.set({ name: "Half", description: "a\nb", permission: "ask" });
  e.close();
  const other = await editor();
  assert.deepEqual([other.now.name, other.restored], ["One", false]);
  const f = await editor(null);
  assert.deepEqual([f.now.name, f.now.description, f.now.permission, f.restored], ["Half", "a\nb", "ask", true]);
  await click("bot-edit-cancel");
  const g = await editor(null);
  assert.deepEqual([g.now.name, g.restored], ["", false]);
  w().command["bot-save"] = { id: "n" };
  g.set({ name: "New", description: "It helps.", model: "sonnet" });
  g.save(cx);
  await settle();
  assert.deepEqual(JSON.parse(sent("bot-save")[0][0]), { name: "New", agent: "claude", description: "It helps.", model: "sonnet", effort: null });
  assert.equal((await editor(null)).restored, false);
});

test("a new bot whose making got no answer is looked for before anyone makes a second one", async () => {
  const make = async (then, between = () => {}) => { w().log = []; const e = await editor(null); e.set({ name: "New" }); between(); w().command["bot-save"] = () => { then(); return { error: "core_failed" }; }; e.save(cx); await settle(); return e; };
  const lost = await make(() => {});
  assert.ok(lost.problem && lost.now.name === "New");
  assert.equal(said("close").length, 0);
  data.bots.push(bot("b2b", "New"));
  await make(() => {}); // That one was there before.
  assert.equal(said("close").length, 0);
  await make(() => {}, () => data.bots.push(bot("b2c", "New"))); // And this one before it was sent.
  assert.equal(said("close").length, 0);
  await make(() => data.bots.push(bot("b3", "New")));
  assert.equal(said("close").length, 1);
});

test("deleting from the settings asks first and says what stands in the way", async () => {
  const e = await editor();
  e.set({ description: "x" });
  await click("bot-remove");
  assert.ok(e.problem && !e.sure);
  e.drop();
  await click("bot-remove");
  e.render(c);
  w().command["bot-delete"] = { error: "bot_in_use", detail: "Daily" };
  await click("bot-remove-yes");
  e.render(c);
  assert.ok(e.problem && w().ids.includes("bot-in-use"));
  w().command["bot-delete"] = { id: "b1" };
  await click("bot-remove");
  e.render(c);
  await click("bot-remove-yes");
  assert.equal(said("close").length, 1);
});

const CODEX = { agent: "codex", source: "bundled", efforts: [], problem: null, models: [
  { id: "gpt-6.3-astra", label: "GPT-6.3-Astra", efforts: ["low", "high", "ultra"], default_effort: "low" }, { id: "gpt-5.5", label: "GPT-5.5", efforts: ["low", "medium"], default_effort: "medium" },
] };
const CLAUDE = { agent: "claude", source: "help", efforts: ["low", "high"], problem: null, models: ["opus", "sonnet"].map((id) => ({ id, label: id, efforts: null, default_effort: null })) };
const picker = async (now, done = () => {}) => {
  const p = new ModelPicker({ agent: "claude", model: null, effort: null, permission: "full", ...now }, cx, done);
  await settle();
  p.render(c);
  return p;
};

test("the models and levels are those of the chosen agent, also when an answer comes late", async () => {
  const slow = later();
  w().command["bot-models"] = async ([, agent]) => { if (agent === "codex") return CODEX; await slow.wait; return CLAUDE; };
  const p = await picker({ model: "opus", effort: "high" });
  assert.deepEqual([p.models().map((m) => m.id), p.efforts()], [[null, "opus"], [null, "high"]]); // Not read yet: what is saved stays.
  await click("model-agent-codex");
  p.render(c);
  slow.end();
  await settle();
  p.render(c);
  assert.deepEqual([p.now.model, p.now.effort, p.models().map((m) => m.id), p.efforts()], [null, null, [null, "gpt-6.3-astra", "gpt-5.5"], [null]]);
  await click("model-gpt-6.3-astra");
  p.render(c);
  await click("effort-ultra");
  await click("model-gpt-5.5");
  p.render(c);
  assert.deepEqual([p.now.effort, p.reset, p.efforts()], [null, true, [null, "low", "medium"]]);
  await click("model-agent-claude");
  assert.deepEqual([p.now.model, p.now.effort], ["opus", "high"]); // As it was before.
  assert.deepEqual(sent("bot-models").map((x) => x[0]), ["claude", "codex"]); // Each once.
});

test("a model that isn't listed can be typed, and one that is saved stays", async () => {
  w().command["bot-models"] = CODEX;
  const p = await picker({ agent: "codex", model: "gpt-4", effort: "high" });
  assert.deepEqual([p.models().map((m) => m.id), p.modelNote(p.models()[1])], [[null, "gpt-4", "gpt-6.3-astra", "gpt-5.5"], "bot.models.unlisted"]);
  assert.deepEqual(p.efforts(), [null, "high"]);
  p.search.set_value("ASTRA");
  assert.deepEqual(p.models().map((m) => m.id), ["gpt-6.3-astra"]);
  p.search.set_value("--config x");
  assert.deepEqual([p.models(), p.typed()], [[], null]);
  p.search.set_value("my/model-1[1m]");
  p.render(c);
  await click("model-typed");
  assert.deepEqual([p.now.model, p.search.value()], ["my/model-1[1m]", ""]);
  for (const answer of [{ agent: "codex", source: "none", models: [], efforts: [], problem: "cli_missing" }, { error: "no_command" }]) {
    w().command["bot-models"] = answer;
    const q = await picker({ agent: "codex", model: "gpt-5.5", effort: "low" });
    assert.deepEqual([q.models().map((m) => m.id), q.efforts(), q.now.model], [[null, "gpt-5.5"], [null, "low"], "gpt-5.5"]);
    w().command["bot-models"] = CODEX;
    await click("models-again");
    assert.deepEqual([q.now.model, q.efforts()], ["gpt-5.5", [null, "low", "medium"]]);
  }
});

test("a choice reaches the form only when it is confirmed, and nothing is saved by it", async () => {
  Object.assign(data.bots[0], structuredClone(SETTINGS));
  w().command["bot-models"] = CLAUDE;
  const e = await editor();
  const key = (name) => { e.picker.key({ key: name }, cx); };
  await click("pick-model");
  e.render(c);
  key("down");
  key("tab");
  key("down");
  key("down");
  assert.deepEqual([e.picker.now.model, e.picker.now.effort], ["opus", "high"]);
  key("escape");
  assert.deepEqual([e.picker, e.changed], [null, []]);
  await click("pick-effort");
  e.render(c);
  key("down");
  await click("model-permission-ask");
  await click("models-done");
  e.render(c);
  assert.deepEqual([e.values.model, e.values.effort, e.values.permission, e.picker], [null, "low", "ask", null]);
  assert.equal(sent("bot-save").length, 0);
  e.drop();
});

test("the picker gives back what was changed in it, and the rest stays as it was read since", async () => {
  Object.assign(data.bots[0], structuredClone(SETTINGS), { model: "opus", effort: "high" });
  w().command["bot-models"] = CLAUDE;
  const choose = async (elsewhere, here) => {
    const e = await editor();
    e.pick(cx, "models");
    await settle();
    Object.assign(data.bots[0], elsewhere);
    e.load(cx);
    await settle();
    here(e.picker);
    e.picker.done(e.picker.now);
    const { agent, model, effort, permission } = e.values, { changed } = e;
    e.drop();
    return [agent, model, effort, permission, changed.sort()];
  };
  assert.deepEqual(await choose({ permission: "ask" }, (p) => p.take("sonnet")), ["claude", "sonnet", "high", "ask", ["agent", "effort", "model"]]);
  assert.deepEqual(await choose({ agent: "codex", model: "gpt", effort: null }, (p) => { p.now.permission = "full"; }), ["codex", "gpt", null, "full", ["permission"]]);
  assert.deepEqual(await choose({ permission: "full", model: "gpt-2" }, () => {}), ["codex", "gpt-2", null, "full", []]);
  // An agent, its model and its level belong together.
  assert.deepEqual((await choose({ agent: "claude", model: "opus", effort: "low" }, (p) => p.pickEffort("high"))).slice(0, 3), ["codex", "gpt-2", "high"]);
});

const notice = (type, read_at = null) => ({ type, created_at: now, suppressed: false, turn: null, claimed_at: now, read_at });

test("news of a bot is what it found, asks or failed at; the rest is history", async () => {
  Object.assign(data.bots[0], structuredClone(SETTINGS), { description: "It looks after things.", unread: 2 });
  data.bots[0].schedules.look_around = true;
  data.bots[0].next.look_around = now + 7200;
  runs = [
    job("w", "waiting", { detail: "May I?" }), job("f", "done", { outcome: "finding", notice: notice("done"), ended: now }), job("q", "done", { outcome: "quiet", ended: now }),
    job("s", "skipped", { reason: "still_running", ended: now }), job("x", "failed", { reason: "timeout", job: "memory", notice: notice("failed", now), ended: now }), job("other", "waiting", { bot: "b2" }), task("1", "waiting"),
  ];
  const p = await panel();
  const there = (...ids) => ids.map((id) => drawn(p.render(c)).includes(id));
  assert.deepEqual(there("fold-news", "fold-jobs", "fold-past", "job-look_around", "job-memory", "task-w", "task-f"), Array(7).fill(true));
  assert.deepEqual(there("task-q", "task-s", "task-x", "task-other"), Array(4).fill(false));
  assert.deepEqual(p.tasks().map((r) => r.id), ["1"]);
  assert.deepEqual([p.found.get("f"), sent("output")], ["text", [["_bot", "f"]]]); // Its first words, asked for once.
  await again(p);
  assert.equal(sent("output").length, 1);
  await click("fold-past");
  assert.deepEqual(there("task-q", "task-s", "task-x", "task-other"), [true, true, true, false]);
  const badge = new BotsToggle({}, cx);
  await settle();
  assert.equal(badge.waiting, 3);
  const screen = new Screen({ overlay: "o" }, cx);
  await settle();
  screen.tab = "runs";
  screen.render(c);
  assert.ok(screen.asks && w().ids.includes("run-_bot-f"));
});

test("opening what a bot did marks it as read, once", async () => {
  w().command["bot-seen"] = {};
  const show = async (run) => { runs = [run]; w().calls = []; const o = new Output({ run, overlay: "o" }, cx); await settle(); o.render(c); return sent("bot-seen"); };
  const found = job("f", "done", { outcome: "finding", notice: notice("done"), ended: now, before: "/me/x/MEMORY.before.md" });
  assert.deepEqual(await show(found), [["b1", "f"]]);
  assert.deepEqual(await show({ ...found, notice: notice("done", now) }), []);
  const asks = job("w", "waiting", { terminal: "a1", created_ms: 5, notice: notice("permission") });
  assert.deepEqual(await show(asks), []); // Its window isn't there, so nobody could answer.
  w().facts = { a1: { state: "live", labels: { "herdr-extender.routine": "_bot", "herdr-extender.run": "w" }, created_ms: 5 } };
  assert.deepEqual(await show(asks), [["b1", "w"]]);
  assert.deepEqual(await show(job("q", "done", { outcome: "quiet", ended: now })), []);
  assert.deepEqual(await show(task("1", "failed", { reason: "folder_missing", notice: notice("failed"), ended: now })), [["b1", "1"]]);
  w().command.output = { error: "bad_file" };
  assert.deepEqual(await show(found), []);
});

test("a job that asks gets a tab in the bot's space, or a space of the bot's own", async () => {
  const labels = { "herdr-extender.routine": "_bot", "herdr-extender.run": "w" };
  const go = async (space, facts = {}, shows = true) => {
    data.bots[0].space = space;
    Object.assign(w(), { log: [], clicks: {}, panes: [], facts: { a1: { state: "live", labels, created_ms: 5, ...facts } }, spaces: [live("s1"), live("bs")], labelled: [] });
    w().onLabel = (address, to) => {
      w().labelled.push([address, Object.keys(to)]);
      if (!shows) return { code: 0 };
      let there = w().spaces.find((s) => s.id === to["herdr.space"]);
      if (!there) w().spaces.push(there = live(to["herdr.space"], { tabs: [] }));
      there.tabs.push({ id: to["herdr.tab"] });
      w().panes.push({ pane: "p", tab: to["herdr.tab"], terminal: address });
      return { code: 0 };
    };
    runs = [job("w", "waiting", { terminal: "a1", created_ms: 5, notice: notice("permission") })];
    w().calls = [];
    await panel();
    w().clicks["task-w-go"]({}, cx);
    w().clicks["task-w-go"]({}, cx);
    await settle();
    return [w().labelled.length, ...w().log.map((x) => x[0])];
  };
  assert.deepEqual((await go("bs")).filter((x) => x !== "open"), [1, "pane.focus", "close"]);
  assert.equal(w().spaces.length, 2);
  assert.deepEqual(sent("bot-seen"), [["b1", "w"]]);
  assert.deepEqual((await go(null)).filter((x) => x !== "open"), [1, "space.rename", "pane.focus", "close"]);
  assert.match(w().spaces[2].id, /^sp[0-9a-f]{32}$/);
  assert.deepEqual(said("space.rename")[0][1], { id: w().spaces[2].id, name: "One" });
  assert.deepEqual((await go("bs", { created_ms: 6 })).filter((x) => x !== "open"), [0]); // Another terminal by now.
  assert.deepEqual((await go("bs", { labels: { ...labels, "herdr-extender.run": "v" } })).filter((x) => x !== "open"), [0]);
  assert.deepEqual((await go("bs", {}, false)).filter((x) => x !== "open"), [1]);
  data.bots[0].space_error = "ambiguous";
  assert.deepEqual((await go(null)).filter((x) => x !== "open"), [0]);
});

test("a job's window is looked at again once the bots are known, right before it gets its place", async () => {
  const mine = { state: "live", labels: { "herdr-extender.routine": "_bot", "herdr-extender.run": "w" }, created_ms: 5 };
  const go = async (meanwhile) => {
    data.bots[0].space = "bs";
    Object.assign(w(), { log: [], calls: [], clicks: {}, panes: [], facts: { a1: mine }, spaces: [live("s1"), live("bs", { tabs: [] })] });
    w().command.bots = () => data;
    w().onLabel = (address, to) => {
      w().log.push(["label"]);
      w().spaces[1].tabs.push({ id: to["herdr.tab"] });
      w().panes.push({ pane: "p", tab: to["herdr.tab"], terminal: address });
      return { code: 0 };
    };
    runs = [job("w", "waiting", { terminal: "a1", created_ms: 5, notice: notice("permission") })];
    await panel();
    const slow = later();
    w().command.bots = () => slow.wait;
    w().clicks["task-w-go"]({}, cx);
    await settle();
    meanwhile();
    slow.end(data);
    await settle();
    return [w().log.map((x) => x[0]).join(" "), sent("bot-seen").length];
  };
  const shownIn = (tab) => { w().panes = [{ pane: "q", tab, terminal: "a1" }]; };
  assert.deepEqual(await go(() => {}), ["label pane.focus close", 1]);
  // The address is another terminal's by now, in sight or not.
  const other = { state: "live", labels: { "herdr.space": "s1", "herdr.tab": "tab-s1" }, created_ms: 900 };
  assert.deepEqual(await go(() => { w().facts = { a1: other }; shownIn("tab-s1"); }), ["open", 0]);
  assert.deepEqual(await go(() => { w().facts = { a1: other }; }), ["open", 0]);
  assert.deepEqual(await go(() => shownIn("tab-s1")), ["pane.focus close", 1]); // Someone gave it a place.
});

test("a job that runs or failed has a way to its window while that is there", async () => {
  data.bots[0].space = "bs";
  Object.assign(data.bots[0], structuredClone(SETTINGS));
  const show = async (state, more = {}, there = true) => {
    Object.assign(w(), { log: [], ids: [], clicks: {}, panes: [], spaces: [live("s1"), live("bs", { tabs: [] })] });
    w().facts = there ? { a1: { state: "live", labels: { "herdr-extender.routine": "_bot", "herdr-extender.run": "j" }, created_ms: 5 } } : {};
    w().onLabel = (address, to) => { w().spaces[1].tabs.push({ id: to["herdr.tab"] }); w().panes.push({ pane: "p", tab: to["herdr.tab"], terminal: address }); return { code: 0 }; };
    runs = [job("j", state, { terminal: "a1", created_ms: 5, ...more })];
    const o = new Output({ run: runs[0], overlay: "o" }, cx);
    await settle();
    return drawn(o.render(c)).includes("output-window");
  };
  for (const [state, more] of [["running", {}], ["failed", { reason: "agent_error", ended: now }]]) {
    assert.equal(await show(state, more, false), false);
    assert.equal(await show(state, more), true);
    assert.deepEqual(w().nodes["output-window"].inside, ["output.open_window"]);
    await click("output-window");
    assert.deepEqual(w().log.map((x) => x[0]), ["pane.focus", "close"]);
  }
  assert.equal(await show("done", { outcome: "quiet", ended: now }), false);
  // Its record is reached from the line of that job, also when the times after it were skipped.
  runs = [job("s", "skipped", { reason: "still_running", ended: now }), job("j", "running", { terminal: "a1", created_ms: 5 })];
  await panel();
  w().log = [];
  await click("job-look_around");
  assert.equal(said("open")[0][1].run.id, "j");
});

test("a question and unread news stay in sight, whatever came after them", async () => {
  Object.assign(data.bots[0], structuredClone(SETTINGS));
  const old = [job("f", "done", { outcome: "finding", notice: notice("done"), ended: now }), job("w", "waiting", { notice: notice("permission") })];
  for (const n of [19, 20, 100, 1200]) {
    runs = [...Array.from({ length: n }, (_, i) => job(`s${i}`, "skipped", { reason: "still_running", ended: now })), ...old];
    const p = await panel(), rows = drawn(p.render(c)).filter((id) => /^task-(w|f)$/.test(id));
    assert.deepEqual(rows, n < 1000 ? ["task-w", "task-f"] : ["task-w"], String(n));
    assert.equal(p.jobs.filter((r) => r.state === "skipped").length, Math.min(n, 20));
    const all = new Screen({ overlay: "o" }, cx);
    await settle();
    all.tab = "runs";
    const history = drawn(all.render(c)).filter((id) => id.startsWith("run-_bot"));
    assert.deepEqual([history[0], history.filter((id) => id === "run-_bot-w").length], ["run-_bot-w", 1]);
    assert.ok(history.length > Math.min(n, 100));
  }
  // Neither list being unread makes it go away.
  const answer = w().command.runs;
  for (const fails of ["--open", "--limit"]) {
    const p = await panel(), all = new Screen({ overlay: "o" }, cx);
    await settle();
    w().command.runs = (args) => (args.includes(fails) ? { error: "bad_file" } : answer(args));
    await again(p);
    all.refresh(cx);
    await settle();
    assert.deepEqual([p.jobs.filter((r) => r.id === "w").length, all.runs.filter((r) => r.id === "w").length], [1, 1], fails);
    w().command.runs = answer;
  }
  const p = await panel();
  w().command.bots = { error: "core_failed" };
  await again(p);
  assert.ok(p.jobs.length > 1);
  // Many that go on leave the history its hundred that are over, and what was asked last is what counts.
  runs = [...Array.from({ length: 30 }, (_, i) => job(`r${i}`, "running")), ...Array.from({ length: 150 }, (_, i) => job(`d${i}`, "done", { ended: now }))];
  w().command.runs = (args) => { const found = answer(args); if (args.includes("--open")) runs = [{ ...runs[0], state: "done", ended: now }, ...runs.slice(1)]; return found; };
  const all = new Screen({ overlay: "o" }, cx);
  await settle();
  assert.deepEqual([all.runs.find((r) => r.id === "r0").state, all.runs.filter((r) => /^d/.test(r.id)).length], ["done", 100]);
});

test("each bot's news is told once, whoever asks", async () => {
  let items = [{ bot: "b1", name: "One", counts: { permission: 0, failed: 1, done: 2 }, latest: now }, { bot: "b2", name: "Two", counts: { done: 1 }, latest: now }];
  w().command["bot-notices"] = () => { const answer = { items, unread: 4 }; items = []; return answer; };
  const badge = new BotsToggle({}, cx);
  new BotPanel({ id: "b1", overlay: "o" }, cx);
  assert.equal(sent("bot-notices").length, 1); // Both wait for the same answer.
  await settle();
  badge.render(c);
  assert.deepEqual(said("notify").map((x) => [x[2].level, x[2].body]), [["warning", "bot.notice.failed"], ["info", "bot.notice.done"]]);
  assert.equal(badge.unread, 4);
  w().command["bot-notices"] = { error: "other" };
  badge.count(cx);
  await settle();
  assert.deepEqual([badge.unread, said("notify").length], [4, 2]);
});

test("a bot that is off starts no chat, but one that is open is gone to", async () => {
  Object.assign(data.bots[0], structuredClone(SETTINGS), { space: "bs" });
  w().spaces.push(live("bs", { folder: at("b1"), tabs: [{ id: "t1" }] }));
  const p = await panel(), open = w().clicks["open-chat"];
  data.bots[0].active = false; // Turned off elsewhere, and not seen here yet.
  open({}, cx);
  await settle();
  assert.deepEqual([said("app").length, said("notify").length], [0, 1]);
  w().clicks = {};
  await again(p);
  assert.equal(w().clicks["open-chat"], undefined);
  w().command["bot-save"] = { id: "b1" };
  await click("bot-on");
  assert.deepEqual(sent("bot-save"), [['{"active":true}', "--id", "b1"]]);
  w().agents = [{ address: "a1", space: "bs", tab: "t1", pane: "p1", app: "claude-code" }];
  p.render(c);
  await click("open-chat");
  assert.deepEqual(said("pane.focus").length, 1);
});

test("a new chat takes the settings of that moment, and only full access answers the question about trust", async () => {
  let early; // It has little time, so it doesn't wait for the panel.
  const start = async (permission) => {
    Object.assign(data.bots[0], structuredClone(SETTINGS), { permission, argv: ["old"] });
    Object.assign(w(), { log: [], calls: [], panes: [], agents: [], spaces: [live("s1")] });
    w().app = async (name) => {
      if (name === "pane.split") { early = sent("bot-trust").length; return { error: "no" }; }
      w().spaces.push(live("bs", { tabs: [{ id: "t1" }] }));
      w().panes.push({ pane: "p1", tab: "t1", terminal: "a1" });
      w().agents.push({ address: "a1", space: "bs", tab: "t1", pane: "p1", app: "claude-code" });
      return { space: "bs", tab: "t1", terminal: "a1" };
    };
    await panel();
    data.bots[0].argv = ["claude", "--model", "opus"];
    await click("open-chat");
    assert.deepEqual(said("app")[0][2].argv, ["claude", "--model", "opus"]);
    return sent("bot-trust");
  };
  assert.deepEqual([await start("full"), early], [[["a1"]], 1]);
  assert.deepEqual(await start("ask"), []);
});
