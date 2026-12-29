"""Routines and runs as files under the data folder."""

import fcntl
import json
import os
import re
import secrets
import shlex
import shutil
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import cron

DEFAULTS = {
    "name": "",
    "enabled": True,
    "schedule": "0 9 * * *",
    "target": "",
    "folder": "",
    "agent": "claude",
    "permission": "full",
    "allow": [],
    "args": "",
    "session": "new",
    "precheck": "",
    "timeout_minutes": 60,
    "close_when_done": True,
}
CHOICES = {"agent": ("claude", "codex"), "permission": ("ask", "full"), "session": ("new", "reuse")}
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
RUN = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$")
# Stands where a routine's id does in the runs of sent tasks; no routine can have it.
SENT = "_sent"
# And this in the runs a bot's schedules start.
BOT = "_bot"
# States a run is still on in.
ACTIVE = ("running", "waiting")
OPEN = ("queued", *ACTIVE)
OVER = ("done", "failed", "skipped", "precheck_skipped", "missed")
STATES = {SENT: (*OPEN, "done", "failed"), BOT: (*OPEN, *OVER)}  # A routine's are all of these but queued.
# Why a bot's run has something to tell, the most important first.
KINDS = ("permission", "failed", "done")
# Whoever is removing herdr-extender is gone when it takes longer than this.
REMOVING_SECONDS = 600


# What a run has to say, and of what type. Every version has written these.
NUMBER, TEXT, NONE = (int, float), (str,), (type(None),)
FIELDS = {
    "id": TEXT, "routine": TEXT, "name": TEXT, "state": TEXT, "reason": TEXT + NONE, "detail": TEXT, "terminal": TEXT + NONE,
    "seen": NUMBER, "worked": NUMBER, "turn": NUMBER,
}
TASK_FIELDS = {
    "queued_at": NUMBER, "timeout_minutes": NUMBER, "agent": TEXT, "owned": (bool,), "phase": TEXT + NONE, "output_source": TEXT + NONE,
}
SENT_FIELDS = {**TASK_FIELDS, "seq": NUMBER, "space": TEXT, "space_name": TEXT, "made": TEXT}
BOT_FIELDS = {**TASK_FIELDS, "bot": TEXT, "bot_name": TEXT, "job": TEXT, "outcome": TEXT + NONE}
# Not every run has these.
MORE_FIELDS = {
    "started": NUMBER + NONE, "ended": NUMBER + NONE, "claimed_at": NUMBER, "sent_at": NUMBER + NONE, "created_ms": NUMBER + NONE, "last_turn": NUMBER,
    "asked": NUMBER, "quiet": NUMBER, "quiet_turn": NUMBER, "missing": NUMBER, "looked_at": NUMBER + NONE, "trust": NUMBER + NONE + (bool,),
    "closing": (bool,), "bot": TEXT + NONE, "tab": TEXT, "folder": TEXT, "real": TEXT, "setup": (dict,),
    "before": TEXT + NONE, "tasks": TEXT, "slot": TEXT, "notice": (dict,), "shown": (bool,),
    "app": TEXT + NONE, "cleared": NUMBER, "question": TEXT, "trust_moved": (bool,),
    "waits": NUMBER, "told": (dict, list),
}
NOTICE_FIELDS = {"type": TEXT, "created_at": NUMBER, "suppressed": (bool,)}


class RoutineError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def folder_path(text):
    """The folder a person wrote. Must not depend on where the command runs."""
    try:
        path = Path(text.strip()).expanduser()
    except RuntimeError:  # ~someone who isn't here
        path = Path()
    if not path.is_absolute() or any(char < " " for char in str(path)):
        raise RoutineError("bad_field", "folder")
    return path


def validate(data):
    for key, default in DEFAULTS.items():
        value = data[key]
        if type(value) is not type(default):
            raise RoutineError("bad_field", key)
        if key in CHOICES and value not in CHOICES[key]:
            raise RoutineError("bad_field", key)
    if not data["name"].strip():
        raise RoutineError("bad_field", "name")
    if not data["prompt"].strip():
        raise RoutineError("bad_field", "prompt")
    if not data["target"].startswith(("space:", "bot:")) or data["target"].endswith(":"):
        raise RoutineError("bad_field", "target")
    folder_path(data["folder"])
    try:
        shlex.split(data["args"])
    except ValueError:
        raise RoutineError("bad_field", "args") from None
    if data["timeout_minutes"] < 1:
        raise RoutineError("bad_field", "timeout_minutes")
    if not all(isinstance(tool, str) for tool in data["allow"]):
        raise RoutineError("bad_field", "allow")
    try:
        cron.parse(data["schedule"])
    except ValueError as error:
        raise RoutineError("bad_schedule", str(error)) from error


def decode(text):
    lines = text.split("\n")
    if lines[0].strip() != "---":
        raise RoutineError("bad_file", "missing front matter")
    try:
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        raise RoutineError("bad_file", "front matter is not closed") from None
    data = dict(DEFAULTS)
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, colon, raw = line.partition(":")
        key, raw = key.strip(), raw.strip()
        if not colon:
            raise RoutineError("bad_file", line)
        if key not in DEFAULTS:
            continue
        try:
            data[key] = json.loads(raw)
        except json.JSONDecodeError:
            data[key] = raw
    data["prompt"] = "\n".join(lines[end + 1:]).strip("\n")
    validate(data)
    return data


def encode(data):
    head = [f"{key}: {json.dumps(data[key], ensure_ascii=False)}" for key in DEFAULTS]
    return "\n".join(["---", *head, "---", data["prompt"].strip("\n"), ""])


def patch(text, changes):
    """The file with only these fields changed, so comments and unknown lines stay."""
    lines = text.split("\n")
    end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    head, body = lines[1:end], lines[end + 1:]
    for key, value in changes.items():
        if key == "prompt":
            body = [*value.strip("\n").split("\n"), ""]
            continue
        made = f"{key}: {json.dumps(value, ensure_ascii=False)}"
        at = [i for i, line in enumerate(head) if line.partition(":")[0].strip() == key]
        if at:
            head[at[-1]] = made  # The last one counts when a key is there twice.
        else:
            head.append(made)
    return "\n".join(["---", *head, "---", *body])


def write_atomic(path, text, follow=True):
    """Replaces the file by this text, or by these bytes, in one step."""
    path = path.resolve() if follow else path.parent.resolve() / path.name  # A linked file stays a link.
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(text.encode("utf-8") if isinstance(text, str) else text)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def begun(run):
    """When it started; a sent task that hasn't yet counts from when it was accepted."""
    started = run.get("started")
    return run.get("queued_at") if started is None else started


def sound(run):
    """Whether everything that is done with a run can count on what it says."""
    needs = {**FIELDS, **{SENT: SENT_FIELDS, BOT: BOT_FIELDS}.get(run.get("routine"), {})}
    if not all(key in run and type(run[key]) in types for key, types in needs.items()):
        return False
    if not all(type(run[key]) in types for key, types in MORE_FIELDS.items() if key in run):
        return False
    if "notice" in run and not (all(type(run["notice"].get(key)) in types for key, types in NOTICE_FIELDS.items()) and run["notice"]["type"] in KINDS):
        return False
    if run["routine"] == BOT and not ID.match(run["bot"]):  # Its folder is found by it.
        return False
    task, state, phase = run["routine"] in STATES, run["state"], run.get("phase")
    phases = {"queued": (None,), "running": ("starting", "active"), "waiting": ("active",)}.get(state, (None, "starting", "active")) if task else (None,)
    if not RUN.match(run["id"]) or state not in STATES.get(run["routine"], (*ACTIVE, *OVER)) or phase not in phases:
        return False
    more = ["ended"] if state in OVER else []
    if run.get("closing"):
        if state in OPEN:
            return False
        more += ["terminal", "last_turn"]
    elif state in ACTIVE:
        more = ["claimed_at", *(["terminal"] if not run["owned"] else ["tab"] if run["routine"] == SENT else [])] if phase == "starting" else ["terminal"]
    if state in OPEN and run.get("owned"):
        more += ["folder", "real"]
    return begun(run) is not None and all(run.get(key) not in (None, "") for key in more)


class Store:
    def __init__(self, home=None):
        default = os.environ.get("HERDR_EXTENDER_HOME") or "~/.config/herdr-extender"
        self.home = Path(home or default).expanduser()
        self.routine_dir = self.home / "routines"
        self.run_dir = self.home / "runs"
        self.bot_dir = self.home / "bots"
        # Shared with other mods, so not in our own folder.
        self.folder_file = Path("~/.config/herdr-space-folders.json").expanduser()
        self.removing = self.home / "removing"  # There while install.sh takes it all out.
        self.removed_file = self.home / "removed"  # Says something else after every removal.
        self.removed = self._removed()
        self.broken_runs = []  # What the last runs() left out.

    # Never call herdr-core under lock(): one slow answer would hold up every routine.
    @contextmanager
    def lock(self, path=None, wait=True):
        """Yields whether it is ours, which is always so when it waits."""
        path = path or self.home / ".lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
                mine = True
            except BlockingIOError:
                mine = False
            yield mine

    def routine_lock(self, routine, wait=True):
        """For a routine's runs."""
        return self.lock(self.run_dir / routine / ".lock", wait)

    def _path(self, routine):
        if not ID.match(routine):
            raise RoutineError("not_found", routine)
        return self.routine_dir / f"{routine}.md"

    def has(self, routine):
        return self._path(routine).exists()

    def get(self, routine):
        try:
            text = self._path(routine).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise RoutineError("not_found", routine) from None
        except (OSError, UnicodeDecodeError) as error:
            raise RoutineError("bad_file", str(error)) from error
        return {"id": routine, **decode(text)}

    def routines(self):
        """Every routine; a file that can't be read comes back with its error."""
        found = []
        for path in sorted(self.routine_dir.glob("*.md")):
            if not ID.match(path.stem):
                found.append({"id": path.stem, "error": "bad_id", "detail": path.name})
                continue
            try:
                found.append(self.get(path.stem))
            except RoutineError as error:
                found.append({"id": path.stem, "error": error.code, "detail": error.detail})
        return found

    def save(self, data, routine=None):
        base = self.get(routine) if routine and self.has(routine) else None
        given = {k: v for k, v in data.items() if k in DEFAULTS or k == "prompt"}
        merged = {**DEFAULTS, "prompt": "", **(base or {}), **given}
        validate(merged)
        if base:
            path = self._path(routine)
            text = path.read_bytes().decode("utf-8")
            made = patch(text.replace("\r\n", "\n"), {k: v for k, v in given.items() if v != base[k]})
            write_atomic(path, made.replace("\n", "\r\n") if "\r\n" in text else made)
            return routine
        routine = routine or f"r-{secrets.token_hex(4)}"
        write_atomic(self._path(routine), encode(merged))
        return routine

    def set_enabled(self, routine, enabled):
        self.save({"enabled": enabled}, self.get(routine)["id"])

    def delete(self, routine):
        try:
            self._path(routine).unlink()
        except FileNotFoundError:
            raise RoutineError("not_found", routine) from None
        shutil.rmtree(self.run_dir / routine, ignore_errors=True)

    def new_run(self, routine, now):
        """The id of a new run; its folder is there, and nobody else has it."""
        while True:
            run = datetime.fromtimestamp(now).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
            try:
                (self.run_dir / routine / run).mkdir(parents=True)
                return run
            except FileExistsError:
                continue

    def write_run(self, run):
        path = self.run_dir / run["routine"] / run["id"] / "run.json"
        write_atomic(path, json.dumps(run, ensure_ascii=False, indent=1))

    def _read_run(self, path):
        """The run in this file, or None when it isn't one."""
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        # Paths are made from these two, so they have to be those of the file itself.
        ours = isinstance(run, dict) and (run.get("routine"), run.get("id")) == (path.parent.parent.name, path.parent.name)
        return run if ours and sound(run) else None

    def run(self, routine, run):
        return self._read_run(self.run_dir / routine / run / "run.json")

    def runs(self, routine=None):
        """Runs, newest first."""
        found, self.broken_runs = [], []
        for path in self.run_dir.glob(f"{routine or '*'}/*/run.json"):
            run = self._read_run(path)
            if run:
                found.append(run)
            elif path.exists():  # Else it was deleted just now.
                self.broken_runs.append(str(path))
        return sorted(found, key=lambda run: (begun(run), run.get("seq") or 0, run["id"]), reverse=True)

    def unfinished(self):
        """How many runs aren't over, and the files of those nobody can tell it of."""
        on = sum(run["state"] in OPEN or bool(run.get("closing")) for run in self.runs())
        return {"runs": on, "broken": [path for path in self.broken_runs if not self._over(Path(path))]}

    @staticmethod
    def _over(path):
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
            return run["state"] in OVER and run.get("closing", False) is False
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False

    def hold(self):
        """What isn't over. When there is nothing, nothing starts either from now on, until release()."""
        with self.lock():
            left = self.unfinished()
            if left["runs"] or left["broken"]:
                return left
            self.removing.write_text("")
        # A routine looks for that file under its lock and is written down after it started, so wait for those that are under way.
        for home in [path for path in self.run_dir.glob("*") if path.is_dir()]:
            with self.routine_lock(home.name):
                pass
        with self.lock():
            left = self.unfinished()
            if left["runs"] or left["broken"]:
                self.release()
            return left

    def release(self, removed=False):
        """Lets things start again. When it was removed, only what is started after a new install."""
        if removed:
            with self.lock():
                write_atomic(self.removed_file, secrets.token_hex(8))
                self.removing.unlink(missing_ok=True)
        else:
            self.removing.unlink(missing_ok=True)

    def _removed(self):
        try:
            return self.removed_file.read_bytes()
        except FileNotFoundError:
            return b""

    def check_removing(self):
        """Before anything is accepted or started, under the lock that is taken for it."""
        # install.sh takes the command away before that file: what was started before may still be waiting for herdr-core.
        command = os.environ.get("HERDR_EXTENDER_COMMAND")
        if command and not os.path.exists(command) or self._removed() != self.removed:
            raise RoutineError("removing")
        try:
            if time.time() - self.removing.stat().st_mtime < REMOVING_SECONDS:
                raise RoutineError("removing")
        except FileNotFoundError:
            pass

    def notice(self, run):
        """What there is to tell about the run, and whether that is done, or None."""
        if "notice" not in run:
            return None
        marks = self._marks(run).get(str(run["notice"]["created_at"]), {})
        return {**run["notice"], **{key: marks.get(key) for key in ("claimed_at", "read_at")}}

    def mark(self, run, key, now):
        """Notes when it was told or read. Under lock(), and apart from the run, which whoever follows it writes."""
        notice = self.notice(run)
        if notice and notice[key] is None:
            mark = {**{k: notice[k] for k in ("claimed_at", "read_at")}, key: now}
            write_atomic(self._marks_file(run), json.dumps({**self._marks(run), str(notice["created_at"]): mark}))

    def _marks_file(self, run):
        return self.run_dir / run["routine"] / run["id"] / "notice.json"

    def _marks(self, run):
        """What was noted about each notice of the run, by when it came up."""
        try:
            marks = json.loads(self._marks_file(run).read_text(encoding="utf-8"))
            if "at" in marks:  # From when only the last one was kept.
                marks = {str(marks["at"]): marks}
            return {at: mark for at, mark in marks.items() if isinstance(mark, dict)}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def output_path(self, routine, run):
        if routine not in (SENT, BOT):
            self._path(routine)
        if not RUN.match(run):
            raise RoutineError("not_found", run)
        return self.run_dir / routine / run / "output.txt"

    def output(self, routine, run):
        """What a finished run left, or None when nothing was kept."""
        try:
            text = self.output_path(routine, run).read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return None
        except OSError as error:
            raise RoutineError("bad_file", str(error)) from error
        return text if text.strip() else None

    def state(self):
        """What the last tick left: {"tick", "minute"}, each only if it can be read."""
        try:
            state = json.loads((self.home / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(state, dict):
            return {}
        try:
            if datetime.fromisoformat(state["tick"]).tzinfo:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            state.pop("tick", None)
        if type(state.get("minute")) not in NUMBER:
            state.pop("minute", None)
        return state

    def write_state(self, state):
        write_atomic(self.home / "state.json", json.dumps(state))
