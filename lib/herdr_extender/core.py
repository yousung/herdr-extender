"""The parts of herdr-core (hc) routines need."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path


# A call that changes something gets at least this long to answer: cutting it short leaves things half done.
LEAST_SECONDS = 5


class CoreError(Exception):
    def __init__(self, text, kind=None):
        super().__init__(text)
        self.kind = kind  # The core's own word for it; None when it gave no clear answer.


def status(terminal):
    return (terminal.get("status") or {}).get("state")


def cwd(terminal):
    """Where it is now; it may have moved since it started."""
    return (terminal.get("foreground") or {}).get("cwd") or terminal.get("cwd") or ""


def find_hc():
    # cron's PATH has neither ~/.local/bin nor Homebrew.
    return (
        os.environ.get("HERDR_EXTENDER_HC")
        or shutil.which("hc")
        or next(
            (str(p) for p in (Path.home() / ".local/bin/hc", Path("/opt/homebrew/bin/hc"), Path("/usr/local/bin/hc")) if p.exists()),
            "hc",
        )
    )


def tree_terminals(node):
    """The terminals in a tab's tree of rows and columns, in order."""
    terminal = (node.get("content") or {}).get("terminal")
    return [terminal] if terminal else [t for child in node.get("children") or [] for t in tree_terminals(child)]


def filled(text):
    return isinstance(text, str) and bool(text)


def checked(terminal):
    """A terminal's facts, if they are what the rest counts on."""
    parts = [terminal.get(key) for key in ("status", "labels", "foreground")] if isinstance(terminal, dict) else [()]
    if not all(part is None or isinstance(part, dict) for part in parts) or not filled(terminal["address"]):
        raise TypeError("odd facts of a terminal")
    said, folders = terminal.get("status"), [facts.get("cwd") for facts in (terminal, terminal.get("foreground") or {})]
    if said and not filled(said["state"]) or not all(folder is None or isinstance(folder, str) for folder in folders):
        raise TypeError("odd facts of a terminal")
    if not all(type(terminal.get(key)) in (int, float, type(None)) for key in ("turn", "created_ms", "status_ms")):
        raise TypeError("odd facts of a terminal")
    return terminal


class Core:
    def __init__(self, hc=None):
        self.hc = hc or find_hc()
        self.until = None  # On time.monotonic(): when whoever asked wants to be back.

    def _call(self, *args, stdin=None, timeout=60, least=0):
        if self.until is not None:
            timeout = min(timeout, max(self.until - time.monotonic(), least))
            if timeout <= 0:
                raise CoreError("no time left", "not_called")
        try:
            done = subprocess.run([self.hc, *args], input=stdin, capture_output=True, text=True, timeout=timeout)
        except (OSError, ValueError) as error:
            raise CoreError(str(error), "not_called") from error
        except subprocess.TimeoutExpired as error:
            raise CoreError(str(error)) from error
        if done.returncode:
            text = (done.stderr or done.stdout).strip()
            try:
                said = json.loads(text)["error"]
                raise CoreError(str(said["message"])[-500:], said["kind"])
            except (ValueError, KeyError, TypeError):
                raise CoreError(text[-500:]) from None
        return done.stdout

    def _ask(self, method, **params):
        request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        out = self._call("connect", stdin=json.dumps(request) + "\n", timeout=10)
        for line in out.splitlines():
            try:
                reply = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(reply, dict) and reply.get("id") == 1:
                if not isinstance(reply.get("result"), dict):
                    error = reply.get("error")
                    raise CoreError(str(isinstance(error, dict) and error.get("message") or "no result from herdr-core"))
                return reply["result"]
        raise CoreError("no answer from herdr-core")

    def spaces(self):
        """This computer's spaces, from the core, so the app may be closed."""
        try:
            value = self._ask("doc.get", name="herdr-app")["value"]
            spaces = [] if value is None else value["spaces"]  # None: nobody has written it yet.
            texts = [(s["id"], s.get("name") or "", s.get("folder") or "") for s in spaces] if isinstance(spaces, list) else [(None,)]
            if not all(own[0] and all(isinstance(text, str) for text in own) for own in texts):
                raise TypeError("odd list of spaces")
            of = {space["id"]: space for space in spaces}
            if any(of[space["id"]] != space for space in spaces):  # Twice the same is harmless, but two that differ can't both be right.
                raise TypeError("two spaces with one id")
            known = {t["address"]: t for t in self.terminals(finished=True)} if spaces else {}
            return [self._space(space, known) for space in of.values()]
        except (AttributeError, KeyError, TypeError) as error:
            raise CoreError(f"herdr-core's spaces can't be read: {error!r}") from error

    @staticmethod
    def _space(space, known):
        shown = {t: tab.get("id") for tab in space.get("tabs") or [] for t in tree_terminals(tab.get("root") or {})}  # And their tabs.
        first = next((known[t] for t in shown if t in known), {})
        # A space keeps the folder it was made in; people then cd to the one they work in.
        folder = cwd(first) or space.get("folder") or ""
        return {
            "id": space["id"], "name": space.get("name") or Path(folder).name, "named": bool(space.get("name")), "made": space.get("folder") or "",
            "current_folder": (first.get("foreground") or {}).get("cwd"), "folder": folder, "terminals": shown,
        }

    def terminals(self, finished=False):
        """The facts of this computer's terminals; the others' are called machine/t7."""
        try:
            found = self._ask("terminal.list", all=finished)["terminals"]
            if not isinstance(found, list):
                raise TypeError("no list")
            found = [checked(t) for t in found]
        except (KeyError, TypeError) as error:
            raise CoreError(f"herdr-core's terminals can't be read: {error!r}") from error
        return [t for t in found if "/" not in t["address"]]

    def run(self, argv, cwd, labels):
        """The new terminal's facts."""
        flags = [flag for key, value in labels.items() for flag in ("--label", f"{key}={value}")]
        out = self._call("run", "--bg", "--json", "--no-parent", "--no-notify", "--cwd", cwd, *flags, *argv, least=LEAST_SECONDS)
        try:
            made = checked(json.loads(out))
            return {"address": made["address"], "created_ms": made.get("created_ms")}
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise CoreError(f"herdr-core's answer can't be read: {error}") from error

    def get(self, terminal):
        """The terminal's facts, or None once it's gone."""
        try:
            return checked(json.loads(self._call("get", "--json", terminal, timeout=10)))
        except (ValueError, KeyError, TypeError) as error:
            raise CoreError(f"herdr-core's answer can't be read: {error!r}") from error
        except CoreError as error:
            if error.kind == "not_found":
                return None
            raise

    def send(self, terminal, text, only_if=None):
        """Types it and presses Enter. What came of it: turn, and started when it's known."""
        condition = ["--if", only_if] if only_if else []
        out = self._call("send", "--json", *condition, terminal, "--", text, timeout=90, least=LEAST_SECONDS)  # It waits while the person is typing there.
        try:
            said = json.loads(out)
            if type(said["turn"]) is not int:
                raise TypeError("odd turn")
            return {"turn": said["turn"], "started": said.get("started")}
        except (ValueError, KeyError, TypeError) as error:
            raise CoreError(f"herdr-core's answer can't be read: {error}") from error

    def read(self, terminal, lines=400):
        return self._call("read", "--lines", str(lines), terminal, timeout=20)

    def keys(self, terminal, *keys):
        self._call("keys", terminal, *keys, least=LEAST_SECONDS)

    def interrupt(self, terminal):
        """What was seen then: stopped, exited, still_working or unknown."""
        try:
            outcome = json.loads(self._call("interrupt", "--json", terminal, timeout=20, least=LEAST_SECONDS))["outcome"]
        except (ValueError, KeyError, TypeError):
            return "unknown"
        return outcome if filled(outcome) else "unknown"

    def close(self, terminal):
        self._call("kill", terminal, least=LEAST_SECONDS)
        self.remove(terminal)

    def remove(self, terminal):
        """For one whose program has ended."""
        self._call("rm", terminal, least=LEAST_SECONDS)
