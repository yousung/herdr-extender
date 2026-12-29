// The bot screens: the list of bots, and one bot's panel, which also sits beside its chat.
import { div } from "gpui-kit";
import { Textarea, TextareaState, h_flex, v_flex } from "gpui-base";
import { agents, closeOverlay, focused, notify, openOverlay, panes, readTextFile, run, spaces, terminals, window, writeTextFile } from "herdr";
import { MOD, call, change, changedAt } from "./api.js";
import { botError, openBotEditor } from "./bot-edit.js";
import { setupText } from "./bot-models.js";
import { Draft } from "./draft.js";
import { paint } from "./folders.js";
import { app, find, makeSpace, paneAt } from "./herdr-app.js";
import { clock, since, t, took, until } from "./i18n.js";
import { SENT, answer, openRun } from "./output.js";
import { Screen, topBar } from "./screen.js";
import { LIVE, agentIcon, agentName, asks, button, failText, icon, iconButton, isJob, isNews, jobName, message, needsPerson, newest, reread, runDetail, runMark, runState, runTime, segments, stateColor, stateText, stop, tilde, withOpen } from "./ui.js";
import { openWorkFolder } from "./work-folder.js";

const FILES = ["SOUL.md", "MEMORY.md"];
const ALL = "*"; // In place of a bot's id: everything that was sent.
const JOBS = "_bot"; // Where the runs of what bots do by themselves are kept.
const RECENT = 10, MORE = 100, PAST = 20;
const EVERY_JOB = "1000"; // More than are kept: which of them are news is only known here.
const EVERY = 30000;

const openBots = () => openOverlay({ mod: MOD, kind: "dialog", width: 0.92, height: 0.9, props: { role: "bots" } });
// The app knows what an unnamed space is called now; the command only its folder.
const spaceName = (id, otherwise) => spaces().find((s) => s.id === id)?.name ?? otherwise;

let last = null; // The bot shown last.
const opening = new Set(); // Bots whose chat is being opened, whichever screen asked.

let claiming = null;

// Says once what bots did or need, where Herdr says nothing by itself. The command hands out each piece of news to
// one asker only, so any screen may ask. Answers how many runs nobody has looked at, or null.
function tellNews() {
  claiming ??= call("bot-notices", "--claim").then(({ items = [], unread = null }) => {
    claiming = null;
    for (const { name, counts = {} } of items) {
      const { permission = 0, failed = 0, done = 0 } = counts, n = permission + failed + done;
      notify({
        title: t("bot.notice.title", { name, n }), level: permission || failed ? "warning" : "info",
        body: permission ? t("bot.notice.permission") : failed ? t("bot.notice.failed") : t("bot.notice.done"),
      });
    }
    return unread;
  });
  return claiming;
}

const dot = (c) => div().size(7).flex_none().rounded(4).bg(c.accent);

// The agents in the bot's space that are its chat, not a routine or a task.
function chats(bot) {
  const ours = new Set(terminals().filter((x) => x.labels?.["herdr-extender.routine"]).map((x) => x.address));
  return agents().filter((a) => a.space === bot.space && !ours.has(a.address));
}

const hasPanel = (tab) => panes().some((p) => p.tab === tab && p.mod === MOD);

// Puts the bot's panel to the left of its chat: {terminal, tab, space}.
async function addPanel(cx, id, chat) {
  const pane = paneAt(chat)?.pane;
  const panel = pane ? await app("pane.split", { direction: "right", pane, mod: MOD, props: { role: "bot", id } }) : {};
  if (panel.error || !panel.pane) return notify({ title: t("bots.panel_failed"), level: "error" });
  // Someone may have moved one of them meanwhile, and what is in another tab stays as it is.
  if (!await find(cx, () => paneAt(chat)?.pane === pane && panes().some((p) => p.pane === panel.pane && p.tab === chat.tab))) return;
  try {
    // A split only goes right or down, so the two trade places.
    run("pane.swap", { pane: panel.pane, target: pane });
    if (focused()?.tab === chat.tab) run("pane.focus", { pane });
  } catch {} // It works on the right, too.
}

// Goes to the bot's chat, or starts it. {problem} in words, or {terminal} of a chat it started.
async function openChat(id, cx) {
  const data = await call("bots"); // What the screen shows may be old, and a second chat is hard to undo.
  if (data.error || data.core_error) return { problem: data.error ? botError(data) : t("error.core_failed") };
  const bot = data.bots.find((b) => b.id === id);
  if (!bot || bot.error) return { problem: botError(bot ?? { error: "not_found" }) };
  if (bot.space_error) return { problem: t("bots.space_ambiguous") };
  if (bot.space && !spaces().some((s) => s.id === bot.space)) return { problem: t("error.core_failed") };
  const there = bot.space ? chats(bot) : [];
  if (there.length) {
    if (there.length === 1) run("pane.focus", { terminal: there[0].address });
    else run("space.select", { id: bot.space });
    return {};
  }
  if (bot.active === false) return { problem: t("bots.inactive") };
  const made = bot.space ? await app("tab.new", { space: bot.space, folder: bot.folder, argv: bot.argv })
    : await makeSpace({ name: bot.name, folder: bot.folder, argv: bot.argv });
  if (made.error) return { problem: failText(made) };
  // It has little time for this, so it's asked for at once. With "ask" the person answers that question, too.
  const trust = made.terminal && bot.permission === "full" ? call("bot-trust", made.terminal) : null;
  const chat = { terminal: made.terminal, tab: made.tab, space: bot.space ?? made.space };
  if (!chat.terminal || !chat.tab || !await find(cx, () => paneAt(chat))) return { problem: t("error.start_unknown") };
  await addPanel(cx, id, chat);
  return { terminal: made.terminal, trust };
}

export class BotsToggle {
  constructor(_options, cx) {
    this.waiting = this.unread = 0;
    this.count(cx);
    cx.timer.every(EVERY, (cx) => { if (window()?.visible !== false) this.count(cx); });
  }

  count(cx) {
    reread(this, cx, async () => {
      const [{ runs }, unread] = await Promise.all([call("runs", "--open"), tellNews()]);
      // No answer says nothing about how many there are.
      if (runs) this.waiting = asks(runs).length;
      this.unread = unread ?? this.unread;
    });
  }

  render(c) {
    return h_flex().size_full().items_center().justify_center().child(
      h_flex().id("bots-toggle").h(26).px(8).gap(6).items_center().rounded(6).text_size(12.3).text_color(c.muted).cursor_pointer()
        .hover((s) => s.bg(c.hover)).on_mouse_down("left", stop)
        .on_click(openBots)
        .child(icon("bot", 14)).child(t("bots.title"))
        .when(this.unread > 0, (el) => el.child(dot(c)))
        .when(this.waiting > 0, (el) => el.child(h_flex().h(16).px(5).items_center().rounded(8).bg(c.blocked).text_color(c.background).text_size(10.5).font_semibold().child(String(this.waiting)))));
  }
}

export class BotPanel {
  // options.pick: which bot to show, given all and the open tasks; without it, always options.id.
  // options.shown: whether it is on screen. options.routines: shows the routines for a target.
  constructor(options, cx) {
    this.options = options;
    this.data = null;
    this.routines = [];
    this.open = []; // Tasks of every sender that aren't over.
    this.failed = null;
    this.readAt = 0;
    this.turn = 0;
    this.folds = new Map();
    this.wide = new Set();
    this.show(options.id ?? null);
    this.refresh(cx);
    cx.timer.every(1000, (cx) => {
      if (!this.visible()) { this.away = true; return; }
      if (this.reading || (!this.away && this.seen === changedAt() && Date.now() - this.readAt < EVERY)) return;
      this.away = false;
      this.refresh(cx);
    });
  }

  visible() {
    if (window()?.visible === false || this.options.shown?.() === false) return false;
    // Beside a chat in a space that isn't shown, nobody sees it.
    const space = !this.options.overlay && this.bot?.space && spaces().find((s) => s.id === this.bot.space);
    return !space || space.active;
  }

  get bot() { return this.data?.bots.find((b) => b.id === this.id); }

  // The files with text that isn't saved.
  get unsaved() { return FILES.filter((name) => this.texts[name].dirty); }

  show(id) {
    this.id = id;
    this.turn += 1;
    this.recent = [];
    this.jobs = []; // What this bot did by itself, the newest first.
    this.found = new Map(); // The first words of what it found, by run.
    this.limit = RECENT;
    this.menu = this.sure = false;
    this.inUse = null;
    this.file = FILES[0];
    this.texts = Object.fromEntries(FILES.map((name) => [name, new Draft(`${id}/${name}`, (value) => TextareaState.new({ value }))]));
  }

  refresh(cx) {
    reread(this, cx, async () => {
      this.seen = changedAt();
      tellNews(); // Not waited for: what is shown here doesn't need it.
      await this.read();
      this.readAt = Date.now();
    });
  }

  async read() {
    const { turn, limit } = this;
    const [data, listed, open] = await Promise.all([call("bots"), call("list"), call("runs", "--open")]);
    if (turn !== this.turn) { this.again = true; return; }
    const id = data.error || !this.options.pick ? this.id : this.options.pick(data.bots, asks(open.runs ?? this.open));
    const bot = data.bots?.find((b) => b.id === id && !b.error);
    // The newest may all be going on still, and what is over has to be among those asked for.
    const going = (open.runs ?? this.open).filter((r) => r.kind === "send" && (id === ALL || r.bot === id)).length;
    const [recent, jobs, ...texts] = await Promise.all([
      id === null ? { runs: [] } : call("runs", "--id", SENT, ...(id === ALL ? [] : ["--bot", id]), "--limit", String(limit + going)),
      bot ? call("runs", "--id", JOBS, "--bot", id, "--limit", EVERY_JOB) : data.error ? {} : { runs: [] },
      ...(bot ? FILES.map((name) => readTextFile(`${bot.folder}/${name}`).catch(() => undefined)) : []),
    ]);
    // Another bot was chosen, or something was saved, since this began.
    if (turn !== this.turn) { this.again = true; return; }
    const error = [data, listed, open, recent, jobs].find((x) => x.error);
    this.failed = error ? failText(error) : null;
    if (!error) this.checked = new Date();
    if (listed.routines) this.routines = listed.routines;
    if (id !== this.id) this.show(id);
    // What was said now wins over what was there, also when one of the lists couldn't be read; what was asked last wins over all.
    const told = [open, recent, jobs].flatMap((x) => x.runs ?? []);
    this.recent = newest(recent.runs ?? this.recent, told);
    this.open = newest((open.runs ?? this.open).filter((r) => r.kind === "send" || isJob(r)), told);
    let room = PAST; // Only for what is over and read.
    this.jobs = newest(withOpen(jobs.runs ?? this.jobs, this.open.filter((r) => isJob(r) && r.bot === id)), told)
      .filter((r) => LIVE.includes(r.state) || isNews(r) || room-- > 0);
    if (data.error) return;
    this.data = data;
    if (bot && id !== last) last = id;
    texts.forEach((text, i) => this.texts[FILES[i]].take(text));
    const { found } = this; // Another bot, chosen meanwhile, has its own.
    for (const r of this.jobs.filter((x) => x.outcome === "finding" && isNews(x) && !found.has(x.id))) {
      const { output } = await call("output", JOBS, r.id);
      if (output) found.set(r.id, output.trim().slice(0, 400));
    }
  }

  // Everything sent by what is shown, each task once.
  tasks() {
    const mine = [...this.open.filter((r) => !isJob(r) && (this.id === ALL || r.bot === this.id)), ...this.recent];
    return [...new Map(mine.map((r) => [r.id, r])).values()];
  }

  act(cx, args, done = null) {
    if (this.busy) return;
    this.busy = true;
    cx.spawn(async (cx) => {
      const result = await change(...args);
      this.busy = false;
      if (done) done(result);
      else if (result.error) this.fail(failText(result));
      cx.notify();
    });
  }

  fail(title) { notify({ title, level: "error" }); }

  saveText(name, cx) {
    const { id, bot } = this, draft = this.texts[name];
    if (this.busy || !bot || draft.unread) return;
    const path = `${bot.folder}/${name}`;
    this.busy = true;
    cx.spawn(async (cx) => {
      // It may have been deleted since, and then its files stay as they are.
      const there = (await call("bots")).bots?.some((b) => b.id === id && !b.error);
      const how = there ? await draft.save((text, base) => writeTextFile(path, text, base), () => readTextFile(path)) : "failed";
      if (how === "failed") this.fail(t("bots.not_saved", { file: name }));
      this.turn += 1; // What is being read now is older.
      this.busy = false;
      if (!there) this.refresh(cx);
      cx.notify();
    });
  }

  // Runs work for the bot's chat once at a time. No view owns it, so it goes on when the dialog is closed.
  withChat(cx, work) {
    const { id } = this, { overlay } = this.options;
    if (opening.has(id)) return;
    opening.add(id);
    cx.notify();
    cx.spawn(async (cx) => {
      let done;
      try {
        done = await work(cx);
      } catch {
        done = { problem: t("error.other") };
      }
      if (done.problem) this.fail(done.problem);
      else if (overlay) closeOverlay(overlay);
      // An agent takes a moment to say it is there; until then another click would start a second one.
      const seen = done.terminal && find(cx, () => agents().some((a) => a.address === done.terminal));
      await done.trust;
      await seen;
      opening.delete(id);
      await change("bots"); // Every open screen reads again.
    }, { owner: null });
  }

  toRoutines(cx) {
    const target = `bot:${this.id}`;
    if (this.options.routines) this.options.routines(cx, target);
    else openOverlay({ mod: MOD, kind: "dialog", width: 0.92, height: 0.9, props: { target } });
  }

  // A part that folds. Without rows it isn't there at all.
  section(c, key, title, rows, { open = true, tool = null } = {}) {
    const shown = this.folds.get(key) ?? open;
    return v_flex().flex_none().gap(4)
      .child(h_flex().gap(8).items_center()
        .child(h_flex().id(`fold-${key}`).flex_1().min_w(0).h(24).gap(6).items_center().text_size(12).font_medium().text_color(c.muted).cursor_pointer()
          .on_click((_e, cx) => { this.folds.set(key, !shown); cx.notify(); }).child(shown ? "▾" : "▸").child(div().truncate().child(title)))
        .when(Boolean(tool), (el) => el.child(tool)))
      .when(shown, (el) => el.children(rows));
  }

  note(c, text, color = c.dim) { return div().flex_none().text_size(12).text_color(color).child(text); }

  sender(r) {
    if (!r.bot) return t("bots.by_hand");
    const name = r.bot_name ?? r.bot;
    return this.data.bots.some((b) => b.id === r.bot) ? name : t("bots.sender_gone", { name });
  }

  // A sent task, or something the bot did by itself.
  taskRow(c, r) {
    const state = runState(r), key = `task-${r.id}`, wide = this.wide.has(r.id), waits = state === "waiting", job = isJob(r);
    const words = waits || r.outcome === "finding"; // Something to read, not only a reason.
    const detail = this.found.get(r.id) ?? (runDetail(r) || (waits ? t("bots.no_question") : ""));
    const time = state === "running" ? took(Math.max(0, Date.now() / 1000 - (r.started ?? r.queued_at))) : since(runTime(r));
    const where = job ? jobName(r.job) : [this.id === ALL && this.sender(r), spaceName(r.space, r.space_name)].filter(Boolean).join(" · ");
    const name = job ? "" : r.name;
    // Where there is little room, the state and the buttons go below the words.
    return h_flex().id(key).px(10).py(7).gap(10).flex_none().flex_wrap().items_center().rounded(8).cursor_pointer().hover((s) => s.bg(c.hover))
      .on_click((_e, cx) => openRun(r, this.options.overlay, cx))
      .child(runMark(c, r))
      .child(v_flex().flex_1().min_w(150).gap(2)
        .child(h_flex().gap(8).min_w(0).items_center().when(isNews(r), (el) => el.child(dot(c))).child(div().when(!job, (el) => el.max_w_1_2()).flex_none().truncate().text_size(12.8).font_medium().child(where))
          .child(div().id(`${key}-name`).flex_1().min_w(0).text_size(12.8).truncate().tooltip([where, name].filter(Boolean).join(" · ")).child(name)))
        .when(Boolean(detail), (el) => el.child(words
          // Two lines of the question; a click on it shows the rest.
          ? div().id(`${key}-ask`).text_size(12).line_height("19px").whitespace_normal().text_color(c.foreground).when(!wide, (x) => x.max_h(38).overflow_hidden())
            .on_click((_e, cx) => { cx.stop_propagation(); if (wide) this.wide.delete(r.id); else this.wide.add(r.id); cx.notify(); }).child(detail)
          : div().text_size(11.5).truncate().text_color(c.dim).child(detail))))
      .child(h_flex().flex_none().max_w_full().flex_wrap().ml_auto().gap(10).items_center()
        .child(div().flex_none().text_size(12).text_color(stateColor(c, state)).child(`${stateText(r)} · ${time}`))
        .when(waits, (el) => el.child(button(`${key}-go`, c, { label: t("bots.answer") }, (_e, cx) => {
          cx.stop_propagation();
          cx.spawn(async (cx) => { if (!await answer(r, this.options.overlay, cx)) openRun(r, this.options.overlay, cx); });
        })))
        .when(state === "queued" && !job, (el) => el.child(button(`${key}-cancel`, c, { label: t("bots.cancel_task"), disabled: Boolean(this.busy) }, (_e, cx) => {
          cx.stop_propagation();
          this.act(cx, ["cancel", r.id]);
        }))));
  }

  // What the bot did by itself: what is new or waits, and then when it does what.
  jobSections(c, bot) {
    const { jobs } = this, over = (r) => !LIVE.includes(r.state);
    const news = [...jobs.filter(needsPerson), ...jobs.filter((r) => !needsPerson(r) && isNews(r) && over(r))];
    const past = jobs.filter((r) => over(r) && !news.includes(r)), rows = (list) => list.map((r) => this.taskRow(c, r));
    const plan = [["look_around", "eye"], ["memory", "moon"]].filter(([job]) => bot.schedules?.[job] || jobs.some((r) => r.job === job)).map(([job, mark]) => {
      const own = jobs.filter((r) => r.job === job), run = own.find((r) => LIVE.includes(r.state)) ?? own[0], on = bot.active !== false && bot.schedules?.[job], at = bot.next?.[job];
      const next = !on ? t("bot.jobs.off") : this.data.cron === false ? t("bot.jobs.cron_off") : at ? t("bot.settings.next", { when: until(at) }) : "";
      return h_flex().id(`job-${job}`).px(10).py(5).gap(10).flex_none().items_center()
        .when(Boolean(run), (el) => el.rounded(8).cursor_pointer().hover((s) => s.bg(c.hover)).on_click((_e, cx) => openRun(run, this.options.overlay, cx)))
        .child(icon(mark, 13).text_color(c.muted))
        .child(v_flex().flex_1().min_w(0).gap(2).child(div().text_size(12.8).font_medium().child(jobName(job)))
          .child(div().text_size(11.8).text_color(c.dim).child([run ? `${stateText(run)} · ${since(runTime(run))}` : t("state.never"), next].filter(Boolean).join(" · "))));
    });
    return [
      news.length && this.section(c, "news", `${t("bot.jobs.news")} · ${news.length}`, rows(news)),
      plan.length && this.section(c, "jobs", t("bot.jobs.title"), plan),
      past.length && this.section(c, "past", t("bot.jobs.past"), rows(past), { open: false }),
    ].filter(Boolean);
  }

  taskSections(c) {
    const tasks = this.tasks();
    const waiting = tasks.filter(needsPerson), going = tasks.filter((r) => LIVE.includes(r.state) && !needsPerson(r));
    const over = tasks.filter((r) => !LIVE.includes(r.state)), rows = (list) => list.map((r) => this.taskRow(c, r));
    const stuck = this.data.cron === false && going.length > 0;
    const more = this.limit === RECENT && over.length >= RECENT;
    return [
      waiting.length && this.section(c, "waiting", `${t("state.waiting")} · ${waiting.length}`, rows(waiting)),
      stuck && this.banner(c, t("bots.cron_off"), button("go-on", c, { label: t("bots.go_on"), disabled: Boolean(this.busy) }, (_e, cx) =>
        this.act(cx, ["wait", ...going.map((r) => r.id), "--wait", "5"]))),
      going.length && this.section(c, "going", `${t("bots.going")} · ${going.length}`, rows(going)),
      over.length && this.section(c, "recent", t("bots.recent"), rows(over), {
        // Beside the chat there is less room.
        open: Boolean(this.options.overlay),
        tool: more && button("more", c, { label: t("bots.more") }, (_e, cx) => { this.limit = MORE; this.turn += 1; this.refresh(cx); }),
      }),
      !tasks.length && this.note(c, t("bots.no_sent")),
    ].filter(Boolean);
  }

  banner(c, text, action = null) {
    return h_flex().flex_none().flex_wrap().px(12).py(8).gap(10).items_center().rounded(8).bg(c.raised)
      .child(div().flex_1().min_w(160).text_size(12.3).text_color(c.ansi3).child(text)).when(Boolean(action), (el) => el.child(action));
  }

  // What went wrong with the last look. What was there before stays.
  stale(c) {
    if (!this.failed) return null;
    const again = button("again", c, { label: t("bots.retry") }, (_e, cx) => { this.refresh(cx); cx.notify(); });
    if (!this.checked) return this.banner(c, this.failed, again);
    return this.banner(c, `${t("bots.stale", { time: clock(this.checked.getHours(), this.checked.getMinutes()) })} ${this.failed}`, again);
  }

  files(c) {
    const draft = this.texts[this.file], busy = Boolean(this.busy), path = `${this.bot.folder}/${this.file}`;
    const save = (label) => button("text-save", c, { label, primary: true, disabled: busy }, (_e, cx) => this.saveText(this.file, cx));
    const drop = (label) => button("text-drop", c, { label, disabled: busy }, (_e, cx) => { draft.set(draft.base ?? ""); this.look = false; cx.notify(); });
    const look = draft.clash && this.look;
    return v_flex().flex_none().gap(8)
      .child(segments("bot-file", c, [["SOUL.md", `${t("bots.soul")} SOUL.md`], ["MEMORY.md", `${t("bots.memory")} MEMORY.md`]]
        .map(([name, label]) => [name, this.texts[name].dirty ? `${label} •` : label]), this.file, (name) => { this.file = name; this.look = false; }))
      .child(this.note(c, this.file === "SOUL.md" ? t("bots.soul_hint") : t("bots.memory_hint")))
      .child(div().id("bot-text").h(280).flex_none().p(10).rounded(10).border_1().border_color(draft.clash ? c.ansi3 : c.input).bg(look ? c.raised : c.background)
        .when(look, (el) => el.overflow_y_scrollbar().text_size(12.8).children((draft.base ?? "").split("\n").map((line) => div().flex_none().min_h(17).child(line))))
        .when(!look && (draft.base !== undefined || draft.dirty), (el) => el.child(Textarea.new(draft.state).size_full().text_size(12.8).text_color(c.foreground))))
      .when(draft.unread, (el) => el.child(this.note(c, t("bots.file_unread", { path: tilde(path) }), c.ansi1)))
      .when(draft.dirty && !draft.unread, (el) => el.child(h_flex().flex_none().flex_wrap().gap(8).items_center()
        .child(div().flex_1().min_w(140).text_size(12).text_color(c.ansi3).child(draft.clash ? t("bots.file_changed") : t("bots.editing")))
        .when(draft.clash, (x) => x.child(button("text-look", c, { label: look ? t("bots.see_mine") : t("bots.see_theirs") }, (_e, cx) => { this.look = !look; cx.notify(); })))
        .child(drop(draft.clash ? t("bots.use_theirs") : t("edit.cancel")))
        .child(save(draft.clash ? t("bots.save_mine") : t("edit.save")))));
  }

  spaceRow(c, s) {
    return h_flex().flex_none().flex_wrap().gap(8).py(4).pl(16).items_center()
      .child(div().w(130).flex_none().truncate().text_size(12.8).child(spaceName(s.id, s.name)))
      .child(div().id(`path-${s.id}`).flex_1().min_w(120).truncate().text_size(12).text_color(s.work_folder ? c.muted : c.ansi3)
        .tooltip(s.work_folder || t("bots.folder_unset")).child(s.work_folder ? tilde(s.work_folder) : t("bots.folder_unset")))
      .child(button(`work-${s.id}`, c, { label: s.work_folder ? t("bots.change") : t("bots.set") }, () => openWorkFolder(s.id)));
  }

  spaceSection(c) {
    const { folders, core_error, folders_error, spaces_error } = this.data;
    // The command says which are a bot's, also when that bot is broken or deleted.
    const open = this.data.spaces.filter((s) => !s.bot), filed = new Set(folders.flatMap((f) => f.spaces));
    const groups = [
      ...folders.map((f) => [f.id, f.name, paint(c, f.color), open.filter((s) => f.spaces.includes(s.id))]),
      ["none", t("bots.ungrouped"), null, open.filter((s) => !filed.has(s.id))],
    ].filter(([, , , rows]) => rows.length);
    const rows = spaces_error ? [this.note(c, t("error.spaces_error"), c.ansi1)] : core_error ? [] : !groups.length ? [this.note(c, t("bots.no_spaces"))]
      : groups.map(([id, name, color, list]) => {
        const shown = this.folds.get(`group-${id}`) ?? true;
        return v_flex().flex_none()
          .child(h_flex().id(`group-${id}`).h(26).gap(6).items_center().text_size(12).text_color(c.muted).cursor_pointer()
            .on_click((_e, cx) => { this.folds.set(`group-${id}`, !shown); cx.notify(); })
            .child(shown ? "▾" : "▸").when(Boolean(color), (el) => el.child(div().size(8).flex_none().rounded(2).bg(color)))
            .child(div().min_w(0).truncate().child(name)).child(div().text_color(c.dim).child(String(list.length))))
          .when(shown, (el) => el.children(list.map((s) => this.spaceRow(c, s))));
      });
    if (folders_error) rows.unshift(this.note(c, t("error.folders_error"), c.ansi1));
    return this.section(c, "spaces", t("bots.spaces"), [this.note(c, t("work.scope")), ...rows]);
  }

  head(c, bot) {
    const { overlay } = this.options, busy = Boolean(this.busy), name = bot.name ?? bot.id;
    if (this.sure) {
      return h_flex().flex_none().flex_wrap().gap(8).items_center()
        .child(div().flex_1().min_w(180).text_size(12.8).text_color(c.ansi1).child(t("bots.delete_sure", { name })))
        .child(button("delete-no", c, { label: t("edit.cancel") }, (_e, cx) => { this.sure = false; cx.notify(); }))
        .child(button("delete-yes", c, { label: t("menu.delete"), name: "trash", disabled: busy }, (_e, cx) => this.act(cx, ["bot-delete", bot.id], (result) => {
          this.sure = this.menu = false;
          if (result.error === "bot_in_use") this.inUse = result.detail;
          else if (result.error) this.fail(botError(result));
        })));
    }
    const chat = !bot.error && bot.space ? chats(bot) : [], working = opening.has(bot.id);
    const other = chat.length === 1 && !(chat[0].app ?? "").startsWith(bot.agent) ? chat[0].program?.name : null;
    const off = bot.active === false, setup = bot.error ? "" : setupText(bot);
    // Beside the chat there is nothing to open.
    const offer = !bot.error && !bot.space_error && (Boolean(overlay) || !chat.length);
    const label = working ? t("bots.opening") : bot.space && !chat.length ? t("bots.new_chat") : t("bots.open_chat");
    return v_flex().flex_none().gap(8)
      .child(h_flex().flex_wrap().gap(8).items_center()
        .child(bot.error ? icon("shield", 18).text_color(c.ansi1) : agentIcon(bot.agent, c, 20))
        .child(v_flex().flex_1().min_w(120).child(div().text_size(15).font_semibold().truncate().child(name))
          .when(!bot.error, (el) => el.child(div().text_size(11.8).text_color(c.dim).child(other ? t("bots.agent_differs", { agent: setup, now: other }) : setup))))
        .when(offer, (el) => el.child(button("open-chat", c, { label, name: "chat", primary: true, disabled: working || Boolean(this.data.core_error) || (off && !chat.length) },
          (_e, cx) => this.withChat(cx, (cx) => openChat(bot.id, cx)))))
        .when(offer && chat.length === 1 && !hasPanel(chat[0].tab), (el) => el.child(button("open-panel", c, { label: t("bots.open_panel"), disabled: working },
          (_e, cx) => this.withChat(cx, async (cx) => { run("pane.focus", { terminal: chat[0].address }); await addPanel(cx, bot.id, { terminal: chat[0].address, tab: chat[0].tab, space: chat[0].space }); return {}; }))))
        .when(!bot.error, (el) => el.child(iconButton("bot-settings", c, "settings", t("bot.settings.title"), () => openBotEditor(bot.id))))
        .child(iconButton("bot-menu", c, "dots", "", (_e, cx) => { this.menu = !this.menu; cx.notify(); })))
      .when(this.menu, (el) => el.child(h_flex().flex_wrap().gap(8)
        // The command won't touch a folder whose name isn't a bot's.
        .when(bot.error !== "bad_id", (x) => x.child(button("bot-trash", c, { label: t("bots.delete"), name: "trash" }, (_e, cx) => { this.sure = true; cx.notify(); })))
        .child(button("bot-id", c, { label: t("bots.copy_id") }, (_e, cx) => { cx.write_to_clipboard(bot.id); this.menu = false; cx.notify(); }))))
      .when(Boolean(bot.description), (el) => el.child(div().id("bot-about").text_size(12.3).text_color(c.muted).line_height("20px").max_h(60).overflow_hidden().tooltip(bot.description).child(bot.description)))
      .when(off, (el) => el.child(this.banner(c, t("bot.settings.inactive_hint"), button("bot-on", c, { label: t("bot.settings.turn_on"), disabled: busy }, (_e, cx) =>
        this.act(cx, ["bot-save", JSON.stringify({ active: true }), "--id", bot.id])))))
      .when(Boolean(bot.space_error), (el) => el.child(this.banner(c, t("bots.space_ambiguous"))))
      .when(Boolean(this.inUse), (el) => el.child(this.banner(c, t("error.bot_in_use", { field: this.inUse }), button("in-use", c, { label: t("bots.see_routines") }, (_e, cx) => this.toRoutines(cx)))));
  }

  render(c) {
    const { bot, data } = this, stale = this.stale(c);
    const root = v_flex().id("bot-panel").size_full().min_h(0).bg(this.options.overlay ? c.popover : c.background).text_color(c.foreground);
    if (!data) return root.child(stale ? div().p(18).child(stale) : message(c, t("bots.loading")));
    if (this.id === null) return root.child(message(c, t("bots.empty")));
    const body = v_flex().id("bot-rows").flex_1().min_h(0).overflow_y_scrollbar().p(18).gap(16).when(Boolean(stale), (el) => el.child(stale))
      .when(Boolean(data.core_error), (el) => el.child(this.banner(c, t("routines.core_down"))));
    if (this.id === ALL) return root.child(body.child(div().text_size(15).font_semibold().child(t("bots.all_sent"))).children(this.taskSections(c)));
    if (!bot) {
      return root.child(body.child(this.note(c, t("bots.gone"))).when(Boolean(data.home), (el) => el.child(this.note(c, tilde(`${data.home}/bots/${this.id}`))))
        .children(this.unsaved.map((name) => v_flex().id(`left-${name}`).flex_none().gap(8).child(this.note(c, t("bots.left", { file: name }), c.ansi3))
          .child(div().h(200).flex_none().p(10).rounded(10).border_1().border_color(c.input).bg(c.background)
            .child(Textarea.new(this.texts[name].state).size_full().text_size(12.8).text_color(c.foreground))))));
    }
    const full = body.child(this.head(c, bot));
    if (bot.error) return root.child(full.child(this.note(c, [botError(bot), bot.detail].filter(Boolean).join(" "))));
    const own = this.routines.filter((r) => !r.error && r.target === `bot:${bot.id}`).length;
    return root.child(full.children(this.jobSections(c, bot)).children(this.taskSections(c))
      .child(h_flex().flex_none().gap(8).items_center().child(div().flex_1().min_w(0).text_size(12).font_medium().text_color(c.muted).child(`${t("bots.own_routines")} · ${own}`))
        .child(button("own-routines", c, { label: t("bots.see_routines") }, (_e, cx) => this.toRoutines(cx))))
      .child(this.files(c))
      .child(this.spaceSection(c)));
  }
}

export class Bots {
  // options.back and options.shown: see swap() in screen.js.
  constructor(options, cx) {
    this.options = options;
    this.front = null; // The routines, while they are shown in this dialog.
    this.form = null; // What becomes of the form for a new bot.
    // One panel does the reading for both sides.
    this.panel = new BotPanel({
      overlay: options.overlay,
      pick: (bots, waiting) => this.pick(bots, waiting),
      shown: () => !this.front && options.shown?.() !== false,
      routines: (cx, target) => this.swap(cx, target),
    }, cx);
  }

  swap(cx, target = null) {
    if (this.options.back) this.options.back(target);
    else {
      this.other ??= new Screen({ overlay: this.options.overlay, back: () => { this.front = null; }, shown: () => this.front !== null }, cx);
      if (target) this.other.show(target);
      this.front = this.other;
    }
    cx.notify();
  }

  // The bot just made here, else what is shown, else the last one, else one that waits, else the first.
  pick(bots, waiting) {
    const { id } = this.panel, made = bots.find((b) => b.id === this.form?.made);
    if (made && made.id !== id) return made.id;
    if (made) this.form = null;
    const has = (x) => bots.some((b) => b.id === x);
    // A bot that is gone stays while there is text of the person's that can't be saved any more.
    if (id === ALL || has(id) || this.panel.unsaved.length) return id;
    return has(last) ? last : waiting.find((r) => has(r.bot))?.bot ?? bots[0]?.id ?? null;
  }

  make() { this.form = openBotEditor(); }

  row(c, id, name, mark, waiting, unread = false) {
    const { panel } = this;
    return h_flex().id(`bot-${id}`).h(36).px(10).gap(9).flex_none().items_center().rounded(8).text_size(13).cursor_pointer()
      .when(id === panel.id, (el) => el.bg(c.selected).font_medium()).hover((s) => s.bg(c.hover))
      .on_click((_e, cx) => { if (id === panel.id) return; this.form = null; panel.show(id); panel.refresh(cx); cx.notify(); })
      .child(mark).child(div().id(`bot-${id}-name`).flex_1().min_w(0).truncate().tooltip(name).child(name))
      .when(unread, (el) => el.child(dot(c)))
      .when(waiting > 0, (el) => el.child(h_flex().h(16).px(5).items_center().rounded(8).bg(c.blocked).text_color(c.background).text_size(10.5).font_semibold().child(String(waiting))));
  }

  render(c) {
    if (this.front) return this.front.render(c);
    const { panel } = this, bots = panel.data?.bots, waiting = asks(panel.open);
    const twin = (b) => bots.some((x) => x.id !== b.id && x.name === b.name); // Told apart by the end of their ids.
    return v_flex().id("bots").size_full().min_h(0).bg(c.popover).text_color(c.foreground)
      .child(topBar(c, "bots", { asks: waiting.length > 0, swap: (cx) => this.swap(cx), refresh: (cx) => panel.refresh(cx), close: () => closeOverlay(this.options.overlay) }))
      .child(h_flex().flex_1().min_h(0).items_start().border_t_1().border_color(c.border)
        .child(v_flex().id("bot-list").w(220).h_full().flex_none().min_h(0).overflow_y_scrollbar().p(10).gap(2).border_r_1().border_color(c.border)
          .child(button("bot-new", c, { label: t("bots.new"), name: "plus", primary: bots?.length === 0, disabled: !bots }, () => this.make())).child(div().h(6).flex_none())
          .when(Boolean(bots), (el) => el.child(this.row(c, ALL, t("bots.all_sent"), icon("clock", 15).text_color(c.muted), waiting.length))
            .children(bots.map((b) => this.row(c, b.id, b.name ? (twin(b) ? `${b.name} · ${b.id.slice(-4)}` : b.name) : b.id,
              b.error ? icon("shield", 15).text_color(c.ansi1) : agentIcon(b.agent, c, 15), waiting.filter((r) => r.bot === b.id).length, b.unread > 0)))))
        .child(div().flex_1().h_full().min_w(0).min_h(0).child(panel.render(c))));
  }
}