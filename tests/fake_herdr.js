// The parts of the app's `herdr` module that folders.js uses, over one file held in memory.
export const app = { file: null, shared: {}, spaces: [], ran: [], said: [], writes: 0, before: null, slow: null };

export const home = () => "/home/me";
export const spaces = () => app.spaces;
export const shared = (key) => app.shared[key];
export const setShared = (key, value) => { app.shared[key] = value; };
export const run = (name, args) => { app.ran.push([name, args]); };
export const notify = (n) => { app.said.push(n.title); };

export async function readTextFile() {
  const { file } = app;
  if (app.slow) await app.slow();
  if (file instanceof Error) throw file;
  return file;
}

// Like the app's: refused when the file isn't what the writer read.
export async function writeTextFile(_path, text, expected) {
  app.before?.();
  if (app.file !== expected) throw new Error("stale");
  app.file = text;
  app.writes += 1;
}

export const appHome = () => "/home/me/.config/herdr-app";
export const exec = async () => ({ code: 1, stdout: "", stderr: "" });
