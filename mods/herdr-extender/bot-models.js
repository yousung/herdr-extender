// The part of the bot dialog where the agent, its model, how hard it thinks and its permission are chosen.
import { div } from "gpui-kit";
import { InputState, h_flex, v_flex } from "gpui-base";
import { call } from "./api.js";
import { t } from "./i18n.js";
import { agentIcon, agentName, button, icon, iconButton, input, segments } from "./ui.js";

const AGENTS = ["claude", "codex"];
// What the command takes as a model.
const MODEL = /^[A-Za-z0-9][A-Za-z0-9._:/+[\]-]{0,127}$/;

// A level the words don't know keeps its own name.
export function effortName(effort) {
  if (effort === null) return t("bot.models.default");
  const key = `bot.effort.${effort}`, text = t(key);
  return text === key ? effort : text;
}

export const setupText = ({ agent, model, effort }) => [agentName(agent), model, effort && effortName(effort)].filter(Boolean).join(" · ");

// The two permissions with what each means. more: what else there is to say.
export function permissions(id, c, { agent, permission }, pick, more = null) {
  const full = permission === "full", line = (text) => div().flex_none().text_size(11.5).text_color(full ? c.ansi3 : c.dim).child(text);
  return v_flex().flex_none().gap(6)
    .child(segments(id, c, ["full", "ask"].map((p) => [p, t(`edit.permission.${p}`)]), permission, pick))
    .child(line(full ? t("bot.settings.full_hint") : agent === "codex" ? t("bot.settings.ask_hint_codex") : t("bot.settings.ask_hint")))
    .child(line(t("bot.settings.tasks_full")))
    .when(Boolean(more), (el) => el.child(line(more)));
}

export class ModelPicker {
  // now: {agent, model, effort, permission}. done(choice) ends it, with null when nothing was chosen.
  constructor(now, cx, done, column = "models") {
    this.start = now;
    this.now = { ...now };
    this.done = done;
    this.column = column; // The one the arrow keys move in.
    this.lists = new Map(); // What the command said, by agent. Asked for once each time this is opened.
    this.loading = new Set();
    this.reset = false; // The level was dropped, because the model doesn't have it.
    this.search = InputState.new({ placeholder: t("bot.models.search") });
    this.search.on("change", (_e, cx) => cx.notify());
    this.search.on("submit", (_e, cx) => this.enter(cx));
    this.search.focus();
    this.load(cx);
  }

  get list() { return this.lists.get(this.now.agent); }

  // Kept by agent, so a late answer never shows up under the other one.
  load(cx) {
    const { agent } = this.now;
    if (this.loading.has(agent)) return;
    this.loading.add(agent);
    cx.spawn(async (cx) => {
      const found = await call("bot-models", agent);
      this.loading.delete(agent);
      this.lists.set(agent, found.error ? { source: "none", models: [], efforts: [], problem: found.error } : found);
      cx.notify();
    });
  }

  pickAgent(agent, cx) {
    if (agent === this.now.agent) return;
    const { start } = this, same = agent === start.agent;
    Object.assign(this.now, { agent, model: same ? start.model : null, effort: same ? start.effort : null });
    this.reset = false;
    this.search.set_value("");
    if (!this.lists.has(agent)) this.load(cx);
  }

  // The levels the chosen model is known to have.
  levels() {
    const { list } = this;
    return list ? list.models.find((m) => m.id === this.now.model)?.efforts ?? list.efforts ?? [] : [];
  }

  pickModel(id) {
    if (id === this.now.model) return;
    this.now.model = id;
    this.reset = this.now.effort !== null && !this.levels().includes(this.now.effort);
    if (this.reset) this.now.effort = null;
  }

  pickEffort(effort) {
    this.now.effort = effort;
    this.reset = false;
  }

  // What is chosen stays in sight, also when the list doesn't have it.
  models() {
    const { list, now } = this, words = this.search.value().trim().toLowerCase();
    const listed = list?.models ?? [];
    const kept = now.model !== null && !listed.some((m) => m.id === now.model) ? [{ id: now.model, label: now.model, kept: true }] : [];
    const found = listed.filter((m) => !words || [m.label, m.id].some((x) => x.toLowerCase().includes(words)));
    return words ? found : [{ id: null, label: t("bot.models.cli_default") }, ...kept, ...found];
  }

  // The searched text as an ID of its own, when it can be one that isn't listed.
  typed() {
    const text = this.search.value().trim();
    return MODEL.test(text) && !this.list?.models.some((m) => m.id === text) ? text : null;
  }

  efforts() {
    const levels = this.levels(), { effort } = this.now;
    return [null, ...(effort !== null && !levels.includes(effort) ? [effort] : []), ...levels];
  }

  take(id) {
    this.pickModel(id);
    this.search.set_value("");
  }

  enter(cx) {
    if (this.search.value().trim()) {
      const first = this.models()[0]?.id ?? this.typed();
      if (first) this.take(first);
    } else this.done(this.now);
    cx.notify();
  }

  key(e, cx) {
    if (e.key === "escape") this.done(null);
    else if (e.key === "tab") this.column = this.column === "models" ? "efforts" : "models";
    else if (e.key === "up" || e.key === "down") {
      const models = this.column === "models", ids = models ? this.models().map((m) => m.id) : this.efforts();
      if (!ids.length) return;
      const now = ids.indexOf(models ? this.now.model : this.now.effort), step = e.key === "down" ? 1 : -1;
      const next = ids[now < 0 ? 0 : Math.max(0, Math.min(ids.length - 1, now + step))];
      if (models) this.pickModel(next); else this.pickEffort(next);
    } else return;
    cx.stop_propagation();
    cx.notify();
  }

  row(c, id, on, label, note, pick) {
    return h_flex().id(id).min_h(32).px(9).py(5).gap(8).flex_none().items_center().rounded(7).text_size(12.8).cursor_pointer()
      .when(on, (el) => el.bg(c.selected).font_medium()).when(!on, (el) => el.hover((s) => s.bg(c.hover)))
      .on_click((_e, cx) => { pick(); cx.notify(); })
      .child(v_flex().flex_1().min_w(0).child(div().id(`${id}-label`).truncate().tooltip(label).child(label))
        .when(Boolean(note), (el) => el.child(div().text_size(11.3).text_color(c.dim).child(note))))
      .when(on, (el) => el.child(icon("check", 13)));
  }

  // What there is to know about the list itself.
  about() {
    const { list } = this;
    if (!list) return t("bot.models.loading");
    const problem = { cli_missing: t("bot.models.cli_missing"), catalog_timeout: t("bot.models.timeout"), catalog_invalid: t("bot.models.invalid"), catalog_empty: t("bot.models.none") };
    if (list.problem) return problem[list.problem] ?? t("bot.models.invalid");
    return list.source === "help" ? t("bot.models.examples") : t("bot.models.installed", { agent: agentName(this.now.agent) });
  }

  modelNote(m) {
    if (m.kept) return this.list?.source === "bundled" && !this.list.problem ? t("bot.models.unlisted") : t("bot.models.unchecked");
    return m.id !== null && m.label !== m.id ? m.id : null;
  }

  effortNote(effort) {
    const { list, now } = this;
    if (effort === null) {
      const usual = list?.models.find((m) => m.id === now.model)?.default_effort;
      return usual ? effortName(usual) : null;
    }
    if (this.levels().includes(effort)) return null;
    return this.levels().length ? t("bot.models.effort_unsupported") : t("bot.models.unchecked");
  }

  render(c) {
    const { now, column } = this, typed = this.typed(), models = this.models(), words = this.search.value().trim();
    const agent = (a) => h_flex().gap(7).items_center().child(agentIcon(a, c, 14)).child(agentName(a));
    const part = (key, el) => el.h_full().min_h(0).p(6).gap(2).rounded(10).border_1().border_color(column === key ? c.input : c.border).bg(c.background).overflow_y_scrollbar();
    return v_flex().id("bot-models").flex_1().min_h(0).on_key_down((e, cx) => this.key(e, cx))
      .child(v_flex().flex_1().min_h(0).p(18).gap(12)
        .child(h_flex().flex_none().gap(8).items_center().child(input(c, this.search))
          .child(iconButton("models-again", c, "refresh", t("bot.models.again"), (_e, cx) => { this.load(cx); cx.notify(); })))
        .child(h_flex().flex_none().flex_wrap().gap(10).items_center()
          .child(segments("model-agent", c, AGENTS.map((a) => [a, agent(a)]), now.agent, (a, cx) => this.pickAgent(a, cx)))
          .child(div().flex_1().min_w(180).text_size(11.8).text_color(this.list?.problem ? c.ansi3 : c.dim).child(this.about())))
        .child(h_flex().flex_1().min_h(0).gap(10).items_start()
          .child(part("models", v_flex().id("model-rows").flex_1().min_w(0))
            .children(models.map((m) => this.row(c, `model-${m.id ?? "default"}`, m.id === now.model, m.label, this.modelNote(m), () => { this.column = "models"; this.take(m.id); })))
            .when(Boolean(words) && !models.length, (el) => el.child(div().p(9).text_size(12).text_color(c.dim).child(t("bot.models.no_match"))))
            .when(Boolean(typed), (el) => el.child(this.row(c, "model-typed", false, t("bot.models.use_id", { id: typed }), null, () => this.take(typed))))
            .when(!words, (el) => el.child(div().px(9).py(6).text_size(11.5).text_color(c.dim).child(t("bot.models.type_id")))))
          .child(part("efforts", v_flex().id("effort-rows").w(180).flex_none())
            .child(div().px(9).py(4).flex_none().text_size(11.5).text_color(c.dim).child(t("bot.settings.effort")))
            .children(this.efforts().map((x) => this.row(c, `effort-${x ?? "default"}`, x === now.effort, effortName(x), this.effortNote(x), () => { this.column = "efforts"; this.pickEffort(x); })))))
        .when(this.reset, (el) => el.child(div().flex_none().text_size(12).text_color(c.ansi3).child(t("bot.models.effort_reset"))))
        .child(permissions("model-permission", c, now, (p) => { now.permission = p; })))
      .child(h_flex().h(58).px(18).gap(8).flex_none().items_center().border_t_1().border_color(c.border).child(div().flex_1())
        .child(button("models-cancel", c, { label: t("edit.cancel") }, (_e, cx) => { this.done(null); cx.notify(); }))
        .child(button("models-done", c, { label: t("bot.models.choose"), primary: true }, (_e, cx) => { this.done(now); cx.notify(); })));
  }
}