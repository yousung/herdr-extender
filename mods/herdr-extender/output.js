// The way to a run's window, and the dialog with what a run left or waits for.
import { div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { closeOverlay, hc, openOverlay, run } from "herdr";
import { MOD, call, change } from "./api.js";
import { find, paneAt } from "./herdr-app.js";
import { since, t } from "./i18n.js";
import { LIVE, button, failText, iconButton, isJob, isNews, jobName, message, reread, runDetail, runMark, runState, runTime, stateColor, stateText, tilde } from "./ui.js";
import { openWorkFolder } from "./work-folder.js";

export const SENT = "_sent";
const FOLDER_REASONS = ["folder_unset", "folder_missing", "folder_changed"];
const inSession = (r) => r.owned === false;

// The address of the run's window, or null.
export async function runWindow(r) {
  // A task belongs to the space it was sent to; a routine's window may be put anywhere.
  const { terminal, tab, space } = r, sent = r.kind === "send";
  const pane = terminal && paneAt(sent ? { terminal, tab, space } : { terminal });
  const labels = pane ? await runLabels(r) : null;
  if (!labels || (sent && (labels["herdr.tab"] !== pane.tab || (space && labels["herdr.space"] !== space)))) return null;
  // It may have been moved or closed while that was asked.
  return paneAt(sent ? { terminal, tab: pane.tab, space } : { terminal }) ? terminal : null;
}

// The labels of the run's terminal while it is live, or null. Addresses are used again after a core reset,
// so an address alone never says that a window is the run's.
async function runLabels(r) {
  if (!r.terminal) return null;
  let facts;
  try {
    facts = JSON.parse((await hc(["get", "--json", r.terminal])).stdout);
  } catch {
    return null;
  }
  if (facts.state !== "live") return null;
  const labels = facts.labels ?? {}, born = r.created_ms ?? null;
  const ours = inSession(r) ? born !== null // The person's own window has no label of ours.
    : Boolean(r.routine) && labels["herdr-extender.routine"] === r.routine && ((r.kind !== "send" && !isJob(r)) || labels["herdr-extender.run"] === r.id);
  return ours && (born === null || born === facts.created_ms) ? labels : null;
}

// Whether it went there. The dialog it was asked from closes only then.
export async function goTo(r, overlay) {
  const terminal = await runWindow(r);
  if (!terminal) return false;
  try {
    run("pane.focus", { terminal });
  } catch {
    return false;
  }
  if (overlay) closeOverlay(overlay);
  return true;
}

const placing = new Set(); // Jobs that are being given a pane, whichever screen asked.
const fresh = (kind) => kind + Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");

// The person has seen it.
async function seen(r) {
  if (r.bot && isNews(r)) await change("bot-seen", r.bot, r.id);
}

// Goes to where the person can answer. A bot's job runs without a pane, so it gets one in the bot's space.
export async function answer(r, overlay, cx) {
  if (!await goTo(r) && !await place(r, cx)) return false;
  await seen(r); // Before the dialog closes, which would end the command.
  if (overlay) closeOverlay(overlay);
  return true;
}

async function place(r, cx) {
  if (!isJob(r) || placing.has(r.id)) return false;
  placing.add(r.id);
  try {
    const { terminal } = r, data = await call("bots");
    const bot = data.core_error ? null : data.bots?.find((b) => b.id === r.bot && !b.error && !b.space_error);
    // Looked at last: the bots take a while, and by then the address may be another terminal's.
    if (!bot || !await runLabels(r)) return false;
    if (paneAt({ terminal })) { // Someone gave it a place meanwhile.
      run("pane.focus", { terminal });
      return true;
    }
    // The app shows a terminal where these labels say. For a space it doesn't know it makes one in the terminal's
    // folder, which is the bot's, so that one is the bot's from then on.
    const space = bot.space ?? fresh("sp"), tab = fresh("tb");
    const done = await hc(["label", terminal, `herdr.space=${space}`, `herdr.tab=${tab}`]);
    if (done.code || !await find(cx, () => paneAt({ terminal, tab, space }))) return false;
    if (!bot.space) run("space.rename", { id: space, name: bot.name });
    run("pane.focus", { terminal });
  } catch {
    return false;
  } finally {
    placing.delete(r.id);
  }
  return true;
}

// Opens the window when that is what the person needs, else the record.
export function openRun(r, overlay, cx) {
  const state = runState(r);
  const there = (r.kind !== "send" && !isJob(r)) || state === "waiting" || state === "running" || (inSession(r) && state === "done");
  cx.spawn(async () => {
    if (there && await goTo(r, overlay)) return;
    openOverlay({ mod: MOD, kind: "dialog", width: 860, height: 0.8, props: { role: "output", run: r } });
  });
}

export class Output {
  constructor(options, cx) {
    this.options = options;
    this.run = options.run;
    this.read(cx);
  }

  read(cx) {
    this.problem = null;
    reread(this, cx, async () => {
      if (this.run.kind === "send" || isJob(this.run)) {
        // It may have gone on since the row was drawn.
        const { runs = [] } = await call("runs", "--id", this.run.routine, "--limit", "1000");
        this.run = runs.find((r) => r.id === this.run.id) ?? this.run;
      }
      // A job has a window only once the person wants to see it.
      this.hidden = false;
      this.window = await runWindow(this.run);
      if (!this.window && isJob(this.run) && ["waiting", "running", "failed"].includes(this.run.state)) this.window = this.hidden = Boolean(await runLabels(this.run));
      if (!LIVE.includes(this.run.state)) {
        const result = await call("output", this.run.routine, this.run.id);
        if (result.error) this.problem = failText(result);
        else this.text = result.output ?? "";
      }
      // A question stays unread while there is nowhere to answer it.
      if (!this.problem && (this.window || this.run.state !== "waiting")) await seen(this.run);
    });
  }

  cancel(cx) {
    if (this.busy) return;
    this.busy = true;
    cx.spawn(async (cx) => {
      const result = await change("cancel", this.run.id);
      this.busy = false;
      this.read(cx);
      this.refused = result.error ? failText(result) : null;
      cx.notify();
    });
  }

  body(c) {
    const r = this.run;
    if (this.problem) {
      return v_flex().flex_1().gap(12).items_center().justify_center().child(div().text_size(13).text_color(c.ansi1).child(t("output.failed", { reason: this.problem })))
        .child(button("output-again", c, { label: t("bots.retry") }, (_e, cx) => { this.read(cx); cx.notify(); }));
    }
    if (LIVE.includes(r.state)) return message(c, r.state === "running" && !this.window && !this.reading ? t("output.finding") : "");
    if (this.text === undefined) return message(c, t("output.loading"));
    if (!this.text) return message(c, inSession(r) ? t("output.session") : t("output.none"));
    return v_flex().id("output-text").flex_1().min_h(0).overflow_y_scrollbar().p(18).font_family("monospace").text_size(12)
      .children(this.text.split("\n").map((line) => div().flex_none().min_h(16).child(line)));
  }

  render(c) {
    const r = this.run, { overlay } = this.options, state = runState(r), sent = r.kind === "send";
    const where = isJob(r) ? [r.bot_name ?? r.bot] : sent ? [r.bot ? r.bot_name ?? r.bot : t("bots.by_hand"), r.space_name, r.folder && tilde(r.folder)] : [];
    const source = { result: t("output.from_result"), screen: t("output.from_screen"), session: t("output.from_session") }[r.output_source];
    const facts = [...where, r.state === "done" && source, r.closing && t("output.closing")].filter(Boolean).join(" · ");
    // A finding's report is the text below.
    const detail = this.refused ?? ((r.outcome !== "finding" && runDetail(r)) || (r.state === "waiting" ? t("bots.no_question") : ""));
    const go = r.state === "waiting" ? t("bots.answer") : this.hidden ? t("output.open_window") : inSession(r) ? t("output.see_session") : t("output.window");
    const buttons = [
      this.window && button("output-window", c, { label: go, primary: true }, (_e, cx) => cx.spawn(async (cx) => {
        if (await answer(r, overlay, cx)) return;
        this.window = null;
        if (isJob(r)) this.refused = t("bot.jobs.no_window");
        cx.notify();
      })),
      sent && r.state === "queued" && button("output-cancel", c, { label: t("bots.cancel_task"), disabled: Boolean(this.busy) }, (_e, cx) => this.cancel(cx)),
      sent && FOLDER_REASONS.includes(r.reason) && button("output-folder", c, { label: t("bots.set_folder") }, () => openWorkFolder(r.space)),
    ].filter(Boolean);
    return v_flex().id("run-output").size_full().min_h(0).bg(c.popover).text_color(c.foreground)
      .child(h_flex().h(48).px(18).gap(9).flex_none().items_center().border_b_1().border_color(c.border)
        .child(runMark(c, r)).child(div().min_w(0).text_size(14).font_semibold().truncate().child(isJob(r) ? jobName(r.job) : r.name))
        .child(div().flex_1().text_size(12).text_color(stateColor(c, state)).child(`${stateText(r)} · ${since(runTime(r))}`))
        .child(iconButton("output-refresh", c, "refresh", t("routines.refresh"), (_e, cx) => this.read(cx)))
        .child(iconButton("output-close", c, "x", "", () => closeOverlay(overlay))))
      .when(Boolean(facts), (el) => el.child(div().px(18).pt(12).flex_none().text_size(12).text_color(c.dim).child(facts)))
      .when(Boolean(detail), (el) => el.child(div().px(18).pt(12).flex_none().text_size(12.5).text_color(c.muted).child(detail)))
      .when(Boolean(r.before) && !LIVE.includes(r.state), (el) => el.child(div().px(18).pt(12).flex_none().text_size(12).text_color(c.dim).child(t("bot.jobs.before", { path: tilde(r.before) }))))
      .when(buttons.length > 0, (el) => el.child(h_flex().px(18).pt(12).gap(8).flex_none().flex_wrap().children(buttons)))
      .child(this.body(c));
  }
}