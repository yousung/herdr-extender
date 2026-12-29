"""Bots, the folders spaces work in, and the sidebar's folders, as files."""

import json
import re
import secrets
import shutil
import time
from pathlib import Path

from .models import EFFORT, MODEL
from .store import BOT, CHOICES, ID, OPEN, RoutineError, folder_path, write_atomic

TEMPLATES = Path(__file__).resolve().parent / "templates"
LANGUAGE = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]+)*")
TEXTS = {"soul": "SOUL.md", "memory": "MEMORY.md"}
# What makes each agent read them when it starts in the bot's folder.
FIXED = {
    "CLAUDE.md": "@SOUL.md\n@MEMORY.md\n",
    "AGENTS.md": "Before anything else, read SOUL.md and MEMORY.md in this folder in full. They say who you are and what you remember.\n",
}
# With "ask" it asks the person as usual, but not about its own folder and the commands its work is made of.
# A rule goes by what the agent writes, so both ways to write the path are there.
WORDS = ("send", "wait", "cancel", "bots", "runs", "output")
COMMANDS = [f"Bash({home}/.local/bin/herdr-extender {word} *)" for home in ("~", Path.home()) for word in WORDS]
CHAT = {
    ("claude", "full"): ["claude", "--dangerously-skip-permissions"],
    ("claude", "ask"): ["claude", "--permission-mode", "acceptEdits"],
    ("codex", "full"): ["codex", "--no-daemon", "--dangerously-bypass-approvals-and-sandbox"],
    # Codex has no such option. It asks before a command leaves its sandbox, and the person can allow it for good there.
    ("codex", "ask"): ["codex", "--no-daemon", "--sandbox", "workspace-write", "--ask-for-approval", "on-request"],
}
# What a bot.json that doesn't say has.
DEFAULTS = {
    "description": "", "agent": "claude", "model": None, "effort": None, "permission": "full", "active": True,
    "schedules": {"look_around": False, "every_hours": 4, "memory": False},
    "notifications": {"mute": False, "permission": True, "done": True, "failed": True},
    "language": "en",
}


def is_bool(value):
    return isinstance(value, bool)


CHECKS = {
    "description": lambda value: isinstance(value, str) and len(value) <= 500 and not any(char < " " and char not in "\t\n" for char in value),
    "agent": lambda value: value in CHOICES["agent"],
    "model": lambda value: value is None or isinstance(value, str) and MODEL.fullmatch(value),
    "effort": lambda value: value is None or isinstance(value, str) and EFFORT.fullmatch(value),
    "permission": lambda value: value in CHOICES["permission"],
    "active": is_bool,
    "schedules": {"look_around": is_bool, "every_hours": lambda value: type(value) is int and value in (4, 6, 8, 12), "memory": is_bool},
    "notifications": dict.fromkeys(DEFAULTS["notifications"], is_bool),
    "language": lambda value: isinstance(value, str) and LANGUAGE.fullmatch(value),
}
# Of a file the sidebar reads too; Herdr refuses larger ones.
MOST_BYTES = 2 ** 20


def read_object(path, problem="bad_file", most=None):
    """The JSON object in a file, None when there is no file."""
    try:
        text = path.read_bytes()
        if most and len(text) > most:
            raise RoutineError(problem, f"{path.name}: {len(text)} bytes")
        data = json.loads(text.decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise RoutineError(problem, f"{path.name}: {error}") from error
    if not isinstance(data, dict):
        raise RoutineError(problem, path.name)
    return data


def write_object(path, data):
    write_atomic(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def folder(store, bot):
    """The bot's folder. A deleted bot's is still there, without its bot.json."""
    if not ID.match(bot) or not (store.bot_dir / bot / "bot.json").exists():
        raise RoutineError("not_found", bot)
    return store.bot_dir / bot


def check(data):
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or any(char < " " for char in name):
        raise RoutineError("bad_name")
    check_fields(data, CHECKS)


def check_fields(data, checks, above=""):
    for key, good in checks.items():
        if isinstance(good, dict) and isinstance(data[key], dict):
            check_fields(data[key], good, f"{above}{key}.")
        elif isinstance(good, dict) or not good(data[key]):
            raise RoutineError("bad_field", above + key)


def known(data, checks, above=""):
    """Refuses what isn't a setting, so that a typing error isn't lost."""
    for key, value in data.items():
        if key not in checks:
            raise RoutineError("bad_field", above + key)
        if isinstance(checks[key], dict) and isinstance(value, dict):
            known(value, checks[key], f"{above}{key}.")


def merged(old, new):
    """The old settings with these changes; what neither knows about each other stays."""
    both = lambda key: isinstance(old.get(key), dict) and isinstance(new[key], dict)
    return {**old, **{key: merged(old[key], new[key]) if both(key) else new[key] for key in new}}


def argv(bot):
    """Starts the bot's agent with its settings, for a chat or, with a task after it, a job."""
    codex, ask = bot["agent"] == "codex", bot["permission"] == "ask"
    made = list(CHAT[bot["agent"], bot["permission"]])
    if bot["model"]:
        made += ["--model", bot["model"]]
    if bot["effort"]:
        made += ["-c", f'model_reasoning_effort="{bot["effort"]}"'] if codex else ["--effort", bot["effort"]]
    return made + (["--allowedTools", ",".join(COMMANDS)] if ask and not codex else [])


def wants(bot, kind):
    """Whether the person wants to be told about this kind."""
    return bot["notifications"][kind] and not bot["notifications"]["mute"]


def get(store, bot):
    home = folder(store, bot)
    data = merged(DEFAULTS, read_object(home / "bot.json") or {})
    try:
        check(data)
    except RoutineError as error:
        raise RoutineError("bad_file", f"bot.json: {error}") from error
    settings = {key: {k: data[key][k] for k in DEFAULTS[key]} if isinstance(DEFAULTS[key], dict) else data[key] for key in DEFAULTS}
    return {"id": bot, "name": data["name"], **settings, "folder": str(home), "argv": argv(data)}


def at_work(store, bot):
    """The bot, if it may start something."""
    found = get(store, bot)
    if not found["active"]:
        raise RoutineError("bot_inactive", found["name"])
    return found


def every(store):
    """Every bot; one that can't be read comes back with its error."""
    found = []
    for path in sorted(store.bot_dir.glob("[!.]*/bot.json")):
        home = path.parent
        try:
            if not ID.match(home.name):
                raise RoutineError("bad_id", home.name)
            found.append(get(store, home.name))
        except RoutineError as error:
            found.append({"id": home.name, "folder": str(home), "error": error.code, "detail": error.detail})
    return found


def template(file, language):
    if not LANGUAGE.fullmatch(language or "") or not (TEMPLATES / language / file).exists():
        language = "en"
    return (TEMPLATES / language / file).read_text(encoding="utf-8")


def filled(text, **facts):
    """The text with {name} and the like put in, all at once: what is put in isn't looked at again."""
    return re.sub(r"\{(" + "|".join(facts) + r")\}", lambda found: facts[found.group(1)], text)


def save(store, data, bot=None, language=None):
    """Fields left out stay as they are; a new bot gets the templates for them.

    The two texts of a bot that is there are only written by the screen, which knows what they said.
    """
    for key in TEXTS:
        if key in data and (bot is not None or not isinstance(data[key], str)):
            raise RoutineError("bad_field", key)
    known(data, {**CHECKS, "name": None, **TEXTS})
    given = {key: value for key, value in data.items() if key not in TEXTS}
    if isinstance(given.get("description"), str):
        given["description"] = given["description"].replace("\r\n", "\n").replace("\r", "\n")
    if LANGUAGE.fullmatch(language or ""):
        given.setdefault("language", language)
    old = DEFAULTS if bot is None else read_object(folder(store, bot) / "bot.json")
    before = merged(DEFAULTS, old)
    changes = lambda key: key in given and given[key] != before[key]
    # What one agent or model knows, another may not.
    for key in ("model", "effort") if changes("agent") else ("effort",) if changes("model") else ():
        if before[key] is not None:
            given.setdefault(key, None)
    facts = merged(old, given)
    check(merged(DEFAULTS, facts))
    facts["name"] = facts["name"].strip()
    if bot is not None:
        write_object(store.bot_dir / bot / "bot.json", facts)
        if "notifications" in given:
            _hush(store, get(store, bot))
        return bot
    bot = f"b-{secrets.token_hex(4)}"
    # Made out of sight and then renamed, so nobody sees half a bot.
    made = store.bot_dir / f".new-{bot}"
    try:
        for name, text in FIXED.items():
            write_atomic(made / name, text)
        for key, name in TEXTS.items():
            text = data.get(key)
            if text is None:
                about = facts["description"].strip()
                text = template(name, facts["language"])
                text = filled(text if about else text.replace("{description}\n\n", ""), id=bot, name=facts["name"], description=about)
            write_atomic(made / name, text)
        write_object(made / "bot.json", facts)
        made.rename(store.bot_dir / bot)
    except BaseException:
        shutil.rmtree(made, ignore_errors=True)
        raise
    return bot


def _hush(store, bot):
    """What isn't wanted now is not told later either."""
    for run in store.runs():
        if run.get("bot") == bot["id"] and "notice" in run and not wants(bot, run["notice"]["type"]):
            store.mark(run, "claimed_at", time.time())


def delete(store, bot):
    """Takes it off the list. What the person and the bot wrote stays in its folder."""
    home = folder(store, bot)
    for routine in store.routines():
        if routine.get("target") == f"bot:{bot}":
            raise RoutineError("bot_in_use", routine["name"])
    # A routine that is on may have been given another target since.
    of = lambda run: run.get("bot") == bot or run.get("setup", {}).get("target") == f"bot:{bot}"
    begun = lambda run: (run["routine"], run["state"]) != (BOT, "queued")  # Such a job doesn't start any more.
    if any(of(run) and begun(run) and (run["state"] in OPEN or run.get("closing")) for run in store.runs()):
        raise RoutineError("still_running")
    (home / "bot.json").rename(home / "bot.deleted.json")


def introduction(store, bot):
    """Goes before a bot's task when it starts in a folder that isn't its own."""
    home = folder(store, bot)
    return (
        f"Before anything else, read {home}/SOUL.md and {home}/MEMORY.md in full. They say who you are and what you remember."
        f" What you want to remember goes into that MEMORY.md.\n\n"
    )


def owner(store, space):
    """The bot whose space this is, also one that is deleted or broken. Only the folder it was made in says so."""
    made = Path(space["made"] or "/")
    return made.name if made.parent == store.bot_dir and ID.match(made.name) else None


def space(store, spaces, bot):
    """The bot's space, or None. With several, nobody can say which one is meant."""
    found = [s for s in spaces if owner(store, s) == bot and (store.bot_dir / bot / "bot.json").exists()]
    if len(found) > 1:
        raise RoutineError("ambiguous", ids(found))
    return found[0] if found else None


def ids(items):
    return ", ".join(item["id"] for item in items)


def pick(items, text, missing):
    """The space or folder with this id, else the only one with exactly this name."""
    found = [item for item in items if item["id"] == text] or [item for item in items if item["name"] == text]
    if not found:
        raise RoutineError(missing, text)
    if len(found) > 1:
        raise RoutineError("ambiguous", ids(found))
    return found[0]


def work_folders(store):
    """What spaces.json says: {space id: {"name", "named", "made", "folder"}}."""
    data = read_object(store.home / "spaces.json", "spaces_error") or {}
    types = {"name": str, "named": bool, "made": str, "folder": str, "cleared": int}  # Those of an older version have fewer.
    if not all(isinstance(entry, dict) and all(isinstance(entry[key], types[key]) for key in types if key in entry) for entry in data.values()):
        raise RoutineError("spaces_error", "spaces.json")
    return data


def work_folder(data, spaces, space):
    """Where tasks for this space run, or "" when that isn't known for sure."""
    entry = data.get(space["id"])
    if entry is None and space["named"]:
        # The space was made anew: the name has to be the person's, and the only one on both sides.
        known = {s["id"] for s in spaces}
        same = [s for s in spaces if s["named"] and s["name"] == space["name"]]
        left = [e for key, e in data.items() if key not in known and e.get("named") is True and e.get("name") == space["name"]]
        entry = left[0] if len(same) == len(left) == 1 and left[0].get("made") == space["made"] else None
    folder = (entry or {}).get("folder")
    try:
        return str(folder_path(folder)) if isinstance(folder, str) and folder else ""
    except RoutineError:
        return ""


def clearings(data, space_id):
    """How often the space's folder has been cleared. What was accepted before the last time has no folder any more, even if there is one again."""
    return (data.get(space_id) or {}).get("cleared", 0)


def cleared(data, space_id, since):
    """Whether it was, since that count."""
    return (data.get(space_id) or {}).get("folder") == "" or clearings(data, space_id) != since


def set_work_folder(store, spaces, text, path):
    space = pick(spaces, text, "target_missing")
    if owner(store, space):
        raise RoutineError("bot_target", space["name"])
    data, folder = work_folders(store), ""
    if path.strip():
        folder = folder_path(path)
        if not folder.is_dir():
            raise RoutineError("folder_missing", str(folder))
    # An empty folder is kept too: it says that none is wanted, whatever an older entry says.
    data[space["id"]] = {
        **data.get(space["id"], {}), "name": space["name"], "named": space["named"], "made": space["made"], "folder": str(folder),
        "cleared": clearings(data, space["id"]) + (not folder),
    }
    write_object(store.home / "spaces.json", data)
    return space["id"]


def sidebar(store, spaces):
    """The sidebar's folders with their open spaces. Bots are in none."""
    data = read_object(store.folder_file, "folders_error", MOST_BYTES)
    if data is None:
        return []
    listed, of = data.get("list"), data.get("of")
    keys = [f.get("id") if isinstance(f, dict) else None for f in listed] if isinstance(listed, list) else [None]
    if not all(isinstance(key, str) and key for key in keys) or len(set(keys)) < len(keys):
        raise RoutineError("folders_error", "list")
    if not isinstance(of, dict) or not all(isinstance(key, str) for key in of.values()):
        raise RoutineError("folders_error", "of")
    return [
        {
            "id": f["id"], "name": str(f.get("name") or ""), "color": f.get("color"),
            "spaces": [s["id"] for s in spaces if of.get(s["id"]) == f["id"] and not owner(store, s)],
        }
        for f in listed
    ]


def overview(store, spaces):
    """The spaces and folders as the screens show them, and what couldn't be read."""
    folders, data, problems = [], {}, {"folders_error": None, "spaces_error": None}
    try:
        folders = sidebar(store, spaces)
    except RoutineError as error:
        problems["folders_error"] = error.detail
    try:
        data = work_folders(store)
    except RoutineError as error:
        problems["spaces_error"] = error.detail
    inside = {space: f["id"] for f in folders for space in f["spaces"]}
    shown = [
        {
            **{key: s[key] for key in ("id", "name", "made", "current_folder", "folder")},
            "work_folder": work_folder(data, spaces, s), "bot": owner(store, s), "folder_id": inside.get(s["id"]),
        }
        for s in spaces
    ]
    return {"spaces": shown, "folders": folders, **problems}
