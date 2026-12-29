// Everything about routines goes through the herdr-extender command, which prints JSON.
import { exec, home, setShared, shared } from "herdr";
import { t } from "./i18n.js";

const CHANGED = "herdr-extender.changed";
const LIMIT = 120000;
export const MOD = "herdr-extender";

export async function call(...args) {
  const began = Date.now();
  let done;
  try {
    done = await exec(`${home()}/.local/bin/herdr-extender`, args, { timeout: LIMIT });
  } catch {
    return { error: Date.now() - began < LIMIT - 1000 ? "no_command" : "core_failed" };
  }
  try {
    return JSON.parse(done.stdout);
  } catch {
    return { error: "other", detail: done.stderr };
  }
}

// After a change: every open copy of this mod reads again.
export async function change(...args) {
  const result = await call(...args);
  setShared(CHANGED, Date.now());
  return result;
}
export const changedAt = () => shared(CHANGED) ?? 0;

export function errorText(result) {
  if (result.error === "no_command") return t("routines.no_command");
  const key = `error.${result.error}`, text = t(key, { field: result.detail ?? "" });
  return text === key ? t("error.other") : text;
}
