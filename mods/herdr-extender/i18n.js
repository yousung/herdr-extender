// Words come from locales/<code>.json. A new language is one new file: nothing here names one.
import { appHome, exec, readTextFile, setShared, shared } from "herdr";

const FOLDER = () => `${appHome()}/mods/herdr-extender/locales`;
const CHOICE = "herdr-extender.language";
const packs = new Map();
let system = "en";

async function read(code) {
  if (packs.has(code)) return;
  const text = await readTextFile(`${FOLDER()}/${code}.json`);
  if (text) packs.set(code, JSON.parse(text));
}

// The pack for a locale such as "pt-BR": itself, else its language, else English.
function pick(locale) {
  const wanted = String(locale).replace("_", "-").toLowerCase();
  const codes = [...packs.keys()];
  return codes.find((c) => c.toLowerCase() === wanted) ?? codes.find((c) => c.toLowerCase() === wanted.split("-")[0]) ?? "en";
}

export async function loadLocales() {
  const listed = await exec("ls", [FOLDER()]);
  const codes = listed.stdout.split("\n").filter((name) => name.endsWith(".json")).map((name) => name.slice(0, -5));
  for (const code of codes) {
    try { await read(code); } catch (error) { console.log(`locale ${code}: ${error}`); }
  }
  const mac = await exec("defaults", ["read", "-g", "AppleLanguages"]).catch(() => null);
  const found = mac?.code === 0 ? /[A-Za-z]{2,3}(-[A-Za-z0-9]+)*/.exec(mac.stdout)?.[0] : null;
  const lang = found ?? (await exec("sh", ["-c", "echo $LANG"]).catch(() => null))?.stdout.split(".")[0].trim();
  system = lang || "en";
}

export const language = () => pick(shared(CHOICE) ?? system);
export const languages = () => [...packs.entries()].map(([code, pack]) => ({ code, name: pack._language ?? code }));
export const setLanguage = (code) => setShared(CHOICE, code);

export function t(key, values = {}) {
  const text = packs.get(language())?.[key] ?? packs.get("en")?.[key] ?? key;
  return text.replace(/\{(\w+)\}/g, (whole, name) => (name in values ? String(values[name]) : whole));
}

const two = (n) => String(n).padStart(2, "0");

export function clock(hour, minute) {
  return t(hour < 12 ? "time.am" : "time.pm", { h12: hour % 12 || 12, h24: two(hour), mm: two(minute) });
}

export function scheduleText(view) {
  if (!view || view.kind === "custom") return t("schedule.custom_at");
  if (view.kind === "hourly") return t("schedule.hourly_at", { minute: two(view.minute) });
  const time = clock(view.hour, view.minute);
  return t(`schedule.${view.kind}_at`, { time, day: view.day === null ? "" : t(`day.${view.day}`) });
}

function span(prefix, now, seconds) {
  if (seconds < 60) return t(now);
  if (seconds < 3600) return t(`${prefix}.minutes`, { n: Math.floor(seconds / 60) });
  if (seconds < 86400) return t(`${prefix}.hours`, { n: Math.floor(seconds / 3600) });
  return t(`${prefix}.days`, { n: Math.floor(seconds / 86400) });
}
export const until = (at) => span("in", "in.soon", at - Date.now() / 1000);
export const since = (at) => span("ago", "ago.now", Date.now() / 1000 - at);

export function took(seconds) {
  if (seconds < 60) return t("took.seconds", { n: Math.round(seconds) });
  if (seconds < 3600) return t("took.minutes", { n: Math.round(seconds / 60) });
  return t("took.hours", { h: Math.floor(seconds / 3600), m: Math.round((seconds % 3600) / 60) });
}
