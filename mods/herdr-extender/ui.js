// Small parts the screens share.
import { div, image, svg } from "gpui-kit";
import { Input, h_flex, v_flex } from "gpui-base";
import { home } from "herdr";
import { MOD, errorText } from "./api.js";
import { t as say } from "./i18n.js";

export const icon = (name, size = 14) => svg(`mods/${MOD}/icons/${name}.svg`).size(size).flex_none();
export const stop = (_e, cx) => cx.stop_propagation();

const AGENTS = { claude: ["Claude", "#d97757"], codex: ["Codex", null] };
export const agentName = (agent) => AGENTS[agent]?.[0] ?? agent;
// Claude's icon is a one-color glyph; the others are pictures.
export const agentIcon = (agent, _c, size = 16) => {
  const tint = AGENTS[agent]?.[1];
  return tint ? svg(`icons/${agent}.svg`).size(size).flex_none().text_color(tint) : image(`icons/${agent}.svg`).size(size).flex_none();
};

export const button = (id, c, { label, name, primary = false, disabled = false }, action) =>
  h_flex().id(id).h(30).px(12).gap(6).flex_none().items_center().rounded(8).border_1()
    .border_color(primary ? c.solid : c.input).bg(primary ? c.solid : c.raised).text_color(primary ? c.solid_foreground : c.foreground)
    .text_size(12.5).font_medium().opacity(disabled ? 0.5 : 1)
    .when(!disabled, (el) => el.cursor_pointer().hover((s) => s.opacity(0.88)).on_click(action))
    .when(Boolean(name), (el) => el.child(icon(name, 13)))
    .when(Boolean(label), (el) => el.child(label));

export const iconButton = (id, c, name, tip, action) =>
  h_flex().id(id).size(28).flex_none().items_center().justify_center().rounded(7).text_color(c.muted).cursor_pointer()
    .hover((s) => s.bg(c.hover)).tooltip(tip).on_mouse_down("left", stop)
    .on_click((e, cx) => { cx.stop_propagation(); action(e, cx); }).child(icon(name, 15));

export const toggle = (id, c, on, tip, action) =>
  h_flex().id(id).w(30).h(18).p(2).flex_none().items_center().rounded(9).bg(on ? c.accent : c.input).cursor_pointer().tooltip(tip)
    .when(on, (el) => el.justify_end())
    .on_mouse_down("left", stop).on_click((e, cx) => { cx.stop_propagation(); action(e, cx); })
    .child(div().size(14).rounded(7).bg(on ? c.accent_foreground : c.muted));

// One of a few choices: [[value, label], …].
export const segments = (id, c, choices, value, pick) =>
  h_flex().flex_wrap().gap(2).p(3).rounded(9).border_1().border_color(c.input).bg(c.background)
    .children(choices.map(([key, label]) =>
      h_flex().id(`${id}-${key}`).h(26).px(10).flex_grow_1().justify_center().items_center().rounded(6).text_size(12.3).cursor_pointer()
        .text_color(key === value ? c.foreground : c.muted)
        .when(key === value, (el) => el.bg(c.selected).font_medium())
        .when(key !== value, (el) => el.hover((s) => s.bg(c.hover)))
        .on_click((_e, cx) => { pick(key, cx); cx.notify(); }).child(label)));

export const input = (c, state) =>
  div().flex_1().min_w(0).h(34).px(10).flex().items_center().rounded(8).border_1().border_color(c.input).bg(c.background)
    .child(Input.new(state).w_full().text_size(12.8).text_color(c.foreground));

export const field = (c, label, control, hint = null, hintColor = null) =>
  v_flex().flex_none().gap(6)
    .child(div().text_size(12).font_medium().text_color(c.muted).child(label))
    .child(control)
    .when(Boolean(hint), (el) => el.child(div().text_size(11.5).text_color(hintColor ?? c.dim).child(hint)));

export const stateColor = (c, state) =>
  ({ queued: c.ansi4, starting: c.working, running: c.working, waiting: c.blocked, failed: c.ansi1, missed: c.ansi3, done: c.done })[state] ?? c.dim;

export const stateMark = (c, state) => state === "running"
  ? icon("ring", 11).text_color(stateColor(c, state)).spin(900)
  : div().size(7).flex_none().rounded(4).bg(stateColor(c, state));

// A sent task has finer steps than its state.
export const runState = (run) => run.reason === "cancelled" ? "cancelled"
  : run.state === "running" && run.phase === "starting" ? "starting" : run.state;

export function runMark(c, run) {
  const state = runState(run), name = { queued: "clock", waiting: "ask", done: "check", failed: "x", cancelled: "x" }[state];
  return name ? icon(name, 13).text_color(stateColor(c, state)) : stateMark(c, state === "starting" ? "running" : state);
}

// What a bot does by itself.
export const jobName = (job) => ({ look_around: say("bot.jobs.look_around"), memory: say("bot.jobs.memory") })[job] ?? job;
export const isJob = (run) => run.kind === "bot_job";

// The state in words. For a job "done" would say too little.
export function stateText(run) {
  const state = runState(run);
  if (isJob(run) && (state === "running" || state === "starting")) return say("bot.jobs.running");
  if (isJob(run) && state === "done" && run.outcome === "quiet") return say("bot.jobs.quiet");
  if (isJob(run) && state === "done" && run.outcome === "finding") return say("bot.jobs.finding");
  return say(`state.${state}`);
}

// A task that waits its turn hasn't started.
export const runTime = (run) => run.ended ?? run.started ?? run.queued_at;

// Reads for a view, and once more when that is asked for meanwhile. One at a time, so an older answer never comes last.
export function reread(view, cx, read) {
  view.again = true;
  if (view.reading) return;
  view.reading = true;
  cx.spawn(async (cx) => {
    while (view.again) {
      view.again = false;
      await read();
      view.reading = view.again;
      cx.notify();
    }
  });
}

const runKey = (run) => `${run.routine}/${run.id}`;

// The runs of a list, as they were said last in `told`.
export function newest(list, told) {
  const said = new Map(told.map((r) => [runKey(r), r]));
  return list.map((r) => said.get(runKey(r)) ?? r);
}

// A list of the newest runs, and after them those that aren't over and are too old for it. Each run once.
export const withOpen = (list, open) => [...new Map([...list, ...open].map((r) => [runKey(r), r])).values()];

// States that still change by themselves.
export const LIVE = ["queued", "running", "waiting"];

export const tilde = (path) => (path === home() || path.startsWith(`${home()}/`) ? `~${path.slice(home().length)}` : path);

// Whether the person has to do something.
export const needsPerson = (run) => run?.state === "waiting" || run?.reason === "window_busy";

// Whether there is news in it that nobody has opened.
export const isNews = (run) => Boolean(run.notice) && run.notice.read_at === null;

// Work of bots that waits for the person: sent tasks and what a bot does by itself, but no routines.
export const asks = (runs) => runs.filter((r) => (r.kind === "send" || isJob(r)) && needsPerson(r));

// Some details are codes, too.
const detailText = (detail) => ({
  output_unavailable: say("reason.output_unavailable"), still_working: say("reason.not_stopped"), unknown: say("reason.not_stopped"),
  window_kept: say("reason.window_kept"),
})[detail] ?? detail;

// What more there is to say about a run: why it failed, or what it waits for.
export function runDetail(run) {
  if ((run.state === "missed" && !isJob(run)) || run.reason === "cancelled") return "";
  const key = `reason.${run.reason}`, reason = run.reason ? say(key) : "";
  return [reason === key ? `${say("error.other")} (${run.reason})` : reason, detailText(run.detail)].filter(Boolean).join(" ");
}

// An error in words, with its code when there are none for it.
export function failText(result) {
  const text = errorText(result);
  return text === say("error.other") && result.error !== "other" ? `${text} (${result.error})` : text;
}

export const message = (c, text) =>
  h_flex().flex_1().min_h(120).items_center().justify_center().text_size(13).text_color(c.dim).child(text);
