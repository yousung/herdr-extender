// Folders for the spaces of this computer. They live in one file, in the format of
// jankeesvw/herdr-space-folders, so that mod and this one can take turns:
//   { list: [{ id, name, color, folded, … }], of: { spaceId: folderId }, at }
// A space is in a folder only when `of` says so: a bot sends to the same spaces the list shows.
// The first half only turns data into data; the second half reads and writes the file.
import { home, notify, readTextFile, setShared, shared, spaces, writeTextFile } from "herdr";
import { t } from "./i18n.js";

const NONE = { list: [], of: {} };
const URGENT = ["blocked", "done", "working", "idle"];
// What a stored color name looks like (the same in every mod that draws space
// avatars): one strong color per hue, light and dark alike.
export const COLORS = { ansi6: "#22a99a", ansi3: "#e3814f", ansi4: "#5b8def", ansi5: "#8b7cf6", ansi2: "#3fae6a", ansi1: "#d9649a" };
// The file may say anything, also "constructor".
export const paint = (c, color) => (typeof color !== "string" ? c.dim : /^#[0-9a-f]{6}$/i.test(color) ? color : Object.hasOwn(COLORS, color) ? COLORS[color] : c.dim);
const isObject = (x) => typeof x === "object" && x !== null && !Array.isArray(x);

// What the file says, or null when it can't be used.
export function parse(text) {
  let data;
  try { data = JSON.parse(text); } catch { return null; }
  if (!isObject(data) || !Array.isArray(data.list) || !isObject(data.of)) return null;
  const ids = data.list.map((f) => (isObject(f) && typeof f.id === "string" ? f.id : ""));
  if (ids.includes("") || new Set(ids).size < ids.length) return null;
  return Object.values(data.of).every((id) => typeof id === "string") ? data : null;
}

// A path without its empty and "." parts, which say nothing: the command compares paths like that.
const plain = (path) => path.replace(/(\/\.?)+(?=\/|$)/g, "");

// The spaces of this computer made in a bot's folder. They are never in a folder here, also when
// two share one or the bot is gone.
export const botSpaces = (all, root) => new Set(all
  .filter((s) => {
    const folder = plain(s.folder ?? "");
    return !s.machine && folder.startsWith(root) && /^[a-z0-9][a-z0-9-]{0,63}$/.test(folder.slice(root.length));
  })
  .map((s) => s.id));

// The folder a space is in, or null.
export const folderOf = ({ list, of }, id) => (list.some((f) => f.id === of[id]) ? of[id] : null);

// The spaces in a folder, in Herdr's order: what the list counts and `send --folder` sends to.
export const members = (data, all, bots, folder) =>
  all.filter((s) => !s.machine && !bots.has(s.id) && folderOf(data, s.id) === folder);

// Rows ({ w: space }) of this computer as the list shows them: bots, then each folder's, then the rest.
export function arrange(rows, data, bots) {
  const placed = rows.map((r) => (bots.has(r.w.id) ? { ...r, bot: true, folder: null } : { ...r, folder: folderOf(data, r.w.id) }));
  return {
    bots: placed.filter((r) => r.bot),
    folders: data.list.map((folder) => ({ folder, rows: placed.filter((r) => r.folder === folder.id) })),
    rest: placed.filter((r) => !r.bot && !r.folder),
  };
}

// Where `space.move` puts a space to land before or after another, from 1; null when it's there already.
export function landing(ids, id, to, after) {
  const index = ids.filter((x) => x !== id).indexOf(to) + (after ? 1 : 0);
  return id === to || !ids.includes(id) || !ids.includes(to) || ids[index] === id ? null : index + 1;
}

// The most urgent of these states and how many have it; null when there is none.
export function mostUrgent(states) {
  const state = URGENT.find((s) => states.includes(s));
  return state ? { state, count: states.filter((s) => s === state).length } : null;
}

// Changes: each takes the file's data and returns the new data, or the same when there's nothing to do.
export const putSpace = (data, id, folder) =>
  folder && !data.list.some((f) => f.id === folder) ? data : { ...data, of: { ...data.of, [id]: folder ?? "" } };

// The new folder comes last. Its id is made from the list it joins, so no other has it.
export function addFolder(data, fields) {
  let id = `f${Date.now().toString(36)}`;
  while (data.list.some((f) => f.id === id)) id += "0";
  return { ...data, list: [...data.list, { id, ...fields }] };
}

export const setFolder = (data, id, fields) =>
  data.list.some((f) => f.id === id) ? { ...data, list: data.list.map((f) => (f.id === id ? { ...f, ...fields } : f)) } : data;

export const removeFolder = (data, id) => ({
  ...data,
  list: data.list.filter((f) => f.id !== id),
  of: Object.fromEntries(Object.entries(data.of).filter(([, folder]) => folder !== id)),
});

// Puts one folder before or after another.
export function moveFolder(data, id, to, after) {
  const index = landing(data.list.map((f) => f.id), id, to, after);
  if (index === null) return data;
  const list = data.list.filter((f) => f.id !== id);
  list.splice(index - 1, 0, data.list.find((f) => f.id === id));
  return { ...data, list };
}

const FILE = () => `${home()}/.config/herdr-space-folders.json`;
// The file's data for every open copy; false when the file is there but can't be used.
const SHARED = "herdr-extender.folders";

export const botsRoot = () => `${home()}/.config/herdr-extender/bots/`;
export const folders = () => shared(SHARED) || NONE;
export const foldersBroken = () => shared(SHARED) === false;

let turns = 0, shown = 0; // Reads and writes are counted, so that an older answer never comes last.

function show(data, turn) {
  if (turn < shown) return;
  shown = turn;
  if (JSON.stringify(shared(SHARED)) !== JSON.stringify(data)) setShared(SHARED, data);
}

export async function readFolders() {
  const turn = ++turns;
  let text = "";
  // No file means no folders; one that can't be read is never written over.
  try { text = await readTextFile(FILE()); } catch (error) { console.log(`folders: ${error}`); }
  const data = text === null ? NONE : parse(text);
  show(data ?? false, turn);
  return { text, data };
}

// Saves a change. Returns why it wasn't saved, or null.
export async function changeFolders(change) {
  let last;
  for (let tries = 0; tries < 3; tries++) {
    const { text, data } = await readFolders();
    if (!data) return t("folders.unreadable");
    // The file is as it was, so it wasn't another change that stopped the last write.
    if (tries && text === last) return t("folders.unsaved");
    last = text;
    const changed = change(data);
    if (changed === data) return null;
    const next = { ...changed, at: Math.max(Date.now(), (Number(data.at) || 0) + 1) };
    // Refused when the file changed since it was read: change what it says now.
    const written = `${JSON.stringify(next)}\n`;
    if (!parse(written)) return t("folders.unsaved"); // Never write what couldn't be read again.
    try { await writeTextFile(FILE(), written, text); } catch (error) { console.log(`folders: ${error}`); continue; }
    show(next, ++turns);
    return null;
  }
  return t("folders.conflict");
}

// Saves a change and says so when that fails. True: it's saved.
export async function saveFolders(change) {
  const problem = await changeFolders(change);
  if (problem) notify({ title: problem, level: "error" });
  return !problem;
}

// Puts a space in a folder, or in none with null. Does nothing when either is gone by then.
export const filing = (id, folder) => (data) => (spaces().some((s) => s.id === id) ? putSpace(data, id, folder) : data);
