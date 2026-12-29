// Commands whose answer is needed. run() gives none, so they go through the herdr-app command.
import { exec, home, panes, spaces } from "herdr";

// Looked up first: a command that didn't answer may have done its work, so it's never tried twice.
const FIND = 'command -v herdr-app || { [ -x "$1" ] && echo "$1"; }';

// What the command made, or {error, detail}. "start_unknown" means nobody knows whether it did anything.
export async function app(command, args) {
  const found = await exec("sh", ["-c", FIND, "sh", `${home()}/.local/bin/herdr-app`]).catch(() => null);
  const program = found?.stdout.trim().split("\n")[0];
  if (!program) return { error: "no_app" };
  let done;
  try {
    done = await exec(program, ["do", command, JSON.stringify(args)]);
  } catch (error) {
    return { error: "start_unknown", detail: String(error) };
  }
  let made;
  try {
    made = JSON.parse(done.stdout);
  } catch {
    return done.code ? { error: "app_failed", detail: done.stderr || done.stdout } : { error: "start_unknown", detail: done.stdout };
  }
  return made.error ? { error: "app_failed", detail: String(made.error) } : made;
}

// The pane of a terminal, but only when it's in that tab and space, as far as they are known: a terminal can be moved.
export const paneAt = ({ terminal, tab, space }) => panes().find((p) => p.terminal === terminal && (!tab || p.tab === tab)
  && (!space || spaces().some((s) => s.id === space && s.tabs.some((x) => x.id === p.tab))));

// What look() finds, once the app shows it; null after ten seconds.
export async function find(cx, look) {
  for (let i = 0; i < 100; i++) {
    const found = look();
    if (found) return found;
    await cx.sleep(100);
  }
  return null;
}

// A new space on this computer: {space, tab, terminal}. args as for space.new: name, folder, argv, …
export async function makeSpace(args) {
  const made = await app("space.new", { ...args, machine: "" });
  return made.error || made.space ? made : { error: "start_unknown" };
}
