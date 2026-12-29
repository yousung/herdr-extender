"""Starts routines and follows their runs."""

import os
import pwd
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from . import bots, cron
from .core import CoreError, cwd, status
from .store import ACTIVE, OPEN, RoutineError, folder_path, write_atomic

# Nothing started.
PASSED = ("skipped", "precheck_skipped", "missed")
# A reused window keeps the settings it was opened with, so these have to be the same.
SETUP = ("target", "folder", "agent", "permission", "allow", "args")
# An agent can report done and go on at once (a queued message, a hook).
SETTLE_SECONDS = 15
# Only a tick may look after a task, and one comes every minute. The question itself is checked in full.
TRUST_SECONDS = 120
CHAT_TRUST_SECONDS = 20
MAX_GAP_SECONDS = 120
MISSED_LOOKBACK = timedelta(days=7)
KEEP_RUNS = 100
# Whoever asked for a run still has to be told how it went, so it is kept for so long whatever comes after it.
KEEP_SECONDS = 3600
PRECHECK_SECONDS = 60
# What each agent calls itself in what it reports.
APPS = {"claude": "claude-code", "codex": "codex"}
# Claude's question whether it may work in a folder. Spaces and line breaks don't count, as a narrow window breaks lines anywhere.
QUESTION = "Trust this folder? {} Files here can run code without asking. Learn more {} enter to confirm · esc to cancel"
ANSWERS = {"no": "❯ No, exit Yes, I trust this folder", "yes": "No, exit ❯ Yes, I trust this folder"}

# What Claude proposes to ask next looks like a draft. Nobody asks anything where a run is on, and its window has to close.
NO_SUGGESTIONS = ("--settings", '{"promptSuggestionEnabled":false}')
# What Codex shows in an empty input line.
PLACEHOLDERS = ("Ask Codex to do anything", "Ask a follow-up question")


class InUse(Exception):
    """The person is using a run's window, or may be."""


def unwritten(agent, screen, cols):
    """Whether the agent's input line is on this screen and surely empty, so that no draft is lost with the window.

    A low window shows only a part of a long draft, and that can begin with empty lines or have nothing below it.
    """
    # herdr-core's own word about what it could read comes last.
    text = "\n".join(line.rstrip() for line in re.sub(r"\n\[hc\] .*\s*\Z", "", screen).splitlines()).rstrip()
    if agent == "codex":
        line, _, below = f"\n{text}".rpartition("\n›")[2].partition("\n\n")
        shown = " ".join(line.split())
        # A narrow window cuts it at its edge.
        cut = cols and len(line) >= cols - 3 and "\n" not in line and shown
        # Its status line comes below, and nothing else.
        return any(shown == whole or cut and whole.startswith(shown) for whole in PLACEHOLDERS) and bool(below) and "\n\n" not in f"\n{below}"
    # The last two rules have only the mark between them. The lower one says so when there is more of a draft, and only the footer comes below.
    return bool(re.search(r"^───.*\n❯\n─+(\n|\n  .*)*\Z", text, re.MULTILINE))


def command(routine):
    extra = shlex.split(routine["args"])
    full = routine["permission"] == "full"
    if routine["agent"] == "codex":
        mode = ["--dangerously-bypass-approvals-and-sandbox"] if full else ["--sandbox", "workspace-write", "--ask-for-approval", "on-request"]
        # Codex's shared daemon would run its commands outside this terminal.
        return ["codex", "--no-daemon", *mode, *extra, "--", routine["prompt"]]
    mode = ["--dangerously-skip-permissions"] if full else ["--permission-mode", "manual"]
    allow = ["--allowedTools", ",".join(routine["allow"])] if routine["allow"] and not full else []
    return ["claude", *NO_SUGGESTIONS, *mode, *extra, *allow, "--", routine["prompt"]]


class Runner:
    def __init__(self, store, core, clock=time.time, sleep=time.sleep):
        self.store = store
        self.core = core
        self.clock = clock
        self.sleep = sleep

    def _write(self, run):
        self.store.write_run(run)

    def _record(self, routine, trigger, state, task=None, **facts):
        now = self.clock()
        run = {
            "id": self.store.new_run(routine["id"], now),
            "routine": routine["id"],
            "name": routine["name"],
            "trigger": trigger,
            "state": state,
            "reason": None,
            "detail": "",
            "terminal": None,
            "started": now,
            "ended": None if state in OPEN else now,
            "seen": now,
            "worked": 0,
            "turn": 0,
            **facts,
        }
        if task is not None:
            write_atomic(self.store.output_path(run["routine"], run["id"]).with_name("task.md"), task)
        self._write(run)
        self._prune(routine["id"])
        return run

    def _prune(self, routine):
        runs = [run for run in self.store.runs(routine) if not self._open(run)]  # What is on doesn't count.
        # Apart, so a check that says no every minute doesn't push out what really ran, nor one bot's jobs another's.
        kept = Counter()
        for run in runs:
            kind = (run["state"] in PASSED, run.get("job") and (run["bot"], run["job"]))
            kept[kind] += 1
            if kept[kind] > KEEP_RUNS and self.clock() - run["ended"] >= KEEP_SECONDS:
                shutil.rmtree(self.store.run_dir / routine / run["id"], ignore_errors=True)

    def precheck(self, routine):
        """None when the run may go on, else what the check said."""
        if not routine["precheck"].strip():
            return None
        # cron sets SHELL to /bin/sh; the person's own shell has their PATH.
        shell = pwd.getpwuid(os.getuid()).pw_shell or "/bin/sh"
        with subprocess.Popen(
            [shell, "-lc", routine["precheck"]], cwd=folder_path(routine["folder"]), start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
        ) as process:
            try:
                out, err = process.communicate(timeout=PRECHECK_SECONDS)
            except subprocess.TimeoutExpired as error:
                os.killpg(process.pid, signal.SIGKILL)  # The shell and all it started.
                return str(error)[-500:]
        return None if process.returncode == 0 else ((err or out).strip()[-500:] or f"exit {process.returncode}")

    def start(self, routine_id, trigger="manual"):
        """The new run, or None when the routine was paused in the meantime."""
        self.store.check_removing()
        routine = self.store.get(routine_id)
        run = None
        while run is None:
            try:
                run, routine = self._attempt(routine, trigger)
            except RoutineError:  # Deleted, or its file broke.
                raise
            except Exception as error:  # Under cron nobody would see it.
                return self._record(routine, trigger, "failed", reason="start_failed", detail=str(error))
            if trigger == "schedule" and not routine["enabled"]:
                return None
        self.answer(routine_id)
        return run

    def _attempt(self, routine, trigger):
        """(run, routine as it is now); no run when it changed during the precheck."""
        routine_id = routine["id"]
        folder = folder_path(routine["folder"])
        missing = not folder.is_dir()
        refused = self.precheck(routine) if trigger == "schedule" and not missing else None
        with self.store.routine_lock(routine_id):
            now = self.store.get(routine_id)
            if (trigger == "schedule" and not now["enabled"]) or any(now[key] != routine[key] for key in ("folder", "precheck")):
                return None, now
            if self._follow_all(routine_id):
                return self._record(now, trigger, "skipped", reason="still_running"), now
            if missing:
                return self._record(now, trigger, "failed", reason="folder_missing", detail=str(folder)), now
            if refused is not None:
                return self._record(now, trigger, "precheck_skipped", detail=refused), now
            self.store.check_removing()
            return self._start(now, trigger, folder), now

    def answer(self, *routines):
        """Follows the routines' runs as long as Claude may ask whether it may work in their folder."""
        for _ in range(CHAT_TRUST_SECONDS):
            asked = [r for r in routines if any(run["state"] in ACTIVE and run.get("trust") for run in self.store.runs(r))]
            if not asked:
                return
            self.sleep(1)
            for routine in asked:
                with self.store.routine_lock(routine):
                    self._follow_all(routine)

    @staticmethod
    def _asks_trust(facts, real):
        """Whether this is Claude's first question: may it work in this folder?"""
        said = facts.get("status") or {}
        asks = [said.get(key) for key in ("app", "state", "kind", "msg")] == [APPS["claude"], "blocked", "permission", "trust this folder"]
        return asks and facts.get("state") == "live" and not facts.get("turn") and os.path.realpath(cwd(facts)) == real

    def _picked(self, terminal, look):
        """The answer that is picked in that question, if the screen shows nothing but it and look() has the facts for it afterwards."""
        screen, facts = "".join(self.core.read(terminal, 0).split()), look()
        for folder in {cwd(facts), os.path.realpath(cwd(facts))} if facts else ():
            for answer, lines in ANSWERS.items():
                if screen.endswith("".join(QUESTION.format(folder, lines).split())):
                    return answer
        return None

    def _trust(self, terminal, look, state, save):
        """Goes on answering that question, and says whether it's answered now.

        Moves to "Yes" once, and presses Enter only when it sees that picked: keys can get lost while Claude is
        starting, and Enter alone would say no. Each is noted first, so that none is ever pressed twice.
        """
        picked = self._picked(terminal, look)
        if picked == "no" and not state.get("trust_moved"):
            state["trust_moved"] = True
            save()
            self.core.keys(terminal, "down")
            picked = self._picked(terminal, look)
        if picked != "yes" or not state.get("trust_moved"):  # When the person has moved it, it's theirs.
            return False
        state["trust"] = None
        save()
        self.core.keys(terminal, "enter")
        return True

    def trust_chat(self, terminal):
        """Answers that question in a bot's new chat, and says whether it did.

        The folder is the bot's own, which we made, and with full access it asks about nothing else.
        """
        def look():
            """The facts of the chat, or None when it isn't one that just started."""
            facts = self.core.get(terminal) or {}
            real = Path(os.path.realpath(cwd(facts) or "/"))
            late = self.clock() > (facts.get("created_ms") or 0) / 1000 + CHAT_TRUST_SECONDS
            if facts.get("state") != "live" or late or "herdr-extender.routine" in (facts.get("labels") or {}):
                return None
            if real.parent != Path(os.path.realpath(self.store.bot_dir)):
                return None
            bot = bots.get(self.store, real.name)
            if (bot["agent"], bot["permission"]) != ("claude", "full"):
                return None
            return facts if not status(facts) or self._asks_trust(facts, str(real)) else None  # Else it is past that.

        state = {}
        for _ in range(CHAT_TRUST_SECONDS):
            facts = look()
            if not facts:
                return False
            if status(facts) and self._trust(terminal, look, state, lambda: None):
                return True
            self.sleep(1)
        return False

    def _answer_trust(self, run, facts):
        """Answers Claude's one question full access leaves: whether it may work in this folder.

        The person chose the folder for a routine that never asks, so that is their answer. Anything
        else it asks, and anything a window asks that didn't start just now, is for them. Says whether
        the question is there and this sees to it.
        """
        real = run.get("real") or run.get("setup", {}).get("real")
        asked = lambda facts: self.clock() <= run["trust"] and self._asks_trust(facts, real) and self._surely_ours(run, facts)
        if not run.get("trust"):
            return False
        if not asked(facts):
            if status(facts) or self.clock() > run["trust"]:
                run["trust"] = None
            return False

        def look():
            facts = self.core.get(run["terminal"])
            return facts if facts and asked(facts) else None

        self._trust(run["terminal"], look, run, lambda: self._write(run))
        return True

    def delete(self, routine_id):
        if not self.store.has(routine_id):
            raise RoutineError("not_found", routine_id)
        with self.store.routine_lock(routine_id):
            if self._follow_all(routine_id):
                raise RoutineError("still_running")
            with self.store.lock():
                self.store.delete(routine_id)

    def _start(self, routine, trigger, folder):
        kind, _, target = routine["target"].partition(":")
        try:
            # A label with an unknown space would make the app open a new one.
            spaces = self.core.spaces()
            space = bots.space(self.store, spaces, target) if kind == "bot" else next((s for s in spaces if s["id"] == target), None)
            if not space:
                return self._record(routine, trigger, "failed", reason="target_missing", detail=target)
            if kind == "bot":
                bots.get(self.store, target)  # Nothing runs for a broken one.
            # Where it really runs too: a bot's space can be a new one, a link can point elsewhere.
            setup = {**{key: routine[key] for key in SETUP}, "space": space["id"], "real": os.path.realpath(folder)}
            if kind == "bot" and folder.resolve() != bots.folder(self.store, target).resolve():
                routine = {**routine, "prompt": bots.introduction(self.store, target) + routine["prompt"]}
            if routine["session"] == "reuse":
                run = self._reuse(routine, trigger, setup)
                if run:
                    return run
            labels = {"herdr.space": space["id"], "herdr.tab": "tb" + secrets.token_hex(16), "herdr-extender.routine": routine["id"]}
            made = self.core.run(command(routine), str(folder), labels)
        except CoreError as error:
            return self._record(routine, trigger, "failed", reason="start_failed", detail=str(error))
        except RoutineError as error:  # Several spaces are the bot's, or its file is broken.
            return self._record(routine, trigger, "failed", reason=error.code, detail=error.detail)
        trust = self.clock() + TRUST_SECONDS if routine["agent"] == "claude" and routine["permission"] == "full" else None
        return self._record(
            routine, trigger, "running", terminal=made["address"], created_ms=made["created_ms"], tab=labels["herdr.tab"], setup=setup, trust=trust,
        )

    def _reuse(self, routine, trigger, setup):
        """The run in the last one's window, or None when that window won't do."""
        last = next((run for run in self.store.runs(routine["id"]) if run["terminal"]), None)
        facts = self.core.get(last["terminal"]) if last and last.get("setup") == setup else None
        if not facts or facts.get("state") != "live" or not self._surely_ours(last, facts):
            return None
        turn, last_turn = facts.get("turn") or 0, last.get("last_turn") or 0
        if os.path.realpath(cwd(facts)) != setup["real"]:
            return None
        window = {"terminal": last["terminal"], "setup": setup, "tab": last["tab"], "created_ms": last["created_ms"], "last_turn": last_turn}
        busy = {"reason": "window_busy", **window}
        state = (facts.get("status") or {}).get("state")
        if state in ("working", "blocked"):
            # The last run is over, so this is the person's own work there.
            return self._record(routine, trigger, "skipped", **busy)
        if state not in ("done", "idle"):
            return None
        try:
            # herdr-core can be told to send only if it's idle, not if it's done, which is what an agent says after a turn.
            self.core.send(last["terminal"], routine["prompt"], "idle" if state == "idle" else None)
        except CoreError as error:
            if error.kind not in ("status_mismatch", "blocked"):
                raise
            return self._record(routine, trigger, "skipped", **busy)
        return self._record(routine, trigger, "running", turn=turn, **window)

    def reconcile(self):
        """Brings the runs up to date. One process at a time: another one is as good."""
        with self.store.lock(self.store.home / ".reconcile", wait=False) as mine:
            for routine in sorted({run["routine"] for run in self.store.runs() if self._open(run)}) if mine else ():
                with self.store.routine_lock(routine, wait=False) as free:
                    if free:
                        self._follow_all(routine)

    @staticmethod
    def _open(run):
        return run["state"] in OPEN or run.get("closing")

    def _ours(self, run, facts):
        """Whether it's still the run's terminal, wherever the person has put it."""
        # Addresses are reused after a core reset, so the label has to agree.
        return run.get("created_ms") in (None, facts.get("created_ms")) and (facts.get("labels") or {}).get("herdr-extender.routine") == run["routine"]

    def _labels(self, run):
        """What its window was opened with. The tab is random, so no other window has them all."""
        return {"herdr.space": run.get("setup", {}).get("space"), "herdr.tab": run.get("tab"), "herdr-extender.routine": run["routine"]}

    def _labelled(self, run, facts):
        labels = facts.get("labels") or {}
        return all(value and labels.get(key) == value for key, value in self._labels(run).items())

    @staticmethod
    def _agent(run, facts):
        """Whether what runs there is the run's own agent; None when nobody can say."""
        if (facts.get("turn") or 0) < max(run["turn"], run.get("last_turn") or 0):  # A new program counts from 0.
            return False
        said, agent = facts.get("status"), run.get("agent") or run.get("setup", {}).get("agent")
        ours = run["app"] if "app" in run else APPS.get(agent)
        # herdr-core has named the agent beside its word too, but not always.
        if run.get("owned", True) and facts.get("agent") not in (None, agent, ours):
            return False
        if not said:  # As before it says its first word, and after its end.
            return True if facts.get("state") != "live" or not facts.get("reported") else None
        return said["app"] == ours if said.get("app") and ours else facts.get("agent") is not None or None

    def _surely_ours(self, run, facts):
        """Whether it's the very window the run opened, still where it opened it and with its agent.

        Nothing is typed, interrupted or closed in any other: when in doubt it's the person's.
        """
        same = run.get("created_ms") is not None and run["created_ms"] == facts.get("created_ms")
        return bool(same and run.get("owned", True) and self._labelled(run, facts) and self._agent(run, facts))

    def _rules(self, run):
        """The routine as it is now, for its time limit and whether to close; None once it's gone."""
        try:
            return self.store.get(run["routine"])
        except RoutineError:
            return None

    def _follow_all(self, routine):
        """Whether one of the routine's runs is still on. Needs the routine's lock."""
        for run in self.store.runs(routine):
            if self._late():
                break
            if self._open(run) and run["state"] != "queued":
                try:
                    self._close(run, again=True) if run.get("closing") else self._follow(run)
                except (CoreError, OSError, AttributeError, LookupError, TypeError, ValueError):  # Whatever is odd about one, the others go on.
                    continue
        return any(run["state"] in ACTIVE for run in self.store.runs(routine))

    def _late(self):
        """Whether whoever waits for this has to have an answer now."""
        return False

    def _in_time(self):
        """Before something is done to a window: the run stays as it is until the next look."""
        if self._late():
            raise CoreError("no time left")

    def _close(self, run, again=False):
        facts = self.core.get(run["terminal"])
        # When an earlier try failed, the person may have gone on in it.
        failed = run["state"] == "failed"
        rests = ("done", "idle", "error") if failed else ("done", "idle")
        unused = facts and status(facts) in rests and (facts.get("turn") or 0) == run["last_turn"]
        kept = False
        # Where something went wrong, the window stays once the person has given it a pane.
        wanted = facts and failed and "herdr.space" in (facts.get("labels") or {})
        closes = facts and not wanted and self._surely_ours(run, facts) and (unused or facts.get("state") != "live")
        if closes and again and facts.get("state") == "live" and "herdr.space" in facts["labels"]:
            try:
                closes = self._screen(run, facts, True)
            except InUse:
                closes = False
        if closes:
            self._in_time()
            # An earlier try may have ended the program and no more.
            self.core.close(run["terminal"]) if facts.get("state") == "live" else self.core.remove(run["terminal"])
        else:
            kept = facts and (self._ours(run, facts) or self._labelled(run, facts))
        self._write({**run, "closing": False, "detail": "window_kept" if kept and not failed else run["detail"]})

    def _hidden(self, run):
        """Whether nobody can look into its window, so that it needn't stay after a failure."""
        return False

    def _fail(self, run, facts, reason, detail=""):
        """It ends badly. Without facts nobody can say whose window it is."""
        try:
            saved = self._save_output(run, facts)
        except InUse:
            saved, detail = False, detail or "window_kept"
        except CoreError:
            if reason != "timeout":
                raise
            saved = False  # It has been interrupted, so it ends now; the window stays.
        run["closing"] = bool(saved and facts and self._hidden(run))
        if run["closing"]:
            run["last_turn"] = facts.get("turn") or 0
        self._finish(run, "failed", reason, detail)
        if run["closing"]:
            self._close(run)

    def _finish(self, run, state, reason=None, detail=""):
        run.update(state=state, reason=reason, detail=detail, ended=self.clock())
        self._write(run)

    def _keep(self, run, text):
        """Whether the run's output is saved now."""
        try:
            write_atomic(self.store.output_path(run["routine"], run["id"]), text)
        except OSError:
            return False
        return True

    @staticmethod
    def _seen(facts):
        """What stays the same in a window nobody uses."""
        said = facts.get("status") or {}
        state = "idle" if said.get("state") == "done" else said.get("state")  # So it is once somebody has looked at it.
        return [facts.get(key) for key in ("created_ms", "labels", "agent", "turn", "state")] + [said.get("app"), state]

    def _screen(self, run, facts, closing=False):
        """The text of its window, if any. InUse when the window changed meanwhile, or when it's to be closed and may have a draft in it."""
        try:
            text = self.core.read(run["terminal"]).strip()
        except CoreError:
            self._in_time()  # Cut short, it can be read the next time.
            return ""
        try:
            now = self.core.get(run["terminal"])
        except CoreError:
            self._in_time()
            now = None
        if not now or self._seen(now) != self._seen(facts):
            raise InUse
        if closing and text and not unwritten(run.get("agent") or run.get("setup", {}).get("agent"), text, facts.get("cols")):
            raise InUse
        return text

    def _save_output(self, run, facts, closing=False):
        """Saves its last screen, and says whether there is one now. Without facts the window is the person's."""
        if not facts or not self._agent(run, facts):
            return False
        text = self._screen(run, facts, closing)
        return bool(text) and self._keep(run, "\n".join(line.rstrip() for line in text.splitlines()) + "\n")

    def _question(self, run):
        """What the agent asks the person in its report; only sent tasks have one."""
        return None

    def _follow(self, run):
        now = self.clock()
        facts = self.core.get(run["terminal"])
        if facts is None or not self._ours(run, facts):
            return self._finish(run, "failed", "terminal_lost")
        if run.get("created_ms") is None and self._labelled(run, facts):
            run["created_ms"] = facts.get("created_ms")  # herdr-core doesn't say it when it starts one.
        run["shown"] = "herdr.space" in (facts.get("labels") or {})
        turn = facts.get("turn") or 0
        # Its own work is one turn, and one more after each question somebody saw. What comes after that is the person's.
        own = 1 + max(run["turn"], run.get("waits") or 0, run.get("asked") or 0)
        if turn > own or run.get("quiet_turn") == own and self._agent(run, facts) is False:
            run["last_turn"] = own
            return self._end(run, self._rules(run), None)
        if facts.get("state") != "live":
            return self._fail(run, facts, "agent_exited", str(facts.get("reason") or ""))
        state, message = status(facts), (facts.get("status") or {}).get("msg") or ""
        owned = run.get("owned", True)  # Not when it's the person's own conversation.
        if not owned and not state:  # Its shell goes on without the agent.
            return self._finish(run, "failed", "agent_exited")
        if self._agent(run, facts) is False:  # The person has started another one there.
            return self._finish(run, "failed", "agent_exited", "window_kept" if owned else "")
        if run["state"] != "waiting":
            # A longer gap means the computer slept, not that the agent worked.
            run["worked"] += min(max(0, now - run["seen"]), MAX_GAP_SECONDS)
        run["seen"] = now
        routine = self._rules(run)
        if state == "error":
            return self._fail(run, facts, "agent_error", message)
        if self._answer_trust(run, facts):
            state = None
        if state == "blocked":
            run.update(state="waiting", detail=self._question(run) or message, waits=turn)
            return self._write(run)
        if state in ("done", "idle") and turn > run["turn"]:
            if turn == run.get("asked"):  # The turn that ended in its question, so that still waits.
                run.update(state="waiting", detail=run.get("question", run["detail"]), waits=turn)
                return self._write(run)
            if run.get("quiet_turn") != turn or "quiet" not in run:
                run.update(quiet=now, quiet_turn=turn)
                run.pop("question", None)
                question = self._question(run)
                if question is not None:  # The person may answer before it counts as asked.
                    run.update(question=question, waits=turn)
            since = facts["status_ms"] / 1000 if facts.get("status_ms") else run["quiet"]
            if now - since < SETTLE_SECONDS:
                return self._write(run)
            run["last_turn"] = turn
            return self._end(run, routine, facts)
        run.pop("quiet", None)
        run.update(state="running", detail="")
        if routine and run["worked"] > routine["timeout_minutes"] * 60:
            if turn == own:  # It works after its last turn: that can be the person's.
                run["last_turn"] = own
                return self._end(run, routine, None)
            detail = "still_working" if state == "working" else ""
            if detail and self._surely_ours(run, facts):
                self._in_time()
                try:
                    outcome = self.core.interrupt(run["terminal"])
                    detail = "" if outcome in ("stopped", "exited") else outcome
                except CoreError as error:
                    detail = str(error)
                facts = self._after_interrupt(run, turn)
                if not facts:
                    detail = "window_kept"
            run["last_turn"] = turn
            return self._fail(run, facts, "timeout", detail)
        return self._write(run)

    def _after_interrupt(self, run, turn):
        """The facts of its window, or None when somebody may have taken it over while herdr-core was at it."""
        try:
            facts = self.core.get(run["terminal"]) or {}
        except CoreError:
            return None
        now = facts.get("turn") or 0
        # An agent that stops ends its turn. If it works after that, somebody told it to.
        same = now == turn or now == turn + 1 and status(facts) != "working"
        return facts if same and self._surely_ours(run, facts) else None

    def _end(self, run, routine, facts):
        """The agent has finished its turn. Without facts the person has gone on in the window, so it stays and isn't read."""
        closing = bool(facts and routine and routine["close_when_done"] and routine["session"] == "new")
        try:
            saved = self._save_output(run, facts, closing and run["shown"])
        except InUse:
            return self._end(run, routine, None)
        # Without its output, the window is all there is to look at.
        run["closing"] = closing and saved
        self._finish(run, "done", detail="" if saved else "output_unavailable" if facts else "window_kept")
        if run["closing"]:
            self._close(run)

    def due(self, now=None):
        """Marks this minute as handled and returns the routines to start in it."""
        with self.store.lock():
            self.store.check_removing()
            at = now.timestamp() if now else self.clock()
            now = datetime.fromtimestamp(at).replace(second=0, microsecond=0)
            state = self.store.state()
            last = datetime.fromisoformat(state["tick"]) if state.get("tick") else None
            if state.get("minute") == at // 60:
                return []
            # The clock went back, as when summer time ends. What runs at set hours has
            # run in these already; what runs every hour goes on, as in cron.
            again = bool(last and now <= last < now + timedelta(hours=2))
            self.store.write_state({**state, "tick": (last if again else now).isoformat(), "minute": at // 60})
            due = []
            for routine in self.store.routines():
                if routine.get("error") or not routine["enabled"]:
                    continue
                schedule = cron.parse(routine["schedule"])
                if last:
                    try:
                        self._note_missed(routine, schedule, max(last, now - MISSED_LOOKBACK), now)
                    except OSError:
                        pass  # Only a note; the run itself matters more.
                if schedule.matches(now) and (not again or len(schedule.hours) == 24):
                    due.append(routine["id"])
            if not again:
                try:
                    self._queue_jobs(now)
                except (OSError, ValueError):
                    pass  # The routines go on.
            return due

    def _queue_jobs(self, now):
        """For what the bots do in this minute."""

    def _note_missed(self, routine, schedule, last, now):
        changed = datetime.fromtimestamp((self.store.routine_dir / f"{routine['id']}.md").stat().st_mtime)
        missed, count = None, 0
        found = schedule.next_after(max(last, changed))
        while found and found < now:
            missed, count = found, count + 1
            found = schedule.next_after(found)
        if missed:
            self._record(routine, "schedule", "missed", started=missed.timestamp(), detail=str(count))
