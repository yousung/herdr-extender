// The dialog that makes or edits a routine.
import { div } from "gpui-kit";
import { InputState, Textarea, TextareaState, h_flex, v_flex } from "gpui-base";
import { closeOverlay, spaces } from "herdr";
import { call, change, errorText } from "./api.js";
import { t } from "./i18n.js";
import { agentIcon, agentName, button, field, icon, iconButton, input, message, segments, tilde, toggle } from "./ui.js";
import { pickInto } from "./work-folder.js";

const KINDS = ["hourly", "daily", "weekdays", "weekly", "custom"];
const two = (n) => String(n).padStart(2, "0");
// Commas part tools, but not inside a rule such as Bash(git a, b).
const tools = (text) => text.split(/,(?![^(]*\))/).map((x) => x.trim()).filter(Boolean);

export class Editor {
  constructor(options, cx) {
    this.options = options;
    this.ready = false;
    this.problem = null;
    this.advanced = false;
    cx.spawn(async (cx) => {
      // Without an answer about bots, routines for spaces still work.
      const [data, known] = [await call("list"), await call("bots")];
      const found = data.routines?.find((r) => r.id === options.id);
      if (data.error) this.problem = errorText(data);
      else if (options.id && !found) this.problem = t("error.not_found");
      else this.fill(found, data, known, cx);
      cx.notify();
    });
  }

  fill(r, listed, known, cx) {
    const bots = (known.bots ?? []).filter((b) => !b.error), own = new Set((known.spaces ?? []).filter((s) => s.bot).map((s) => s.id));
    const twin = (b) => bots.some((x) => x.id !== b.id && x.name === b.name);
    this.targets = [
      // The app knows what an unnamed space is called now; the core only its folder.
      ...listed.spaces.map((s) => ({ key: `space:${s.id}`, name: spaces().find((x) => x.id === s.id)?.name ?? s.name, folder: s.folder, own: own.has(s.id) })),
      ...bots.map((b) => ({
        key: `bot:${b.id}`, name: twin(b) ? `${b.name} · ${b.id.slice(-4)}` : b.name, folder: b.folder, bot: true,
        note: b.space_error ? t("bots.space_ambiguous") : b.space || known.core_error ? "" : t("edit.chat_closed"),
      })),
    ].filter((x) => !x.own || x.key === r?.target); // A bot's space is there as the bot.
    if (r?.target && !this.targets.some((x) => x.key === r.target)) {
      // It stays chosen: the person decides what comes in its place.
      const bot = r.target.startsWith("bot:"), id = r.target.slice(r.target.indexOf(":") + 1);
      const unsure = bot ? known.error : listed.core_error;
      this.targets.unshift({ key: r.target, name: unsure ? id : t("edit.target_gone", { id }), folder: "", bot });
    }
    const view = r?.schedule_view ?? { kind: "daily", hour: 9, minute: 0, day: null };
    this.values = {
      enabled: r?.enabled ?? true,
      agent: r?.agent ?? "claude",
      permission: r?.permission ?? "full",
      session: r?.session ?? "new",
      close_when_done: r?.close_when_done ?? true,
      target: r?.target ?? "",
    };
    this.kind = view.kind;
    this.day = view.day ?? 1;
    const line = (value, placeholder = "") => {
      const state = InputState.new({ value, placeholder });
      state.on("change", (_e, cx) => cx.notify());
      return state;
    };
    this.name = line(r?.name ?? "", t("edit.name_hint"));
    this.prompt = TextareaState.new({ value: r?.prompt ?? "", placeholder: t("edit.prompt_hint") });
    this.prompt.on("change", (_e, cx) => cx.notify());
    this.args = line(r?.args ?? "", "--model sonnet");
    this.folder = line(r?.folder ?? "", "~/Projects/app");
    this.time = line(view.hour === null ? "09:00" : `${two(view.hour)}:${two(view.minute)}`);
    this.minute = line(String(view.minute ?? 0));
    this.cron = line(r?.schedule ?? "0 9 * * *");
    this.allow = line((r?.allow ?? []).join(", "), "Read, Bash(git *)");
    this.precheck = line(r?.precheck ?? "");
    this.timeout = line(String(r?.timeout_minutes ?? 60));
    this.ready = true;
    if (!r) { this.name.focus(); cx.timer.after(300, () => this.name.focus()); }
  }

  close() { closeOverlay(this.options.overlay); }

  // The cron expression the schedule fields stand for, or null.
  schedule() {
    if (this.kind === "custom") return this.cron.value().trim();
    if (this.kind === "hourly") {
      const minute = this.minute.value().trim();
      return /^[0-5]?\d$/.test(minute) ? `${Number(minute)} * * * *` : null;
    }
    const time = /^([01]?\d|2[0-3]):([0-5]\d)$/.exec(this.time.value().trim());
    if (!time) return null;
    const days = { daily: "*", weekdays: "1-5", weekly: String(this.day) }[this.kind];
    return `${Number(time[2])} ${Number(time[1])} * * ${days}`;
  }

  // Suggests the space's or bot's folder, but never replaces one the person typed.
  pickTarget(target) {
    const before = this.targets.find((x) => x.key === this.values.target);
    const typed = this.folder.value().trim();
    if (!typed || (before?.folder && typed === tilde(before.folder))) this.folder.set_value(tilde(target.folder));
    this.values.target = target.key;
  }

  save(cx) {
    if (this.saving) return;
    const schedule = this.schedule();
    if (schedule === null) { this.problem = t("error.bad_time"); return cx.notify(); }
    const data = {
      ...this.values,
      name: this.name.value().trim(),
      prompt: this.prompt.value(),
      args: this.args.value().trim(),
      folder: this.folder.value().trim(),
      schedule,
      allow: tools(this.allow.value()),
      precheck: this.precheck.value().trim(),
      timeout_minutes: Number.parseInt(this.timeout.value(), 10) || 0,
    };
    this.saving = true;
    this.problem = null;
    cx.notify();
    cx.spawn(async (cx) => {
      const result = await change("save", JSON.stringify(data), ...(this.options.id ? ["--id", this.options.id] : []));
      this.saving = false;
      if (!result.error) return this.close();
      const label = { name: "name", prompt: "prompt", folder: "folder", target: "target", timeout_minutes: "timeout", allow: "allow", args: "args" }[result.detail];
      this.problem = errorText(label ? { ...result, detail: t(`edit.${label}`) } : result);
      cx.notify();
    });
  }

  scheduleFields(c) {
    const extra = { hourly: ["edit.minute", this.minute], custom: ["edit.cron", this.cron] }[this.kind] ?? ["edit.time", this.time];
    return v_flex().flex_none().gap(12)
      .child(field(c, t("edit.schedule"), segments("kind", c, KINDS.map((k) => [k, t(`schedule.${k}`)]), this.kind, (k) => {
        // Going to cron keeps the time chosen so far.
        if (k === "custom") this.cron.set_value(this.schedule() ?? this.cron.value());
        this.kind = k;
      })))
      .when(this.kind === "weekly", (el) => el.child(segments("day", c, [1, 2, 3, 4, 5, 6, 0].map((d) => [d, t(`day.short.${d}`)]), this.day, (d) => { this.day = d; })))
      .child(field(c, t(extra[0]), input(c, extra[1])));
  }

  side(c) {
    const v = this.values;
    const full = v.permission === "full";
    const target = (x) => h_flex().id(`target-${x.key}`).h(30).px(9).gap(8).flex_none().items_center().rounded(6).text_size(12.5).cursor_pointer()
      .when(v.target === x.key, (el) => el.bg(c.selected).font_medium()).hover((s) => s.bg(c.hover))
      .on_click((_e, cx) => { this.pickTarget(x); cx.notify(); })
      .when(Boolean(x.bot), (el) => el.child(icon("bot", 13).text_color(c.muted)))
      .child(div().flex_none().child(x.name)).child(div().flex_1().min_w(0).truncate().text_size(11.3).text_color(c.dim).child(x.note || tilde(x.folder)));
    const chosen = this.targets.find((x) => x.key === v.target);
    const group = (title, rows) => rows.length ? [div().px(9).pt(6).pb(2).text_size(11.3).text_color(c.dim).child(title), ...rows.map(target)] : [];
    const listed = [...group(t("edit.spaces"), this.targets.filter((x) => !x.bot)), ...group(t("bots.title"), this.targets.filter((x) => x.bot))];
    const agent = (a) => h_flex().gap(7).items_center().child(agentIcon(a, c, 14)).child(agentName(a));
    return v_flex().id("edit-side").w(360).h_full().flex_none().min_h(0).overflow_y_scrollbar().p(18).gap(18).border_l_1().border_color(c.border)
      .child(field(c, t("edit.agent"), segments("agent", c, ["claude", "codex"].map((a) => [a, agent(a)]), v.agent, (a) => { v.agent = a; })))
      .child(field(c, t("edit.permission"), segments("permission", c, ["full", "ask"].map((p) => [p, t(`edit.permission.${p}`)]), v.permission, (p) => { v.permission = p; }),
        t(`edit.permission.${v.permission}_hint`), full ? c.ansi3 : null))
      .child(field(c, t("edit.target"), v_flex().p(3).gap(1).rounded(9).border_1().border_color(c.input).bg(c.background)
        .children(listed.length ? listed : [div().p(8).text_size(12).text_color(c.dim).child(t("edit.no_spaces"))])))
      .child(field(c, t("edit.folder"), h_flex().gap(8).child(input(c, this.folder)).child(button("folder-choose", c, { label: t("edit.folder_choose") }, (_e, cx) =>
        cx.spawn(async (cx) => {
          if (await pickInto(this, this.folder)) cx.notify();
        }))), t("edit.folder_hint")))
      .when(Boolean(chosen?.bot && chosen.folder) && this.folder.value().trim() !== tilde(chosen?.folder ?? ""), (el) => el.child(h_flex().flex_none()
        .child(button("folder-bot", c, { label: t("edit.folder_bot") }, (_e, cx) => { this.folder.set_value(tilde(chosen.folder)); cx.notify(); }))))
      .child(this.scheduleFields(c))
      .child(field(c, t("edit.session"), segments("session", c, ["new", "reuse"].map((s) => [s, t(`edit.session.${s}`)]), v.session, (s) => { v.session = s; })))
      .child(h_flex().id("advanced").flex_none().gap(6).items_center().text_size(12.3).text_color(c.muted).cursor_pointer()
        .on_click((_e, cx) => { this.advanced = !this.advanced; cx.notify(); }).child(this.advanced ? "▾" : "▸").child(t("edit.advanced")))
      .when(this.advanced, (el) => el
        .child(field(c, t("edit.args"), input(c, this.args)))
        .when(v.agent === "claude" && !full, (x) => x.child(field(c, t("edit.allow"), input(c, this.allow))))
        .child(field(c, t("edit.precheck"), input(c, this.precheck), t("edit.precheck_hint")))
        .child(field(c, t("edit.timeout"), input(c, this.timeout)))
        .when(v.session === "new", (x) => x.child(h_flex().flex_none().items_center().text_size(12.5).child(div().flex_1().child(t("edit.close")))
          .child(toggle("close-when-done", c, v.close_when_done, "", (_e, cx) => { v.close_when_done = !v.close_when_done; cx.notify(); })))));
  }

  render(c) {
    const head = h_flex().h(48).px(18).flex_none().items_center().border_b_1().border_color(c.border)
      .child(div().flex_1().text_size(14).font_semibold().child(t(this.options.id ? "edit.title" : "edit.title_new")))
      .child(iconButton("edit-close", c, "x", "", () => this.close()));
    const root = v_flex().id("routine-edit").size_full().min_h(0).bg(c.popover).text_color(c.foreground).child(head);
    if (!this.ready) return root.child(message(c, this.problem ?? ""));
    return root
      .child(h_flex().flex_1().min_h(0).items_start()
        .child(v_flex().flex_1().h_full().min_w(0).min_h(0).p(18).gap(16)
          .child(field(c, t("edit.name"), input(c, this.name)))
          .child(div().flex_none().text_size(12).font_medium().text_color(c.muted).child(t("edit.prompt")))
          .child(div().flex_1().min_h(0).p(10).rounded(10).border_1().border_color(c.input).bg(c.background)
            .child(Textarea.new(this.prompt).size_full().text_size(13).text_color(c.foreground))))
        .child(this.side(c)))
      .child(h_flex().h(58).px(18).gap(8).flex_none().items_center().border_t_1().border_color(c.border)
        .child(icon("clock", 13).text_color(this.problem ? c.ansi1 : c.dim))
        .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(this.problem ? c.ansi1 : c.dim).child(this.problem ?? t("edit.footer")))
        .child(button("edit-cancel", c, { label: t("edit.cancel") }, () => this.close()))
        .child(button("edit-save", c, { label: t("edit.save"), primary: true, disabled: Boolean(this.saving) }, (_e, cx) => this.save(cx))));
  }
}
