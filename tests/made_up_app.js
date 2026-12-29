// A made-up app for the tests of the bot and routine screens: copies of the mod's files next to stand-ins for its modules.
import { cpSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, beforeEach } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const MODULES = {
  "gpui-kit": `
    // Takes every builder call, and draws what .when() shows, so a mistake there is found.
    // Like the app, it refuses a color that is none. Its .node says what was built.
    export const el = () => {
      const node = { id: null, calls: {}, inside: [] };
      const it = new Proxy(function () {}, { get: (_t, k) => typeof k === "symbol" ? undefined : k === "node" ? node
        : (...a) => {
          if (["bg", "text_color", "border_color"].includes(k) && !/^#([0-9a-f]{6}|[0-9a-f]{8})$/i.test(a[0])) throw new TypeError(k + ": " + a[0] + " is no color");
          node.calls[k] = a;
          if (k === "when" && a[0]) a[1](it);
          if (k === "id") { node.id = a[0]; globalThis.world.ids.push(a[0]); globalThis.world.nodes[a[0]] = node; }
          if (k === "on_click") globalThis.world.clicks[globalThis.world.ids.at(-1)] = a[0];
          if (k === "child") node.inside.push(a[0]?.node ?? a[0]);
          if (k === "children") node.inside.push(...a[0].map((x) => x?.node ?? x));
          return it;
        } });
      return it;
    };
    export const div = el, svg = el, image = el;
    export class View {}`,
  "gpui-base": `
    import { el } from "gpui-kit";
    export const h_flex = el, v_flex = el, Input = { new: el }, Textarea = { new: el };
    const field = { new: ({ value = "" } = {}) => ({ value: () => value, set_value: (x) => { value = x; }, on() {}, focus() {} }) };
    export const InputState = field, TextareaState = field;`,
  herdr: `
    const w = () => globalThis.world;
    export const home = () => "/me", appHome = () => "/app", window = () => null, theme = () => ({}), shared = () => undefined, setShared = () => {};
    export const spaces = () => w().spaces, panes = () => w().panes, agents = () => w().agents, terminals = () => w().terminals, focused = () => w().focused;
    export const run = (name, args) => { w().log.push([name, args]); w().onRun?.(name, args); };
    export const notify = (n) => { w().log.push(["notify", n.title, n]); };
    export const openOverlay = (o) => { w().log.push(["open", o.props]); }, closeOverlay = (id) => { w().log.push(["close", id]); };
    export const pickFolder = async () => typeof w().picked === "function" ? w().picked() : w().picked;
    export const readTextFile = async (p) => { if (w().files[p] instanceof Error) throw w().files[p]; return w().files[p] ?? null; };
    export const writeTextFile = async (p, text, expected) => {
      await w().onWrite?.();
      if ((w().files[p] ?? null) !== expected) throw new Error("stale");
      w().files[p] = text;
    };
    export const hc = async ([command, address, ...labels]) => command === "label" ? w().onLabel(address, Object.fromEntries(labels.map((x) => x.split("=")))) : ({ code: 0, stdout: JSON.stringify(w().facts[labels[0]] ?? { error: "not_found" }) });
    export const exec = async (program, args) => {
      if (program === "sh") return { code: 0, stdout: w().program };
      if (program === "/bin/herdr-app") { w().log.push(["app", args[1], JSON.parse(args[2])]); const made = await w().app(args[1], JSON.parse(args[2])); return { code: made.error ? 1 : 0, stdout: JSON.stringify(made), stderr: "" }; }
      if (program === "test") return { code: 0, stdout: "" };
      w().calls.push(args);
      const answer = w().command[args[0]];
      return { code: 0, stdout: JSON.stringify(typeof answer === "function" ? await answer(args) : answer), stderr: "" };
    };`,
};

const folder = mkdtempSync(join(tmpdir(), "screens-"));
after(() => rmSync(folder, { recursive: true, force: true }));
const mod = fileURLToPath(new URL("../mods/herdr-extender/", import.meta.url));
for (const name of readdirSync(mod).filter((x) => x.endsWith(".js"))) cpSync(join(mod, name), join(folder, name));
writeFileSync(join(folder, "package.json"), '{"type": "module"}');
for (const [name, text] of Object.entries(MODULES)) {
  mkdirSync(join(folder, "node_modules", name), { recursive: true });
  writeFileSync(join(folder, "node_modules", name, "package.json"), '{"type": "module", "main": "index.js"}');
  writeFileSync(join(folder, "node_modules", name, "index.js"), text);
}
globalThis.world = { ids: [], nodes: {}, clicks: {} };
const load = (name) => import(pathToFileURL(join(folder, name)));
export const { Screen } = await load("screen.js");
export const { Bots, BotPanel, BotsToggle } = await load("bots.js");
export const { BotEditor } = await load("bot-edit.js");
export const { ModelPicker } = await load("bot-models.js");
export const { Editor } = await load("editor.js");
export const { Output, runWindow, openRun } = await load("output.js");
export const { WorkFolder } = await load("work-folder.js");
export const { makeSpace } = await load("herdr-app.js");
export const { runDetail } = await load("ui.js");

export const cx = { spawn: (body) => { body(cx); }, notify() {}, sleep: async () => {}, write_to_clipboard() {}, stop_propagation() {}, timer: { every() {}, after() {} } };
export const settle = async () => { for (let i = 0; i < 400; i++) await null; };
export const now = Date.now() / 1000;
export const HOME = "/me/.config/herdr-extender";
export const at = (id) => `${HOME}/bots/${id}`;
export const bot = (id, name, more = {}) => ({ id, name, agent: "claude", folder: at(id), space: null, space_error: null, argv: ["claude"], ...more });
export const space = (id, more = {}) => ({ id, name: id, made: `/src/${id}`, current_folder: `/src/${id}`, folder: `/src/${id}`, work_folder: "", bot: null, folder_id: null, ...more });
export const live = (id, more = {}) => ({ id, name: `live ${id}`, folder: `/src/${id}`, machine: null, active: false, tabs: [{ id: `tab-${id}` }], ...more });
export const task = (id, state, more = {}) => ({
  id, routine: "_sent", kind: "send", bot: "b1", bot_name: "One", space: "s1", space_name: "s1", name: `task ${id}`, trigger: "send", state, reason: null, detail: "",
  terminal: null, folder: "/work", queued_at: now - 90, started: state === "queued" ? null : now - 60, ended: null, owned: true, ...more,
});
// What a bot did by itself.
export const job = (id, state, more = {}) => task(id, state, { routine: "_bot", kind: "bot_job", job: "look_around", space: undefined, space_name: undefined, trigger: "schedule", outcome: null, ...more });
export const routine = (id, target) => ({
  id, name: id, target, enabled: true, prompt: "p", folder: "~/typed", agent: "claude", permission: "full", allow: [], args: "", session: "new", precheck: "", timeout_minutes: 60,
  close_when_done: true, schedule: "0 9 * * *", schedule_view: { kind: "daily", hour: 9, minute: 0, day: null }, next_run: now + 99, last_run: null,
});
export const c = new Proxy({}, { get: () => "#123456" });
export const w = () => globalThis.world;
export const said = (name) => w().log.filter((x) => x[0] === name);

// A promise and the function that ends it.
export const later = () => { let end; const wait = new Promise((r) => { end = r; }); return { wait, end }; };

// What the command answers from. Global, so that a test can put another in its place.
globalThis.runs = [];
globalThis.data = null;
beforeEach(() => {
  runs = [];
  data = { bots: [bot("b1", "One"), bot("b2", "Two", { agent: "codex" })], spaces: [space("s1"), space("s2")], folders: [], home: HOME, cron: true, core_error: null, folders_error: null, spaces_error: null };
  globalThis.world = {
    ids: [], nodes: {}, clicks: {}, log: [], calls: [], files: {}, facts: {}, panes: [], agents: [], terminals: [], focused: null, picked: null, program: "/bin/herdr-app\n",
    spaces: [live("s1"), live("s2")], app: async () => ({ error: "no" }),
    command: {
      bots: () => data,
      list: () => ({ routines: [routine("r1", "bot:b1"), routine("r2", "space:s1")], spaces: data.spaces, cron: true, core_error: data.core_error }),
      runs: (args) => {
        const value = (name) => args[args.indexOf(name) + 1];
        let found = runs;
        if (args.includes("--open")) return { runs: found.filter((r) => ["queued", "running", "waiting"].includes(r.state) || r.closing) };
        if (args.includes("--id")) found = found.filter((r) => r.routine === value("--id"));
        if (args.includes("--bot")) found = found.filter((r) => r.bot === value("--bot"));
        return { runs: found.slice(0, args.includes("--limit") ? Number(value("--limit")) : 100) };
      },
      output: { output: "text" },
    },
  };
});
export const panel = async (id = "b1", overlay = "o") => { const p = new BotPanel({ id, overlay }, cx); await settle(); p.render(c); return p; };
export const again = async (p) => { p.refresh(cx); await settle(); p.render(c); };
export const sent = (name) => w().calls.filter((x) => x[0] === name).map((x) => x.slice(1));
