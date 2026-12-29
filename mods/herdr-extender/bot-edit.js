// The dialog that makes a bot, or changes its settings.
import { div } from "gpui-kit";
import { InputState, Textarea, TextareaState, h_flex, v_flex } from "gpui-base";
import { closeOverlay, openOverlay } from "herdr";
import { MOD, call, change, changedAt } from "./api.js";
import { ModelPicker, effortName, permissions, setupText } from "./bot-models.js";
import { language, t, until } from "./i18n.js";
import { agentIcon, button, failText, field, icon, iconButton, input, message, reread, segments, tilde, toggle } from "./ui.js";

// Answers with what becomes of a new bot's form: made, the id of its bot once there is one.
export function openBotEditor(id = null) {
  if (!id) form = { made: null };
  openOverlay({ mod: MOD, kind: "dialog", modal: true, width: 620, height: id ? 0.9 : 640, props: { role: "bot-edit", id } });
  return form;
}
let form = { made: null }; // The one opened last.

// The shared words for these speak of routines.
export const botError = (result) =>
  ({ not_found: t("bots.gone"), bad_file: t("bots.broken"), bad_id: t("bots.bad_id") })[result.error] ?? failText(result);

// A bot nobody has set up.
const FRESH = {
  name: "", description: "", agent: "claude", model: null, effort: null, permission: "full", active: true,
  schedules: { look_around: false, every_hours: 4, memory: false },
  notifications: { mute: false, permission: true, done: true, failed: true },
};
const HOURS = [4, 6, 8, 12];
const SETUP = ["agent", "model", "effort"]; // A level belongs to a model and a model to an agent, so they are saved together.
const JOBS = ["schedules.look_around", "schedules.memory"];
const inside = (value) => typeof value === "object" && value !== null;

// The settings by dotted key, and back.
const flat = (bot) => Object.fromEntries(Object.entries(FRESH).flatMap(([key, usual]) =>
  inside(usual) ? Object.entries(usual).map(([k, value]) => [`${key}.${k}`, bot?.[key]?.[k] ?? value]) : [[key, bot?.[key] ?? usual]]));
function nested(values) {
  const all = {};
  for (const [key, value] of Object.entries(values)) {
    const [first, second] = key.split(".");
    if (second) (all[first] ??= {})[second] = value;
    else all[first] = value;
  }
  return all;
}

// What was typed and not saved, by bot, for when the dialog is closed by mistake.
const unsaved = new Map();

export class BotEditor {
  constructor(options, cx) {
    this.options = options;
    this.ready = false;
    this.problem = null;
    this.picker = null;
    this.sure = false; // Whether to delete it is being asked.
    this.data = null;
    if (!options.id) return this.fill(flat(null), cx);
    this.load(cx);
    cx.timer.every(1000, (cx) => { if (!this.reading && !this.saving && this.seen !== changedAt()) this.load(cx); });
  }

  load(cx) {
    reread(this, cx, async () => {
      this.seen = changedAt();
      const data = await call("bots"), found = data.bots?.find((b) => b.id === this.options.id);
      this.trouble = data.error || !found || found.error ? botError(data.error ? data : found ?? { error: "not_found" }) : null;
      if (!data.error) this.data = data;
      if (this.trouble) return;
      this.bot = found;
      if (this.ready) this.take(flat(found));
      else this.fill(flat(found), cx);
    });
  }

  fill(base, cx) {
    const kept = unsaved.get(this.options.id ?? "");
    this.restored = Boolean(kept);
    this.base = kept?.base ?? base;
    this.values = { ...(kept?.values ?? base) };
    this.name = InputState.new({ value: this.values.name, placeholder: t("bots.name_hint") });
    this.about = TextareaState.new({ value: this.values.description, placeholder: t("bot.settings.description_hint") });
    this.name.on("change", (_e, cx) => { this.keep(); cx.notify(); });
    this.about.on("change", (_e, cx) => { this.keep(); cx.notify(); });
    this.name.on("submit", (_e, cx) => this.save(cx));
    this.ready = true;
    this.take(base);
    if (!this.options.id) { this.name.focus(); cx.timer.after(300, () => { if (!this.picker) this.name.focus(); }); }
  }

  get now() { return { ...this.values, name: this.name.value().trim(), description: this.about.value() }; }

  // The keys the person changed.
  get changed() {
    const { now, base } = this, keys = Object.keys(now).filter((key) => now[key] !== base[key]);
    return keys.some((key) => SETUP.includes(key)) ? [...new Set([...keys, ...SETUP])] : keys;
  }

  keep() {
    const key = this.options.id ?? "";
    if (this.changed.length) unsaved.set(key, { values: this.now, base: this.base });
    else { unsaved.delete(key); this.restored = false; }
  }

  set(values) {
    Object.assign(this.values, values);
    if ("name" in values) this.name.set_value(values.name);
    if ("description" in values) this.about.set_value(values.description);
    this.problem = null;
    this.keep();
  }

  // What is saved now. It replaces what the person hasn't changed.
  take(next) {
    const mine = this.changed, others = Object.keys(next).filter((key) => !mine.includes(key) && next[key] !== this.base[key]);
    const problem = this.problem;
    this.base = next;
    this.set(Object.fromEntries(others.map((key) => [key, next[key]])));
    this.problem = problem;
  }

  drop() {
    unsaved.delete(this.options.id ?? "");
    this.restored = false;
    this.set(this.base);
  }

  close() { closeOverlay(this.options.overlay); }

  save(cx) {
    const { id } = this.options, { now, changed, base } = this;
    if (this.saving || this.trouble || !now.name || (id && !changed.length)) return;
    const values = nested(Object.fromEntries(changed.map((key) => [key, now[key]])));
    // The jobs write in the language that was shown when the person turned them on.
    const first = JOBS.some((key) => now[key]) && !JOBS.some((key) => base[key]);
    const mine = form;
    this.saving = true;
    this.problem = null;
    cx.notify();
    cx.spawn(async (cx) => {
      const known = id ? null : (await call("bots")).bots?.map((b) => b.id);
      const result = await change("bot-save", JSON.stringify(id ? values : { name: now.name, agent: now.agent, ...values }),
        ...(id ? ["--id", id] : []), ...(!id || first ? ["--language", language()] : []));
      // Without an answer it may have been made all the same, and a second one would be a surprise.
      // Asked with change(), so the screens read again and show it.
      const lost = known && ["core_failed", "other"].includes(result.error) ? (await change("bots")).bots ?? [] : [];
      const found = lost.filter((b) => !known.includes(b.id) && b.name === now.name);
      this.saving = false;
      if (!result.error || found.length) {
        // Of several, nobody can say which one is ours.
        if (!id) mine.made = result.error ? (found.length === 1 ? found[0].id : null) : result.id;
        unsaved.delete(id ?? "");
        return this.close();
      }
      const label = { name: t("edit.name"), description: t("bot.settings.description"), model: t("bot.settings.model"), effort: t("bot.settings.effort") }[result.detail];
      this.problem = botError(label ? { ...result, detail: label } : result);
      cx.notify();
    });
  }

  remove(cx) {
    const { id } = this.options;
    if (this.saving) return;
    this.saving = true;
    cx.spawn(async (cx) => {
      const result = await change("bot-delete", id);
      this.saving = this.sure = false;
      if (!result.error) { unsaved.delete(id); return this.close(); }
      this.inUse = result.error === "bot_in_use";
      this.problem = result.error === "still_running" ? t("bot.settings.still_running") : botError(result);
      cx.notify();
    });
  }

  pick(cx, column) {
    const { agent, model, effort, permission } = this.values;
    const start = { agent, model, effort, permission };
    this.picker = new ModelPicker(start, cx, (choice) => {
      this.picker = null;
      if (!choice) return;
      // Only what was changed there: the rest may have been read again since.
      const keys = SETUP.some((key) => choice[key] !== start[key]) ? [...SETUP] : [];
      if (choice.permission !== permission) keys.push("permission");
      this.set(Object.fromEntries(keys.map((key) => [key, choice[key]])));
    }, column);
    cx.notify();
  }

  // The rows that belong together, with a line between them.
  card(c, rows) {
    return v_flex().flex_none().rounded(10).border_1().border_color(c.border).bg(c.raised)
      .children(rows.filter(Boolean).map((row, i) => row.when(i > 0, (el) => el.border_t_1().border_color(c.border))));
  }

  group(c, title, rows) {
    return v_flex().flex_none().gap(6).child(div().px(2).text_size(12).font_medium().text_color(c.muted).child(title)).child(this.card(c, rows));
  }

  // One setting: its name and what it means on the left, the control on the right.
  row(c, mark, label, control, hint = null) {
    return h_flex().px(14).py(10).gap(12).flex_none().items_center()
      .when(Boolean(mark), (el) => el.child(icon(mark, 15).text_color(c.muted)))
      .child(v_flex().flex_1().min_w(0).gap(2).child(div().text_size(12.8).child(label))
        .when(Boolean(hint), (el) => el.child(div().text_size(11.5).text_color(c.dim).child(hint))))
      .child(h_flex().flex_none().max_w_1_2().gap(8).items_center().child(control));
  }

  choice(c, id, value, column) {
    return h_flex().id(id).h(28).px(9).gap(7).min_w(0).items_center().rounded(7).text_size(12.5).text_color(c.muted).cursor_pointer()
      .hover((s) => s.bg(c.hover)).on_click((_e, cx) => this.pick(cx, column)).child(div().min_w(0).truncate().child(value)).child("›");
  }

  toggle(c, key, label, locked = false) {
    const on = this.values[key];
    return div().opacity(locked ? 0.45 : 1).child(toggle(`set-${key}`, c, on, label, (_e, cx) => { if (!locked) this.set({ [key]: !on }); cx.notify(); }));
  }

  setupCard(c) {
    const { values: v, base } = this, { id } = this.options;
    const less = id && base.permission === "full" && v.permission === "ask" ? t("bot.settings.open_chat_full") : null;
    return this.card(c, [
      this.row(c, "bot", t("bot.settings.agent_model"), h_flex().min_w(0).gap(4).items_center().child(agentIcon(v.agent, c, 14))
        .child(this.choice(c, "pick-model", setupText({ agent: v.agent, model: v.model ?? t("bot.models.cli_default"), effort: null }), "models"))),
      this.row(c, null, t("bot.settings.effort"), this.choice(c, "pick-effort", effortName(v.effort), "efforts")),
      v_flex().px(14).py(10).gap(8).flex_none().child(h_flex().gap(12).items_center().child(icon("shield", 15).text_color(c.muted)).child(div().text_size(12.8).child(t("edit.permission"))))
        .child(permissions("bot-permission", c, v, (permission) => this.set({ permission }), less)),
    ]);
  }

  // When a job runs next, as far as that is sure.
  nextRun(job) {
    const key = `schedules.${job}`, v = this.values, at = this.bot?.next?.[job];
    if (!v[key] || !v.active || this.data?.cron === false) return null;
    if (["active", key, ...(job === "look_around" ? ["schedules.every_hours"] : [])].some((x) => v[x] !== this.base[x])) return t("bot.settings.next_after_save");
    return at ? t("bot.settings.next", { when: until(at) }) : null;
  }

  schedules(c) {
    const v = this.values, hours = v["schedules.every_hours"], looks = v["schedules.look_around"], tidies = v["schedules.memory"];
    const most = (looks ? 24 / hours : 0) + (tidies ? 1 : 0), words = (...all) => all.filter(Boolean).join(" ");
    return v_flex().flex_none().gap(6).opacity(v.active ? 1 : 0.6)
      .child(this.group(c, t("bot.settings.schedule"), [
        this.row(c, "eye", t("bot.jobs.look_around"), this.toggle(c, "schedules.look_around", t("bot.jobs.look_around")), words(t("bot.settings.look_around_hint"), this.nextRun("look_around"))),
        looks && h_flex().px(14).py(10).gap(10).flex_none().flex_wrap().items_center().child(div().flex_1().min_w(120).text_size(12.3).text_color(c.muted).child(t("bot.settings.every")))
          .child(segments("every", c, HOURS.map((n) => [n, t("bot.settings.hours", { n })]), hours, (n) => this.set({ "schedules.every_hours": n }))),
        this.row(c, "moon", t("bot.jobs.memory"), this.toggle(c, "schedules.memory", t("bot.jobs.memory")), words(t("bot.settings.memory_hint"), this.nextRun("memory"))),
      ]))
      .child(div().px(2).text_size(11.5).text_color(c.dim).child(most ? t("bot.settings.most", { n: most }) : t("bot.settings.no_schedule")))
      .when(most > 0 && this.data?.cron === false, (el) => el.child(div().px(2).text_size(11.5).text_color(c.ansi3).child(t("bot.settings.cron_off"))));
  }

  notices(c) {
    const mute = this.values["notifications.mute"], kind = (key, label) => this.row(c, null, label, this.toggle(c, `notifications.${key}`, label, mute));
    return this.group(c, t("bot.settings.notices"), [
      this.row(c, null, t("bot.settings.mute"), this.toggle(c, "notifications.mute", t("bot.settings.mute")), t("bot.settings.mute_hint")),
      kind("permission", t("bot.settings.notice_permission")), kind("done", t("bot.settings.notice_done")), kind("failed", t("bot.settings.notice_failed")),
    ]);
  }

  removal(c) {
    const busy = Boolean(this.saving);
    if (!this.sure) {
      return h_flex().flex_none().child(button("bot-remove", c, { label: t("bots.delete"), name: "trash", disabled: busy }, (_e, cx) => {
        if (this.changed.length) this.problem = t("bot.settings.save_first");
        else { this.sure = true; this.problem = null; }
        cx.notify();
      }));
    }
    return h_flex().flex_none().flex_wrap().gap(8).items_center()
      .child(div().flex_1().min_w(180).text_size(12.5).text_color(c.ansi1).child(t("bots.delete_sure", { name: this.now.name })))
      .child(button("bot-remove-no", c, { label: t("edit.cancel") }, (_e, cx) => { this.sure = false; cx.notify(); }))
      .child(button("bot-remove-yes", c, { label: t("menu.delete"), name: "trash", disabled: busy }, (_e, cx) => this.remove(cx)));
  }

  unread(c) {
    const { data } = this, { id } = this.options;
    return v_flex().p(18).gap(12).child(div().text_size(13).text_color(c.ansi1).child(this.trouble))
      .when(Boolean(data?.home), (el) => el.child(div().text_size(12).text_color(c.dim).child(tilde(`${data.home}/bots/${id}`))))
      .child(h_flex().child(button("bot-again", c, { label: t("bots.retry") }, (_e, cx) => { this.load(cx); cx.notify(); })));
  }

  render(c) {
    const { id } = this.options, { picker } = this;
    const title = picker ? t("bot.settings.agent_model") : id ? `${this.bot?.name ?? id} / ${t("bot.settings.title")}` : t("bots.new");
    const root = v_flex().id("bot-edit").size_full().min_h(0).bg(c.popover).text_color(c.foreground)
      .child(h_flex().h(48).px(18).gap(8).flex_none().items_center().border_b_1().border_color(c.border)
        .child(div().flex_1().min_w(0).truncate().text_size(14).font_semibold().child(title))
        .child(iconButton("bot-edit-close", c, "x", "", () => this.close())));
    if (!this.ready) return root.child(this.trouble ? this.unread(c) : message(c, t("bot.settings.loading")));
    if (picker) return root.child(picker.render(c));
    const { changed, values } = this, named = Boolean(this.name.value().trim()), busy = Boolean(this.saving);
    return root
      .child(v_flex().id("bot-form").flex_1().min_h(0).overflow_y_scrollbar().p(18).gap(16)
        .when(Boolean(this.trouble), (el) => el.child(this.unread(c)))
        .when(this.restored, (el) => el.child(h_flex().flex_none().flex_wrap().px(12).py(8).gap(10).items_center().rounded(8).bg(c.raised)
          .child(div().flex_1().min_w(160).text_size(12.3).text_color(c.ansi3).child(t("bot.settings.restored")))
          .child(button("bot-drop", c, { label: t("bot.settings.drop") }, (_e, cx) => { this.drop(); cx.notify(); }))))
        .child(field(c, t("edit.name"), input(c, this.name)))
        .child(field(c, t("bot.settings.description"), div().h(id ? 72 : 110).p(10).rounded(8).border_1().border_color(c.input).bg(c.background)
          .child(Textarea.new(this.about).size_full().text_size(12.8).text_color(c.foreground)), id ? t("bot.settings.description_later") : t("bot.settings.description_soul")))
        .child(field(c, t("edit.agent"), this.setupCard(c), id ? t("bot.settings.next_chat") : null))
        .when(Boolean(id), (el) => el
          .child(this.card(c, [this.row(c, "pulse", t("bot.settings.active"), this.toggle(c, "active", t("bot.settings.active")), values.active ? t("bot.settings.active_hint") : t("bot.settings.inactive_hint"))]))
          .child(this.schedules(c)).child(this.notices(c)).child(this.removal(c))))
      .child(h_flex().min_h(58).px(18).py(10).gap(8).flex_none().items_center().border_t_1().border_color(c.border)
        .child(div().flex_1().min_w(0).text_size(12).text_color(c.ansi1).child(this.problem ?? ""))
        .when(Boolean(this.inUse), (el) => el.child(button("bot-in-use", c, { label: t("bots.see_routines") }, () => {
          this.close();
          openOverlay({ mod: MOD, kind: "dialog", width: 0.92, height: 0.9, props: { target: `bot:${id}` } });
        })))
        .child(button("bot-edit-cancel", c, { label: t("edit.cancel") }, () => { unsaved.delete(id ?? ""); this.close(); }))
        .child(button("bot-edit-save", c, {
          label: busy ? t("bot.settings.saving") : id ? t("edit.save") : t("bots.make"), primary: true, disabled: busy || !named || Boolean(this.trouble) || (Boolean(id) && !changed.length),
        }, (_e, cx) => this.save(cx))));
  }
}