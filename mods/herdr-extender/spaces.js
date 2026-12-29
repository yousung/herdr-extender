// The spaces of the sidebar, in folders, with each space's agents. Adapted from Herdr's own
// `spaces` mod (Apache-2.0), with the folders of jankeesvw/herdr-space-folders (MIT); see NOTICE.
// Stable colored avatars, worktrees under their checkout, grouped by machine when more than one is
// known. After a space's name, the repo its first terminal is in now, only where unusual: branch,
// ahead/behind. Click to switch, right-click for its menu, drag to reorder or to file it.

import { div, svg } from "gpui-kit";
import { v_flex, h_flex, ScrollHandle } from "gpui-base";
import { spaces, machines, panes, agents, notify, run, openOverlay, exec, hc, shared, setShared, watchFolder, window, layout } from "herdr";
import { MOD, errorText } from "./api.js";
import { openFolderEditor } from "./folder-edit.js";
import { COLORS, arrange, botSpaces, botsRoot, changeFolders, filing, folderOf, folders, foldersBroken, landing, members, mostUrgent, moveFolder, paint, readFolders, saveFolders, setFolder } from "./folders.js";
import { makeSpace } from "./herdr-app.js";
import { t } from "./i18n.js";
import { button, icon, iconButton } from "./ui.js";

function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

// The sidebar's rail goes by its width, not a flag: dragging its edge narrows it too.
const sidebarWidth = () => find(layout(), "sidebar")?.size?.px ?? Infinity;
// Narrower than this it's a rail.
const RAIL = 160;
// Narrower than this a row has room for a state's mark and number, not for its words.
const ROOMY = 260;

// Where a space is now: its first terminal's live folder, else where it was made.
// `ps`: panes(), read once by the caller (each read copies every pane).
export function place(s, ps) {
  const tabs = new Set((s.tabs ?? []).map((c) => c.id));
  return ps.find((p) => tabs.has(p.tab) && p.cwd)?.cwd || s.folder;
}
const RAIL_CELL = 32;
// How far a pressed row moves before it counts as dragged.
const DRAG_FROM = 6;
// A space's name and its git tail never shrink below this, so a short one ("api")
// stays readable instead of turning into an ellipsis next to a long branch.
const SIDE_MIN = 48;
const railCell = (el) => h_flex().flex_none().justify_center().child(el);
const where = (s, ps) => JSON.stringify([s.machine ?? null, place(s, ps)]);
const base = (path) => path.replace(/\/+$/, "").split("/").pop();
// A repo's name from its git folder: the folder holding .git, a bare repo's own
// name, or the folder holding a hidden bare repo (<project>/.bare).
const repoName = (common) => {
  if (common.endsWith("/.git")) return base(common.slice(0, -5));
  const own = base(common);
  return own === ".bare" ? base(common.slice(0, -own.length - 1)) : own.replace(/\.git$/, "");
};
// Changes made outside Herdr (an editor's save, a commit in another app): looked
// for this often, in repos the list shows, while the window is in front.
const FALLBACK = 60000;
// Places looked at together (two git runs each). All at once, a few hundred spaces
// run out of the app's open files (256 when started from the Dock on macOS) or
// past a machine core's 16 running execs, and those spaces wait for FALLBACK.
const AT_ONCE = 6;

// Both runs, finished: a place isn't done while one of its runs still holds a slot.
async function both(a, b) {
  const done = await Promise.allSettled([a, b]);
  const failed = done.find((d) => d.status === "rejected");
  if (failed) throw failed.reason;
  return done.map((d) => d.value);
}

// Keep the whole leading emoji in the avatar (same rule in spaces and picker).
// Newer pictographs such as 🖥 may be drawn as emoji without VS16. A trailing
// selector, modifier or joiner can signal that we matched only part of a glyph.
const EMOJI = /^(?:[#*0-9]\uFE0F?\u20E3|\p{Regional_Indicator}{2}|(?:\p{Emoji_Presentation}|(?=[\u{1F000}-\u{1FFFF}])\p{Extended_Pictographic}|\p{Extended_Pictographic}(?=\uFE0F)|\p{Emoji_Modifier_Base}(?=\p{Emoji_Modifier}))\uFE0F?[\p{Emoji_Modifier}\u{E0020}-\u{E007F}]*(?:\u200D\p{Extended_Pictographic}\uFE0F?\p{Emoji_Modifier}?)*)(?![\p{Grapheme_Extend}\p{Emoji_Modifier}\u200D])/u;
function spaceAvatar(name) {
  return EMOJI.exec(name)?.[0] ?? ([...name][0]?.toUpperCase() ?? "?");
}

const shipped = (name, size) => svg(`mods/workspace-chrome/${name}.svg`).size(size).flex_none();

// An agent state, small: a ring that turns while it works, a mark when it needs the person, else a dot.
const stateMark = (c, state) => (state === "working" ? icon("ring", 10).text_color(c.working).spin(900)
  : state === "blocked" ? div().flex_none().font_bold().text_color(c.blocked).child("!") : div().size(6).flex_none().rounded(3).bg(c[state] ?? c.unknown));
// The same in words, with how many have it; idle ones are only counted.
function stateText(state, count) {
  const word = { blocked: t("state.waiting"), done: t("state.done"), working: t("spaces.working") }[state];
  return word ? `${word} ${count}` : String(count);
}

// A folder's menu asks the list for a new space: the menu is gone before the space is there.
const NEW_SPACE = "herdr-extender.new-space";
export const newSpaceIn = (folder) => setShared(NEW_SPACE, { folder, at: Date.now() });

// How a machine's state reads; one this doesn't know is shown as herdr-core says it.
function machineState(state = "asleep") {
  const words = { connected: t("spaces.connected"), asleep: t("spaces.asleep"), unreachable: t("spaces.unreachable"), needs_login: t("spaces.needs_login") };
  return words[state] ?? state.replace(/_/g, " ");
}

export class SpaceList {
  constructor(_options, cx) {
    this.git = {}; // where() -> { name, branch, ahead, behind, repo, linked }, null: not a repo
    this.checked = {}; // where() -> when it was last looked at
    this.unsure = new Set(); // where()s git couldn't answer for (a machine away)
    this.pending = new Set(); // where()s to look at next
    this.busy = {}; // pane -> an agent working or a program in front of its shell
    this.ready = {}; // machine -> its layout was readable at the last look
    this.at = {}; // space -> its where() at the last look
    this.watching = new Map(); // local repos' pending folder watches
    // Spaces made while this runs wait (at most a moment) for their git, so a
    // worktree appears under its repo instead of jumping there.
    this.shown = new Set(spaces().map((s) => s.id));
    this.born = {};
    this.drag = null; // what is held: { kind: "space" | "folder", id, at, moved }
    this.over = null; // the row it's over, when it can go there: { kind, id, after }
    this.bots = new Set(); // the spaces made in a bot's folder
    this.notice = null; // what went half right, and how to do the rest: { text, retry }
    this.scroll = ScrollHandle.new(); // the list's position: the active space is brought into view through it
    this.activeAt = -1; // the active space's place among the list's children (headers and rows), -1 when not drawn
    this.machines = [];
    try {
      this.reconnecting = JSON.parse(localStorage.getItem("machines.reconnecting") ?? "{}");
      if (!this.reconnecting || typeof this.reconnecting !== "object" || Array.isArray(this.reconnecting)) this.reconnecting = {};
      for (const state of Object.values(this.reconnecting)) state.busy = false;
    } catch { this.reconnecting = {}; }
    try { this.folded = new Set(JSON.parse(localStorage.getItem("machines.folded") ?? "[]")); } catch { this.folded = new Set(); }
    this.refreshMachines(cx);
    cx.timer.every(15000, (cx) => this.refreshMachines(cx));
    readFolders();
    // Another mod or a bot may change the file.
    cx.timer.every(5000, () => { if (window()?.visible !== false) readFolders(); });
    // Refresh only when the refs could have changed (see `due`).
    cx.timer.every(250, (cx) => { this.takeNewSpace(cx); this.checkNew(cx); });
  }

  takeNewSpace(cx) {
    const wanted = shared(NEW_SPACE);
    if (!wanted) return;
    setShared(NEW_SPACE, null);
    if (Date.now() - wanted.at < 10000) cx.spawn((cx) => this.newSpace(wanted.folder, cx));
  }

  // Only the space Herdr says it made goes in the folder, never one that happened to appear.
  async newSpace(folder, cx) {
    const made = await makeSpace({});
    if (made.error) { notify({ title: errorText(made), level: "error" }); return; }
    for (let i = 0; i < 30 && !spaces().some((s) => s.id === made.space); i++) await cx.sleep(100);
    await this.fileNew(made.space, folder, cx);
  }

  async fileNew(id, folder, cx) {
    const problem = await changeFolders((data) => setFolder(filing(id, folder)(data), folder, { folded: false }));
    this.notice = problem || folderOf(folders(), id) !== folder ? { text: t("spaces.unfiled"), retry: (cx) => this.fileNew(id, folder, cx) } : null;
    cx.notify();
  }

  checkNew(cx) {
    const now = Date.now();
    const sp = spaces();
    for (const s of sp) if (!this.shown.has(s.id)) this.born[s.id] ??= now;
    const due = this.due(now, sp, panes());
    if (due.size) this.refreshGit(due, cx);
    if (sp.some((s) => !this.shown.has(s.id)) || this.orderingDue(now)) cx.notify();
  }

  // Places whose git could have changed: new ones (a new space, a cd), where a
  // command or an agent's turn just ended (a checkout, a commit, edits), those on
  // a machine that is back, and repos in view whose fallback is due.
  due(now, sp, ps) {
    // Moved there: what it knew of that place may be old.
    const at = {};
    for (const s of sp) at[s.id] = where(s, ps);
    const keys = new Set(Object.values(at).filter((k) => JSON.parse(k)[1]));
    for (const k of Object.keys(this.git)) if (!keys.has(k)) {
      delete this.git[k];
      delete this.checked[k];
      this.unsure.delete(k);
    }
    const repos = new Set(Object.values(this.git).filter(Boolean).map((g) => g.repo));
    for (const [repo, pending] of this.watching) if (!repos.has(JSON.stringify([null, repo]))) {
      this.watching.delete(repo);
      pending.cancel();
    }
    const due = new Set([...keys].filter((k) => !(k in this.git)));
    for (const [id, k] of Object.entries(at)) if (this.at[id] && this.at[id] !== k && keys.has(k)) due.add(k);
    this.at = at;
    const spaceOf = {};
    for (const s of sp) for (const t of s.tabs ?? []) spaceOf[t.id] = s;
    const busy = {};
    for (const p of ps) {
      if (!p.terminal || !spaceOf[p.tab]) continue;
      busy[p.pane] = p.status === "working" || !(p.program?.shell || p.program?.agent);
      if (this.busy[p.pane] && !busy[p.pane]) this.sameRepo(at[spaceOf[p.tab].id], keys).forEach((k) => due.add(k));
    }
    this.busy = busy;
    for (const m of machines()) {
      const ready = m.layout === "ready";
      if (ready && this.ready[m.name] === false) for (const k of keys) if (JSON.parse(k)[0] === m.name) due.add(k);
      this.ready[m.name] = ready;
    }
    if (window()?.active) {
      for (const k of keys) {
        const asks = this.git[k] || this.unsure.has(k);
        if (asks && !this.folded.has(JSON.parse(k)[0]) && now - (this.checked[k] ?? 0) > FALLBACK) due.add(k);
      }
    }
    return due;
  }

  // `key` and the other places in its repo (a commit there moves their ahead/behind).
  sameRepo(key, keys) {
    const repo = this.git[key]?.repo;
    return [key, ...(repo ? [...keys].filter((k) => this.git[k]?.repo === repo) : [])];
  }

  refreshMachines(cx) {
    cx.spawn(async cx => {
      try { const r = await hc(["machine", "ls", "--json"]); if (r.code === 0) this.machines = (JSON.parse(r.stdout).machines ?? []).filter((m) => !m.temporary); } catch {}
      cx.notify();
    });
  }

  rebuilt(machine) {
    return machine?.state === "unreachable" && /^a different core answers there \("[^"]+"\)$/.test(machine.why ?? "");
  }

  reconnect(machine, cx) {
    const name = machine.name;
    if (this.reconnecting[name]?.busy) return;
    const state = this.reconnecting[name] ??= { machine, removed: false };
    state.busy = true;
    state.error = null;
    localStorage.setItem("machines.reconnecting", JSON.stringify(this.reconnecting));
    cx.notify();
    cx.spawn(async cx => {
      try {
        const ask = async args => {
          const r = await hc([...args, "--json"]);
          if (r.code !== 0) {
            let error;
            try { error = JSON.parse(r.stdout || r.stderr).error?.message; } catch {}
            throw new Error(error || r.stderr || r.stdout || t("spaces.connect_failed"));
          }
        };
        if (!state.removed) {
          await ask(["machine", "rm", name]);
          state.removed = true;
          localStorage.setItem("machines.reconnecting", JSON.stringify(this.reconnecting));
        }
        const args = ["machine", "add"];
        if (machine.via) args.push("--via", machine.target);
        else args.push(machine.target);
        args.push("--name", name);
        if (machine.session) args.push("--session", machine.session);
        if (machine.temporary) args.push("--temp");
        await ask(args);
        this.folded.delete(name);
        localStorage.setItem("machines.folded", JSON.stringify([...this.folded]));
        delete this.reconnecting[name];
      } catch (e) {
        state.error = String(e.message ?? e);
        state.busy = false;
      }
      localStorage.setItem("machines.reconnecting", JSON.stringify(this.reconnecting));
      this.refreshMachines(cx);
      cx.notify();
    });
  }

  // One look at a time, each place once however often it was asked for meanwhile.
  refreshGit(keys, cx) {
    for (const k of keys) this.pending.add(k);
    if (this.refreshing) return;
    this.refreshing = true;
    cx.spawn(async (cx) => {
      while (this.pending.size) {
        const keys = [...this.pending];
        this.pending.clear();
        let next = 0;
        await Promise.all(Array.from({ length: Math.min(AT_ONCE, keys.length) }, async () => {
          while (next < keys.length) await this.check(keys[next++], cx);
        }));
      }
      this.refreshing = false;
      cx.notify();
    });
  }

  // One place's git: branch, ahead/behind, its repo.
  async check(key, cx) {
    const [on, cwd] = JSON.parse(key);
    this.checked[key] = Date.now();
    this.unsure.delete(key);
    try {
      // Ref-only reads avoid scanning the worktree or waking its index watch.
      // Two reads: a folder name may itself contain a newline.
      const [r, common] = await both(
        exec("git", ["rev-parse", "--path-format=absolute", "--show-toplevel"], { cwd, on }),
        exec("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], { cwd, on }),
      );
      if (r.code !== 0 || common.code !== 0) {
        // Only git's own "no" is remembered as no repo; anything else is asked again.
        if (!/not a git repository/i.test(r.code !== 0 ? r.stderr : common.stderr)) {
          this.unsure.add(key);
          this.git[key] ??= null;
        } else this.git[key] = null;
        return;
      }
      // The repo's own .git folder names it; a worktree's top differs from it.
      const top = r.stdout.replace(/\n$/, ""), repo = common.stdout.replace(/\n$/, "");
      const [branch, counts] = await both(
        exec("git", ["symbolic-ref", "-q", "HEAD"], { cwd, on }),
        exec("git", ["rev-list", "--left-right", "--count", "HEAD...@{upstream}"], { cwd, on }),
      );
      const name = repoName(repo);
      const [ahead, behind] = counts.code === 0 ? counts.stdout.trim().split(/\s+/).map(Number) : [0, 0];
      const info = { name, branch: branch.code === 0 ? branch.stdout.trim().replace(/^refs\/heads\//, "") : "(detached)", ahead, behind, repo: JSON.stringify([on, repo]), linked: repo !== `${top}/.git` };
      this.git[key] = info;
      if (!on) this.watch(repo, cx);
    } catch {
      // Couldn't ask (the machine is away): keep what it showed, look again later.
      this.git[key] ??= null;
      this.unsure.add(key);
    }
  }

  watch(repo, cx) {
    if (this.watching.has(repo)) return;
    const pending = watchFolder(repo);
    this.watching.set(repo, pending);
    cx.spawn(async (cx) => {
      let current = pending;
      try {
        for (;;) {
          await current;
          if (this.watching.get(repo) !== current) return;
          const mine = JSON.stringify([null, repo]);
          const keys = Object.keys(this.git).filter((k) => this.git[k]?.repo === mine);
          if (!keys.length) break;
          this.refreshGit(keys, cx);
          current = watchFolder(repo);
          this.watching.set(repo, current);
        }
      } catch {}
      if (this.watching.get(repo) === current) this.watching.delete(repo);
    });
  }

  menu(w) {
    openOverlay({ mod: MOD, kind: "popup", width: 216, height: 400, props: { role: "space-menu", id: w.id, ordinary: !w.machine && !this.bots.has(w.id) } });
  }

  // ---- dragging ----

  press(kind, id, e) {
    this.drag = { kind, id, at: e.position, moved: false };
    this.over = { kind, id };
  }

  // Whether what's held can be dropped on a row. `w`: the row's space, or null for a folder.
  fits(kind, w) {
    if (this.drag.kind === "folder") return kind === "folder";
    const held = spaces().find((s) => s.id === this.drag.id);
    if (!held) return false;
    if (!w) return !held.machine && !this.bots.has(held.id);
    return (held.machine ?? null) === (w.machine ?? null) && this.bots.has(held.id) === this.bots.has(w.id);
  }

  enter(e, kind, id, w, cx) {
    if (!this.drag) return;
    const lower = e.local_position.y > e.bounds.height / 2, after = lower && this.drag.kind === kind;
    const over = this.fits(kind, w) ? { kind, id, after } : null;
    if (this.over?.kind === over?.kind && this.over?.id === over?.id && this.over?.after === over?.after) return;
    this.over = over;
    cx.notify();
  }

  // Lets go over a row: what was held, when it can go there. A press that stayed put is a click on
  // the row itself, and one that moved a drop on another; anything else is nothing.
  release(kind, id, cx) {
    const { drag, over } = this;
    this.drop(cx);
    if (over?.kind !== kind || over.id !== id) return null;
    return drag.moved === (drag.kind === kind && drag.id === id) ? null : { ...drag, after: over.after };
  }

  drop(cx) {
    if (!this.drag) return;
    this.drag = this.over = null;
    cx.notify();
  }

  // Puts a dropped space in the group of another, before or after it: first the folder, then the order.
  place(id, w, after, cx) {
    cx.spawn(async (cx) => {
      const folder = folderOf(folders(), w.id);
      if (!w.machine && !this.bots.has(id) && folderOf(folders(), id) !== folder) {
        if (!(await saveFolders(filing(id, folder))) || folderOf(folders(), id) !== folder) return;
      }
      this.order(id, w.id, after, cx);
    });
  }

  order(id, to, after, cx) {
    const index = landing(spaces().map((s) => s.id), id, to, after);
    this.notice = null;
    try {
      if (index !== null) run("space.move", { id, index });
    } catch {
      this.notice = { text: t("spaces.unordered"), retry: (cx) => this.order(id, to, after, cx) };
    }
    cx.notify();
  }

  // While a space in a folder is dragged, a place to take it out of there, however long the list is.
  dropOut(c) {
    const over = this.over?.kind === "out";
    return h_flex().id("spaces-out").mt(6).h(34).flex_none().items_center().justify_center().rounded(7).border_1().border_dashed()
      .border_color(over ? c.accent : c.border).text_size(12).text_color(over ? c.foreground : c.dim)
      .on_mouse_move((_e, cx) => { if (this.drag && !over) { this.over = { kind: "out" }; cx.notify(); } })
      .on_mouse_up("left", (_e, cx) => { const held = this.release("out", undefined, cx); if (held) saveFolders(filing(held.id, null)); })
      .child(div().min_w(0).truncate().child(t("spaces.take_out")));
  }

  orderingDue(now) {
    return this.ordering && now - this.ordering.at >= 1000
      && this.ordering.machines.every(name => machines().some(m => m.name === name && m.layout === "ready"));
  }

  // Spaces in order, each worktree space moved under its main checkout's when both are in the same folder.
  ordered() {
    const sp = spaces(), ps = panes();
    const ready = (w) => this.shown.has(w.id) || where(w, ps) in this.git || Date.now() - (this.born[w.id] ??= Date.now()) > 1500;
    for (const w of sp) if (!this.shown.has(w.id) && ready(w)) this.shown.add(w.id);
    const list = sp.map((w, i) => {
      const g = this.git[where(w, ps)] ?? null;
      return { w, i, g, home: g && !this.bots.has(w.id) ? JSON.stringify([g.repo, w.machine ? null : folderOf(folders(), w.id)]) : null };
    });
    const mains = new Set(list.filter((r) => r.home && !r.g.linked).map((r) => r.home));
    const nested = (r) => r.g?.linked && mains.has(r.home);
    const out = [];
    const placed = new Set(); // repos (of one folder) whose worktrees are listed (under the first of its spaces)
    for (const r of list) {
      if (nested(r)) continue;
      out.push({ ...r, tree: null });
      if (!r.home || r.g.linked || placed.has(r.home)) continue;
      placed.add(r.home);
      const kids = list.filter((k) => nested(k) && k.home === r.home);
      kids.forEach((k, n) => out.push({ ...k, tree: n === kids.length - 1 ? "└─" : "├─" }));
    }
    // Simulate the batch so later indexes include earlier moves. An attempted
    // write can lose a sync conflict: allow the echo to settle before retrying.
    const order = sp.map(w => w.id);
    const target = out.map(r => r.w.id);
    const key = JSON.stringify([order, target, machines()]);
    if (order.every((id, i) => id === target[i])) {
      this.ordering = null;
    } else if (this.ordering?.key !== key || this.orderingDue(Date.now())) {
      const moved = new Set();
      this.ordering = { key, at: Date.now(), machines: [] };
      for (let i = 0; i < out.length; i++) {
        const from = order.indexOf(out[i].w.id);
        if (from === i) continue;
        run("space.move", { id: out[i].w.id, index: i + 1 });
        moved.add(out[i].w.machine ?? null);
        order.splice(i, 0, order.splice(from, 1)[0]);
      }
      this.ordering.machines = [...moved];
    }
    return out.filter(r => this.shown.has(r.w.id));
  }

  // This computer's rows: bots, folders with their spaces, the rest.
  local(rows, c, rail, draw) {
    const data = folders(), all = spaces(), groups = arrange(rows, data, this.bots);
    const held = !rail && this.drag?.moved && this.drag.kind === "space" && !this.bots.has(this.drag.id) && folderOf(data, this.drag.id);
    const list = [
      ...groups.bots.map(draw),
      ...groups.folders.flatMap(({ folder, rows }) => {
        const inside = members(data, all, this.bots, folder.id);
        const head = rail ? this.folderCell(folder, inside, c) : this.folderRow(folder, inside, c);
        if (folder.folded) {
          if (inside.some((s) => s.active)) this.front = head;
          return [head];
        }
        return [head, ...rows.map(draw), ...(inside.length || rail ? [] : [this.emptyFolder(folder, c)])];
      }),
      ...groups.rest.map(draw),
      ...(held ? [this.dropOut(c)] : []),
    ];
    return rows.length || this.loading(null) ? list : [...list, ...this.noSpaces(null, c, rail)];
  }

  // Where a machine has no space yet.
  noSpaces(m, c, rail) {
    const add = h_flex().id(`machine-new-${m ?? "local"}`).h(28).flex_none().px(rail ? 0 : 8).gap(7).items_center().rounded(7)
      .text_size(12).text_color(c.dim).hover((s) => s.bg(c.hover).text_color(c.foreground))
      .on_click(() => run("space.new", { machine: m ?? "" }))
      .when(rail, (el) => el.w(RAIL_CELL).rounded(6).justify_center().tooltip(t("spaces.new_on", { machine: m ?? t("spaces.this_computer") }))
        .child(h_flex().size(18).rounded(5).border_1().border_color(c.dim).items_center().justify_center().child(shipped("plus", 10))))
      .when(!rail, (el) => el.child(shipped("plus", 12)).child(t("spaces.new_there")));
    return rail ? [railCell(add)] : [div().px(8).pt(4).flex_none().text_size(12).text_color(c.dim).child(t("spaces.none")), add];
  }

  // The rows, under a header per machine once one isn't this computer.
  grouped(c, rail) {
    const rows = this.ordered();
    this.front = null;
    const draw = (r) => {
      const el = rail ? this.compact(r, c) : this.row(r, c);
      if (r.w.active) this.front = el;
      return el;
    };
    const remote = [...new Set([...rows.map((r) => r.w.machine).filter(Boolean), ...this.machines.map((m) => m.name), ...Object.keys(this.reconnecting)])].sort();
    const here = this.local(rows.filter((r) => !r.w.machine), c, rail, draw);
    const list = remote.length
      ? [this.machine(null, here, c, rail), ...remote.map((m) => this.machine(m, rows.filter((r) => r.w.machine === m).map(draw), c, rail))].flat()
      : here.length || !this.loading(null) ? here : [this.loadingRow(null, c, rail)];
    // Where the active space's row lands among the children this returns: the list scrolls by its direct
    // children, and folders, machine headers, login notes and loading rows count too.
    this.activeAt = this.front ? list.indexOf(this.front) : -1;
    return list;
  }

  loading(m) {
    const state = machines().find((k) => k.name === m)?.layout;
    return state === "loading" || (!state && this.machines.some((k) => k.name === m && k.state === "connected"))
      || spaces().some((s) => (s.machine ?? null) === m && !this.shown.has(s.id));
  }

  loadingRow(m, c, rail) {
    return h_flex().id(`machine-loading-${m ?? "local"}`).h(28).flex_none().px(rail ? 0 : 8).items_center().when(rail, (el) => el.justify_center())
      .text_size(12).text_color(c.dim).child(rail ? "…" : t("spaces.loading"));
  }

  // A machine's header and, unless it's folded, its rows.
  machine(m, rows, c, rail) {
    const repair = this.reconnecting[m];
    const machine = this.machines.find((k) => k.name === m) ?? repair?.machine;
    const connected = !m || machine?.state === "connected";
    const rebuilt = this.rebuilt(machine) || !!repair;
    const login = machine?.state === "needs_login" ? `hc machine login ${m}` : null;
    const folded = this.folded.has(m);
    const name = m ?? t("spaces.this_computer");
    const state = machineState(machine?.state);
    const mark = shipped(m ? "server" : "monitor", 13);
    const badge = div().absolute().right(-3).bottom(-2).size(6).rounded(3).border_1().border_color(c.chrome).bg(connected ? c.ansi2 : c.dim);
    const head = h_flex().id(`machine-${m ?? "local"}`).h(26).flex_none().px(rail ? 0 : 8).gap(7).items_center().text_size(11).text_color(c.dim)
      .when(rail, (el) => el.mt(4).w(RAIL_CELL).justify_center().rounded(6).tooltip(login ? t("spaces.login_rail", { machine: m, command: login }) : m ? `${m} · ${state}` : name))
      .cursor_pointer().hover((s) => s.bg(c.hover))
      // Letting go of a dragged space here does nothing.
      .on_mouse_up("left", (_e, cx) => this.drop(cx))
      .on_click((_e, cx) => {
        if (rail && login) { run("app.settings", { section: "machines" }); return; }
        folded ? this.folded.delete(m) : this.folded.add(m);
        localStorage.setItem("machines.folded", JSON.stringify([...this.folded]));
        cx.notify();
      })
      .when(machine?.keeps_running_after_logout === false, (el) => el.child(div().id(`machine-logout-${m}`)
        .flex_none().text_color(c.blocked).tooltip(t("spaces.stops_at_logout"))
        .on_click((_e, cx) => { cx.stop_propagation(); openOverlay({ mod: "machine-add", kind: "dialog", width: 560 }); }).child("⚠")))
      .when(!rail, (el) => el.child(mark))
      .when(rail, (el) => el.child(div().relative().flex_none().child(mark).when(Boolean(m), (x) => x.child(badge))))
      .when(!rail, (el) => el.child(div().flex_1().truncate().child(name))
        .when(!connected && !rebuilt && !login, (x) => x.child(div().flex_none().child(state)))
        .when(rebuilt, (x) => x.child(h_flex().flex_none().gap(3).items_center()
          .child(div().max_w(140).truncate().child(repair?.error || t("spaces.rebuilt")))
          .child(div().id(`machine-connect-${m}`).text_color(repair?.error ? c.blocked : c.muted)
            .hover((s) => s.text_color(c.foreground))
            .tooltip(repair?.error || t("spaces.rebuilt_hint"))
            .on_click((_e, cx) => { cx.stop_propagation(); this.reconnect(machine, cx); })
            .child(repair?.busy ? t("spaces.connecting") : t("spaces.connect")))))
        .when(connected, (x) => x.child(div().id(`machine-add-${m ?? "local"}`).flex_none().px(4).rounded(4).hover((s) => s.bg(c.hover).text_color(c.foreground))
          .on_click((_e, cx) => { cx.stop_propagation(); run("space.new", { machine: m ?? "" }); }).child("+")))
        .child(div().size(6).rounded(3).flex_none().bg(connected ? c.ansi2 : c.dim))
        .child(shipped(`chevron-${folded ? "right" : "down"}`, 11)));
    if (!rail && rebuilt) return [head];
    const cell = rail ? railCell : (el) => el;
    const guidance = !rail && login ? [v_flex().px(8).pb(6).gap(3).flex_none()
      .child(div().text_size(11).text_color(c.blocked).child(t("spaces.login")))
      .child(h_flex().gap(5).items_center()
        .child(div().flex_1().min_w(0).truncate().tooltip(login).text_size(11).text_color(c.muted).child(login))
        .child(div().id(`machine-login-copy-${m}`).flex_none().px(5).py(2).rounded(4)
          .text_size(11).text_color(c.foreground).bg(c.raised).cursor_pointer().hover((s) => s.bg(c.hover))
          .on_click((_e, cx) => { cx.stop_propagation(); cx.write_to_clipboard(login); this.copiedLogin = login; cx.notify(); })
          .child(this.copiedLogin === login ? t("spaces.copied") : t("spaces.copy"))))] : [];
    return [cell(head), ...guidance, ...(folded ? [] : rows.length ? rows : this.loading(m) ? [this.loadingRow(m, c, rail)] : this.noSpaces(m, c, rail))];
  }

  // What a click, a drop and a right click do on a folder, in the list and in the rail.
  folderActions(el, folder) {
    return el.cursor_pointer()
      .on_mouse_down("left", (e) => this.press("folder", folder.id, e))
      .on_mouse_move((e, cx) => this.enter(e, "folder", folder.id, null, cx))
      .on_mouse_up("left", (_e, cx) => {
        const held = this.release("folder", folder.id, cx);
        if (held?.kind === "space") this.file(held.id, folder.id);
        else if (held?.id === folder.id) saveFolders((data) => setFolder(data, folder.id, { folded: !folder.folded }));
        else if (held) saveFolders((data) => moveFolder(data, held.id, folder.id, held.after));
      })
      .on_mouse_down("right", () => openOverlay({ mod: MOD, kind: "popup", width: 216, height: 220, props: { role: "folder-menu", id: folder.id, count: members(folders(), spaces(), this.bots, folder.id).length } }));
  }

  file(id, folder) {
    if (folderOf(folders(), id) !== folder) saveFolders(filing(id, folder));
  }

  // The most urgent state in a folder and how many of its spaces have it. Quiet when all are idle.
  folderState(inside) {
    const found = mostUrgent(inside.map((s) => s.status));
    return found?.state === "idle" ? null : found;
  }

  // What a folder's row has no room to say.
  folderTip(folder, inside, state) {
    return [folder.name, state && stateText(state.state, state.count), t("folders.count", { n: inside.length })].filter(Boolean).join(" · ");
  }

  folderRow(folder, inside, c) {
    const over = this.over?.kind === "folder" && this.over.id === folder.id, drag = this.drag;
    const state = folder.folded ? this.folderState(inside) : null, roomy = sidebarWidth() >= ROOMY;
    return this.folderActions(h_flex().relative().id(`folder-${folder.id}`).h(30).px(8).gap(7).flex_none().items_center().rounded(8), folder)
      .hover((s) => s.bg(c.hover))
      .when(!roomy, (el) => el.tooltip(this.folderTip(folder, inside, state)))
      .when(folder.folded && inside.some((s) => s.active), (el) => el.bg(c.selected))
      .when(over && drag.kind === "space", (el) => el.bg(c.selected).border_1().border_color(c.accent))
      .when(drag?.moved && drag.kind === "folder" && drag.id === folder.id, (el) => el.opacity(0.5))
      .when(over && drag.kind === "folder" && drag.id !== folder.id, (el) => el.child(this.line(c, this.over.after)))
      .child(shipped(`chevron-${folder.folded ? "right" : "down"}`, 11).text_color(c.dim))
      .child(icon("folder", 15).text_color(paint(c, folder.color)))
      .child(div().flex_1().min_w(roomy ? SIDE_MIN : 0).truncate().font_medium().text_color(c.foreground).child(String(folder.name ?? "")))
      .when(Boolean(state), (el) => el.child(h_flex().flex_none().gap(5).items_center().text_size(11.5).text_color(c[state.state])
        .child(stateMark(c, state.state)).child(roomy ? stateText(state.state, state.count) : String(state.count))))
      .child(div().flex_none().text_size(11.5).text_color(c.dim).child(String(inside.length)));
  }

  // An open folder without spaces says what goes there, and takes a drop too.
  emptyFolder(folder, c) {
    return h_flex().id(`folder-empty-${folder.id}`).h(28).pl(26).pr(8).flex_none().items_center().text_size(12).text_color(c.dim)
      .on_mouse_move((e, cx) => { if (this.drag?.kind === "space") this.enter(e, "folder", folder.id, null, cx); })
      .on_mouse_up("left", (_e, cx) => { const held = this.release("folder", folder.id, cx); if (held?.kind === "space") this.file(held.id, folder.id); })
      .child(div().min_w(0).truncate().child(t("folders.empty")));
  }

  folderCell(folder, inside, c) {
    const state = folder.folded ? this.folderState(inside) : null;
    return railCell(this.folderActions(h_flex().id(`folder-${folder.id}`).relative().w(RAIL_CELL).h(26).rounded(6).justify_center().items_center(), folder)
      .hover((s) => s.bg(c.hover))
      .tooltip(this.folderTip(folder, inside, state))
      .when(folder.folded && inside.some((s) => s.active), (el) => el.bg(c.selected))
      .child(icon("folder", 15).text_color(paint(c, folder.color)))
      .when(Boolean(state), (el) => el.child(div().absolute().right(3).top(3).text_size(10.5).child(stateMark(c, state.state)))));
  }

  // Where a dragged row will land.
  line(c, below) {
    return div().absolute().left(0).right(0).h(2).bg(c.accent).when(below, (el) => el.bottom(0)).when(!below, (el) => el.top(0));
  }

  // Only what's unusual, after the name: "herdr \u00b7 spike \u21912 \u21931". The repo or
  // branch goes when the name already says it (a worktree is named after its branch),
  // and master/main go: nearly every space is on one. When the row is full, it
  // and the name both start from their text's width and give way in proportion.
  gitTail(g, tree, name, c, least) {
    const raw = g.branch ?? "detached";
    const fullName = name.toLowerCase();
    const emoji = EMOJI.exec(name)?.[0];
    const label = emoji ? name.slice(emoji.length).trim().toLowerCase() : fullName;
    const same = (a) => {
      const text = a.toLowerCase();
      return text === fullName || text === label;
    };
    const branch = same(raw) || raw === "master" || raw === "main" ? "" : raw;
    const repo = tree || same(g.name) ? "" : g.name;
    const where = [repo, branch].filter(Boolean).join(" \u00b7 ");
    return h_flex()
      .flex_auto()
      .min_w(where ? least : 0)
      .overflow_hidden()
      .gap(5)
      .justify_end()
      .items_center()
      .text_size(11.5)
      .text_color(c.dim)
      .when(Boolean(where), (el) => el.child(div().min_w(0).truncate().child(where)))
      .when(g.ahead > 0, (el) => el.child(div().flex_none().text_color(c.ansi2).child(`\u2191${g.ahead}`)))
      .when(g.behind > 0, (el) => el.child(div().flex_none().text_color(c.ansi1).child(`\u2193${g.behind}`)));
  }

  // How many agents a space has, and the most urgent state among them; null without agents.
  agentState(w) {
    const states = agents().filter((a) => a.space === w.id).map((a) => a.status), found = mostUrgent(states);
    return found && { state: found.state, count: states.length, text: stateText(found.state, states.length) };
  }

  row({ w, g, tree, folder, bot }, c) {
    const on = w.active, drag = this.drag, found = this.agentState(w), roomy = sidebarWidth() >= ROOMY;
    const over = drag?.kind === "space" && drag.id !== w.id && this.over?.kind === "space" && this.over.id === w.id;
    return v_flex()
      .relative()
      .id(`space-${w.id}`)
      .pl(folder ? 26 : 8)
      .pr(8)
      .h(tree ? 28 : 30)
      .flex_none()
      .justify_center()
      .rounded(8)
      .when(!roomy, (el) => el.tooltip([w.name, bot && t("spaces.bot"), found?.text].filter(Boolean).join(" · ")))
      .when(on, (el) => el.bg(c.selected))
      .when(!on, (el) => el.hover((s) => s.bg(c.hover)))
      .when(drag?.moved && drag.kind === "space" && drag.id === w.id, (el) => el.opacity(0.5))
      .when(over, (el) => el.child(this.line(c, this.over.after)))
      .on_mouse_down("left", (e) => this.press("space", w.id, e))
      .on_mouse_move((e, cx) => this.enter(e, "space", w.id, w, cx))
      .on_mouse_up("left", (_e, cx) => {
        const held = this.release("space", w.id, cx);
        if (held?.kind !== "space") return;
        if (held.id === w.id) run("space.select", { id: w.id });
        else this.place(held.id, w, held.after, cx);
      })
      .on_mouse_down("right", () => this.menu(w))
      .child(
        h_flex()
          .gap(9)
          .items_center()
          .when(Boolean(tree), (el) => el.pl(22).child(shipped("branch", 13).text_color(c.dim)))
          .when(!tree, (el) => el.child(h_flex().size(18).flex_none().rounded(5).bg(paint(c, (shared("space.colors") ?? {})[w.id] ?? "ansi6")).items_center().justify_center()
            .text_size(10.5).font_bold().text_color("#ffffff").child(spaceAvatar(w.name))))
          .child(div().flex_initial().min_w(roomy ? SIDE_MIN : 0).truncate().text_color(c.foreground).child(w.name))
          .when(Boolean(bot) && roomy, (el) => el.child(div().flex_none().ml(-4).text_size(11.5).text_color(c.dim).child(`· ${t("spaces.bot")}`)))
          .child(g ? this.gitTail(g, tree, w.name, c, found || !roomy ? 0 : SIDE_MIN) : div().flex_1())
          .when(Boolean(found), (el) => el.child(h_flex().flex_none().gap(4).items_center().text_size(11.5).text_color(found.state === "idle" ? c.dim : c[found.state])
            .when(found.state !== "idle", (x) => x.child(stateMark(c, found.state))).child(roomy ? found.text : String(found.count)))),
      );
  }

  compact({ w, i }, c) {
    // A space speaks up only when something in it needs you.
    const loud = w.status === "blocked" || w.status === "done", found = this.agentState(w);
    return railCell(h_flex()
      .id(`space-${w.id}`)
      .relative()
      .w(RAIL_CELL)
      .h(26)
      .rounded(6)
      .justify_center()
      .items_center()
      .when(w.active, (el) => el.bg(c.selected))
      .when(!w.active, (el) => el.hover((s) => s.bg(c.hover)))
      .tooltip([w.name, found?.text].filter(Boolean).join(" · "))
      .on_click(() => run("space.select", { id: w.id }))
      .on_mouse_down("right", () => this.menu(w))
      .child(div().text_color(w.active ? c.foreground : c.muted).child(String(i + 1)))
      .child(div().absolute().right(5).text_color(c[w.status] ?? c.unknown).child(loud ? "●" : "·")));
  }

  // Each space keeps a color; a new one gets the color used least.
  colorSpaces(all) {
    const ids = new Set(all.map((p) => p.id)), before = shared("space.colors") ?? {};
    const kept = Object.fromEntries(Object.entries(before).filter(([id]) => ids.has(id)));
    let changed = Object.keys(kept).length !== Object.keys(before).length;
    for (const p of all) {
      if (kept[p.id] || p.name === "~") continue;
      const uses = (color) => Object.values(kept).filter((v) => v === color).length;
      kept[p.id] = Object.keys(COLORS).reduce((best, color) => (uses(color) < uses(best) ? color : best));
      changed = true;
    }
    if (changed) setShared("space.colors", kept);
  }

  render(c) {
    const rail = sidebarWidth() < RAIL, all = spaces(), broken = foldersBroken();
    this.colorSpaces(all);
    this.bots = botSpaces(all, botsRoot());
    const list = this.grouped(c, rail);
    // Bring the active space into view when it, or its place in the list, changes; a row already in view stays put.
    const active = all.find((p) => p.active)?.id;
    if (active !== this.revealed || this.activeAt !== this.revealedAt) {
      this.revealed = active;
      this.revealedAt = this.activeAt;
      if (this.activeAt >= 0) this.scroll.scroll_to_item(this.activeAt);
    }
    const notice = this.notice ?? (broken ? { text: t("folders.unreadable"), retry: () => readFolders() } : null);
    return v_flex().size_full().min_h(0).bg(c.chrome).text_size(13)
      .on_window_mouse_move((e, cx) => {
        if (!this.drag) return;
        // Let go outside the list.
        if (e.pressed_button !== "left") { this.drop(cx); return; }
        const { at, moved } = this.drag;
        if (moved || Math.hypot(e.position.x - at.x, e.position.y - at.y) < DRAG_FROM) return;
        this.drag.moved = true;
        cx.notify();
      })
      .child(h_flex().h(31).pl(16).pr(10).flex_none().items_center().text_size(11.5).text_color(c.dim)
        .when(rail, (el) => el.pl(0).pr(0).justify_center())
        .when(!rail, (el) => el.child(div().flex_1().child(t("spaces.title"))))
        .when(!rail && !broken, (el) => el.child(iconButton("folder-new", c, "folder-plus", t("folders.new"), () => openFolderEditor())))
        .child(iconButton("space-new", c, "plus", t("spaces.new"), () => run("space.new"))))
      .when(Boolean(notice) && !rail, (el) => el.child(v_flex().id("spaces-notice").mx(8).mb(6).p(8).gap(6).flex_none().rounded(8).bg(c.raised)
        .when(notice === this.notice, (x) => x.relative().pr(30).child(div().absolute().top(1).right(1).child(iconButton("notice-close", c, "x", "", (_e, cx) => { this.notice = null; cx.notify(); }))))
        .child(div().text_size(11.5).text_color(c.ansi3).child(notice.text))
        .child(h_flex().child(button("notice-retry", c, { label: notice === this.notice ? t("spaces.retry") : t("folders.read_again") }, (_e, cx) => cx.spawn((cx) => notice.retry(cx)))))))
      .child(v_flex().flex_1().min_h(0).px(rail ? 0 : 8).pb(14).overflow_y_scrollbar().mode("always").track_scroll(this.scroll)
        // A block above (another mod's) growing, or the window resizing, shrinks this list and can push the active space out.
        .on_size_change((_size, cx) => { if (this.activeAt >= 0) { this.scroll.scroll_to_item(this.activeAt); cx.notify(); } })
        // Let go where nothing takes it: nothing happens.
        .on_mouse_up("left", (_e, cx) => this.drop(cx))
        .children(list));
  }
}
