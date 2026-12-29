// The Routines screen: the list with its switches, and the run history.
import { div } from "gpui-kit";
import { Input, InputState, h_flex, v_flex } from "gpui-base";
import { closeOverlay, openOverlay, spaces, window } from "herdr";
import { MOD, call, change, changedAt, errorText } from "./api.js";
import { Bots } from "./bots.js";
import { language, languages, scheduleText, setLanguage, since, t, took, until } from "./i18n.js";
import { openRun } from "./output.js";
import { LIVE, agentIcon, asks, button, icon, iconButton, isJob, jobName, message, needsPerson, newest, reread, runDetail, runMark, runState, runTime, stateColor, stateMark, stateText, stop, toggle, withOpen } from "./ui.js";

const FILTERS = ["all", "active", "paused", "attention"];
const PAST = 100; // How many runs that are over the history has.
const COLUMNS = { target: 150, next: 130, last: 230, tools: 74 };

export const openEditor = (routine) =>
  openOverlay({ mod: MOD, kind: "dialog", modal: true, width: 1000, height: 0.9, props: { role: "edit", id: routine ?? null } });

// The first line of the dialog, which routines and bots share.
export function topBar(c, here, { asks, swap, refresh, close, tool }) {
  const known = languages(), at = known.findIndex((l) => l.code === language());
  const side = (key, label, mark = false) => h_flex().id(`side-${key}`).h(30).px(12).gap(7).items_center().rounded(8).text_size(14).font_semibold().cursor_pointer()
    .text_color(key === here ? c.foreground : c.muted).when(key === here, (el) => el.bg(c.selected)).when(key !== here, (el) => el.hover((s) => s.bg(c.hover)).on_click((_e, cx) => swap(cx)))
    .child(label).when(mark, (el) => el.child(div().size(7).rounded(4).bg(c.blocked)));
  return h_flex().px(16).pt(14).pb(8).gap(8).flex_none().items_center()
    .child(side("routines", t("routines.title"))).child(side("bots", t("bots.title"), asks)).child(div().flex_1())
    .when(known.length > 1, (el) => el.child(h_flex().id("language").h(28).px(8).items_center().rounded(7).text_size(12).text_color(c.muted).cursor_pointer()
      .hover((s) => s.bg(c.hover)).tooltip(t("routines.language")).on_click((_e, cx) => { setLanguage(known[(at + 1) % known.length].code); cx.notify(); })
      .child(known[at]?.name ?? "")))
    .child(iconButton("refresh", c, "refresh", t("routines.refresh"), (_e, cx) => refresh(cx)))
    .when(Boolean(tool), (el) => el.child(tool))
    .child(iconButton("close", c, "x", "", close));
}

export class Screen {
  // options.target: only the routines for this one. options.back and options.shown: see swap().
  constructor(options, cx) {
    this.options = options;
    this.only = options.target ?? null;
    this.front = null; // The bots, while they are shown in this dialog.
    this.asks = false;
    this.tab = "list";
    this.filter = "all";
    this.data = null;
    this.runs = [];
    this.open = []; // Those that aren't over.
    this.bots = [];
    this.problem = null;
    this.readAt = 0;
    this.seen = changedAt();
    this.search = InputState.new({ placeholder: t("routines.search") });
    this.search.on("change", (_e, cx) => cx.notify());
    this.refresh(cx);
    cx.timer.every(1000, (cx) => {
      if (window()?.visible === false || this.reading || this.front || this.options.shown?.() === false) return;
      const live = this.data?.routines.some((r) => LIVE.includes(r.last_run?.state)) || this.runs.some((r) => LIVE.includes(r.state));
      if (this.seen === changedAt() && Date.now() - this.readAt < (live ? 4000 : 10000)) return;
      this.refresh(cx);
    });
  }

  // Bots and routines take each other's place and stay as they were, search and unsaved text included.
  swap(cx) {
    if (this.options.back) this.options.back();
    else {
      this.other ??= new Bots({
        overlay: this.options.overlay,
        back: (target = null) => { this.front = null; if (target) this.show(target); },
        shown: () => this.front !== null,
      }, cx);
      this.front = this.other;
    }
    cx.notify();
  }

  show(target) {
    this.only = target;
    this.tab = "list";
    this.filter = "all";
  }

  refresh(cx) {
    reread(this, cx, async () => {
      this.seen = changedAt();
      const data = await call("list"), open = await call("runs", "--open");
      this.open = open.runs ?? this.open;
      const history = await call("runs", "--limit", String(PAST + this.open.length));
      this.problem = data.error ? errorText(data) : null;
      if (!data.error) this.data = data;
      this.runs = newest(withOpen(history.runs ?? this.runs, this.open), [open, history].flatMap((x) => x.runs ?? []));
      if (open.runs) this.asks = asks(open.runs).length > 0;
      // Only for their names, so not asked for when nothing names one.
      if (this.only || this.data?.routines.some((r) => r.target?.startsWith("bot:"))) this.bots = (await call("bots")).bots ?? this.bots;
      this.readAt = Date.now();
    });
  }

  act(cx, ...args) {
    cx.spawn(async (cx) => {
      const result = await change(...args);
      this.problem = result.error ? errorText(result) : null;
      cx.notify();
    });
  }

  botName(id) { return this.bots.find((b) => b.id === id)?.name ?? id; }

  targetName(target) {
    const [kind, id] = [target.slice(0, target.indexOf(":")), target.slice(target.indexOf(":") + 1)];
    if (kind === "bot") return this.botName(id);
    return spaces().find((s) => s.id === id)?.name ?? this.data?.spaces.find((s) => s.id === id)?.name ?? "—";
  }

  shown() {
    const words = this.search.value().trim().toLowerCase();
    return this.data.routines.filter((r) => {
      if (this.only && r.target !== this.only) return false;
      if (r.error) return this.filter !== "paused" && this.filter !== "active" && (!words || r.id.includes(words));
      if (this.filter === "active" && !r.enabled) return false;
      if (this.filter === "paused" && r.enabled) return false;
      if (this.filter === "attention" && !needsPerson(r.last_run) && !["failed", "missed"].includes(r.last_run?.state)) return false;
      return !words || [r.name, r.prompt, this.targetName(r.target)].some((x) => x.toLowerCase().includes(words));
    });
  }

  lastRun(c, r) {
    const last = r.last_run;
    if (!last) return div().text_color(c.dim).child(t("state.never"));
    const detail = runDetail(last);
    return h_flex().id(`last-${r.id}`).max_w_full().gap(7).items_center().rounded(6).px(6).py(3).cursor_pointer().hover((s) => s.bg(c.hover))
      .when(Boolean(detail), (el) => el.tooltip(detail))
      .on_mouse_down("left", stop).on_click((_e, cx) => { cx.stop_propagation(); openRun(last, this.options.overlay, cx); })
      .child(stateMark(c, last.state))
      .child(div().truncate().text_color(LIVE.includes(last.state) || last.state === "failed" ? stateColor(c, last.state) : c.muted)
        .child(`${t(`state.${last.state}`)} · ${since(runTime(last))}`));
  }

  row(c, r) {
    const cell = (width, child) => h_flex().w(width).flex_none().items_center().text_size(12.5).text_color(c.muted).child(child);
    const base = h_flex().id(`row-${r.id}`).px(16).py(10).gap(12).flex_none().items_center().border_b_1().border_color(c.border);
    if (r.error) {
      return base.child(icon("shield", 16).text_color(c.ansi1))
        .child(v_flex().flex_1().min_w(0).gap(2).child(div().text_size(13.5).truncate().child(`${r.id}.md`))
          .child(div().text_size(11.8).text_color(c.ansi1).truncate().child([errorText(r), r.detail].filter(Boolean).join(" "))));
    }
    return base.cursor_pointer().hover((s) => s.bg(c.hover)).on_click(() => openEditor(r.id))
      .child(agentIcon(r.agent, c))
      .child(v_flex().flex_1().min_w(0).gap(2)
        .child(div().text_size(13.5).truncate().text_color(r.enabled ? c.foreground : c.muted).child(r.name))
        .child(div().text_size(11.8).text_color(c.dim).child(scheduleText(r.schedule_view))))
      .child(cell(COLUMNS.target, div().truncate().child(this.targetName(r.target))))
      .child(cell(COLUMNS.next, r.enabled ? (r.next_run ? until(r.next_run) : "—") : t("state.paused")))
      .child(cell(COLUMNS.last, this.lastRun(c, r)))
      .child(h_flex().w(COLUMNS.tools).flex_none().gap(8).items_center().justify_end()
        .child(toggle(`on-${r.id}`, c, r.enabled, t(r.enabled ? "menu.pause" : "menu.resume"), (_e, cx) => {
          r.enabled = !r.enabled;
          this.act(cx, r.enabled ? "enable" : "disable", r.id);
          cx.notify();
        }))
        .child(iconButton(`menu-${r.id}`, c, "dots", "", () =>
          openOverlay({ mod: MOD, kind: "popup", width: 210, props: { role: "menu", id: r.id, enabled: r.enabled } }))));
  }

  list(c) {
    if (!this.data.routines.length) return message(c, t("routines.empty"));
    const shown = this.shown();
    if (!shown.length) return message(c, t("routines.no_match"));
    const groups = [
      ["broken", shown.filter((r) => r.error)],
      ["active", shown.filter((r) => !r.error && r.enabled)],
      ["paused", shown.filter((r) => !r.error && !r.enabled)],
    ].filter(([, rows]) => rows.length);
    const head = (width, key) => div().w(width).flex_none().child(t(`routines.column.${key}`));
    return v_flex().flex_1().min_h(0)
      .child(h_flex().px(16).py(8).gap(12).flex_none().text_size(11.5).text_color(c.dim)
        .child(div().flex_1().child(t("routines.column.name")))
        .child(head(COLUMNS.target, "target")).child(head(COLUMNS.next, "next")).child(head(COLUMNS.last, "last")).child(div().w(COLUMNS.tools).flex_none()))
      .child(v_flex().id("routine-rows").flex_1().min_h(0).overflow_y_scrollbar()
        .children(groups.flatMap(([key, rows]) => [
          h_flex().px(16).pt(12).pb(6).flex_none().text_size(12).text_color(c.muted).child(`${t(`routines.${key}`)} · ${rows.length}`),
          ...rows.map((r) => this.row(c, r)),
        ])));
  }

  history(c) {
    if (!this.runs.length) return message(c, t("routines.no_runs"));
    const waits = (r) => r.state === "waiting", rows = [...this.runs.filter(waits), ...this.runs.filter((r) => !waits(r))];
    return v_flex().id("run-rows").flex_1().min_h(0).overflow_y_scrollbar().children(rows.map((r) => {
      const sent = r.kind === "send", job = isJob(r), state = runState(r);
      const where = job ? [r.bot_name ?? r.bot] : sent ? [spaces().find((s) => s.id === r.space)?.name ?? r.space_name, r.bot ? r.bot_name ?? r.bot : t("bots.by_hand")] : [];
      const lasted = sent ? r.worked : r.terminal && r.ended ? r.ended - r.started : 0;
      const detail = [...where, runDetail(r)].filter(Boolean).join(" · ");
      return h_flex().id(`run-${r.routine}-${r.id}`).px(16).py(9).gap(12).flex_none().items_center().border_b_1().border_color(c.border)
        .cursor_pointer().hover((s) => s.bg(c.hover)).on_click((_e, cx) => openRun(r, this.options.overlay, cx))
        .child(sent || job ? runMark(c, r) : stateMark(c, r.state))
        .child(v_flex().flex_1().min_w(0).gap(2).child(div().text_size(13).truncate().child(job ? jobName(r.job) : r.name))
          .when(Boolean(detail), (el) => el.child(div().text_size(11.8).truncate().text_color(c.dim).child(detail))))
        .child(div().w(160).flex_none().text_size(12.5).text_color(stateColor(c, state)).child(stateText(r)))
        .child(div().w(90).flex_none().text_size(12).text_color(c.dim).child(sent ? t("trigger.send") : t(`trigger.${r.trigger}`)))
        .child(div().w(70).flex_none().text_size(12).text_color(c.dim).child(lasted ? took(lasted) : ""))
        .child(div().w(90).flex_none().text_size(12).text_color(c.dim).child(since(r.started ?? r.queued_at)));
    }));
  }

  render(c) {
    if (this.front) return this.front.render(c);
    const tab = (key) => h_flex().id(`tab-${key}`).h(34).items_center().border_b_2().border_color(this.tab === key ? c.foreground : "#00000000")
      .text_size(13).text_color(this.tab === key ? c.foreground : c.muted).cursor_pointer()
      .on_click((_e, cx) => { this.tab = key; cx.notify(); }).child(t(`routines.tab.${key}`));
    const chip = (key) => h_flex().id(`filter-${key}`).h(26).px(9).items_center().rounded(7).text_size(12).cursor_pointer()
      .text_color(this.filter === key ? c.foreground : c.muted).when(this.filter === key, (el) => el.bg(c.selected))
      .hover((s) => s.bg(c.hover)).on_click((_e, cx) => { this.filter = key; cx.notify(); }).child(t(`filter.${key}`));
    const banner = (text, action = null) => h_flex().mx(16).mt(8).px(12).py(8).gap(10).flex_none().items_center().rounded(8).bg(c.raised)
      .text_size(12.3).text_color(c.ansi3).child(div().flex_1().child(text)).when(Boolean(action), (el) => el.child(action));
    return v_flex().id("routines").size_full().min_h(0).bg(c.popover).text_color(c.foreground)
      .child(topBar(c, "routines", {
        asks: this.asks, swap: (cx) => this.swap(cx), refresh: (cx) => this.refresh(cx), close: () => closeOverlay(this.options.overlay),
        tool: button("new", c, { label: t("routines.new"), name: "plus", primary: true }, () => openEditor()),
      }))
      .child(h_flex().px(16).gap(18).flex_none().items_center().border_b_1().border_color(c.border)
        .child(tab("list")).child(tab("runs"))
        .when(this.tab === "list" && Boolean(this.only), (el) => el.child(h_flex().id("only").h(26).px(9).gap(6).items_center().rounded(7).bg(c.selected).text_size(12).cursor_pointer()
          .on_click((_e, cx) => { this.only = null; cx.notify(); }).child(icon("bot", 13)).child(this.data ? this.targetName(this.only) : "").child(icon("x", 11))))
        .child(div().flex_1())
        .when(this.tab === "list", (el) => el.child(h_flex().gap(2).children(FILTERS.map(chip)))
          .child(h_flex().w(200).h(28).px(9).gap(7).items_center().rounded(8).border_1().border_color(c.input).bg(c.background)
            .child(icon("search", 13).text_color(c.dim)).child(Input.new(this.search).w_full().text_size(12.3).text_color(c.foreground)))))
      .when(Boolean(this.problem), (el) => el.child(banner(this.problem)))
      .when(Boolean(this.data?.core_error), (el) => el.child(banner(t("routines.core_down"))))
      .when(this.data?.cron === false, (el) => el.child(banner(t("routines.cron_off"),
        button("cron-on", c, { label: t("routines.cron_on") }, (_e, cx) => this.act(cx, "cron", "install")))))
      .child(!this.data ? message(c, "") : this.tab === "list" ? this.list(c) : this.history(c));
  }
}