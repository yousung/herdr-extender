import os
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from herdr_extender import bots
from herdr_extender.cli import listing
from herdr_extender.core import CoreError
from herdr_extender.runner import KEEP_RUNS, TRUST_SECONDS, Runner, command, unwritten
from herdr_extender.store import DEFAULTS, RoutineError, Store


def dialog(folder, picked="no"):
    """What Claude shows before it works in a folder it doesn't know."""
    no, yes = ("❯", " ") if picked == "no" else (" ", "❯")
    return f"────\n Trust this folder?\n\n {folder}\n\n Files here can run code without asking. Learn more\n\n {no} No, exit\n {yes} Yes, I trust this folder\n\n enter to confirm · esc to cancel\n"


TRUST = {"state": "blocked", "kind": "permission", "msg": "trust this folder"}
ANSWERED = [("t1", ("down",)), ("t1", ("enter",))]


RULE = "─" * 40


def screen(agent, draft=""):
    """The last lines of a real agent's window. A draft goes on in lines two spaces in."""
    if agent == "codex":
        return f"마지막 화면   \n\n› {draft or 'Ask Codex to do anything'}\n\n  GPT-6.3 Astra low · /w · 점검\n  ← for agents · ? for shortcuts      ⚠ 1 warning · f2 to view\n"
    return f"마지막 화면   \n\n{RULE}\n❯\xa0{draft}\n{RULE}\n\n  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"


# As it is kept.
LAST = "\n".join(line.rstrip() for line in screen("claude").splitlines()) + "\n"


class FakeCore:
    def __init__(self):
        self.windows, self.sent, self.closed, self.interrupted, self.pressed = {}, [], [], [], []
        self.down, self.first = False, {"state": "working"}
        self.screen, self.draft, self.reads = None, "", []  # Another screen than an agent's usual one, and what is written in that.
        self.meanwhile = lambda: None  # What happens while it reads.
        self.open = [self.space("sp1", "블로그")]
        self.picked = None  # The answer picked in Claude's question, once asks() was called.

    def asks(self):
        """Every agent starts with the question whether it may work in its folder."""
        self.first, self.picked = TRUST, {}

    def facts(self, address):
        """Those of a window, with the agent's own name if it says anything."""
        window = self.windows[address]
        app = "codex" if window.get("argv", ["claude"])[0] == "codex" else "claude-code"
        return {"address": address, **window, "status": {"app": app, **window["status"]} if window["status"] else window["status"]}

    @staticmethod
    def space(space, name, made="/"):
        return {"id": space, "name": name, "named": True, "made": made, "current_folder": None, "folder": "/", "terminals": {}}

    def spaces(self):
        if self.down:
            raise CoreError("down")
        return self.open

    def terminals(self, finished=False):
        if self.down:
            raise CoreError("down")
        return [self.facts(address) for address, window in self.windows.items() if finished or window["state"] == "live"]

    def run(self, argv, cwd, labels):
        address = next(f"t{n}" for n in range(len(self.windows) + 1, 1000) if f"t{n}" not in self.windows)
        self.windows[address] = {"state": "live", "status": self.first, "status_ms": 0, "turn": 0, "labels": labels, "argv": argv, "cwd": cwd, "created_ms": len(self.windows) + 100}
        return {"address": address, "created_ms": self.windows[address]["created_ms"]}

    def get(self, terminal):
        if self.down:
            raise CoreError("down")
        return self.facts(terminal) if terminal in self.windows else None

    def send(self, terminal, text, only_if=None):
        state = self.windows[terminal]["status"]["state"]
        if only_if and state != only_if:
            raise CoreError("not idle", "status_mismatch")
        self.sent.append((terminal, text))
        return {"turn": self.windows[terminal]["turn"], "started": None}

    def read(self, terminal, lines=400):
        if self.picked is not None and (self.windows[terminal]["status"] or {}).get("state") == "blocked":
            return dialog(self.windows[terminal]["cwd"], self.picked.get(terminal, "no"))
        self.reads.append(terminal)
        text = screen(self.windows[terminal].get("argv", ["claude"])[0], self.draft) if self.screen is None else self.screen
        self.meanwhile()
        return text

    def keys(self, terminal, *keys):
        self.pressed.append((terminal, keys))
        if self.picked is not None and keys == ("down",):
            self.picked[terminal] = "yes"

    def interrupt(self, terminal):
        self.interrupted.append(terminal)
        return "stopped"

    def close(self, terminal):
        self.closed.append(terminal)
        del self.windows[terminal]

    remove = close


class RunnerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.store, self.core, self.now = Store(folder.name), FakeCore(), time.time()
        self.runner = Runner(self.store, self.core, clock=lambda: self.now, sleep=lambda _: None)

    def routine(self, **changes):
        return self.store.save({"name": "점검", "target": "space:sp1", "folder": self.folder, "prompt": "일한다", **changes})

    def status(self, terminal, state, turn=1, msg=""):
        self.core.windows[terminal].update(status={"state": state, "msg": msg}, turn=turn, status_ms=self.now * 1000)

    def step(self, seconds=60):
        self.now += seconds
        self.runner.reconcile()
        return self.store.runs()[0]

    def test_done_saves_the_screen_and_closes(self):
        run = self.runner.start(self.routine())
        self.assertEqual(self.core.windows["t1"]["labels"]["herdr.space"], "sp1")
        self.status("t1", "done")
        self.assertEqual(self.step(5)["state"], "running")
        self.assertEqual(self.step(20)["state"], "done")
        self.assertEqual(self.core.closed, ["t1"])
        self.assertEqual(self.store.output_path(run["routine"], run["id"]).read_text(), LAST)

    def test_window_stays_when_asked(self):
        self.runner.start(self.routine(close_when_done=False))
        self.status("t1", "done")
        self.assertEqual(self.step()["state"], "done")
        self.assertEqual(self.core.closed, [])

    def test_idle_before_the_first_turn_is_not_done(self):
        self.runner.start(self.routine())
        self.status("t1", "idle", turn=0)
        self.assertEqual(self.step()["state"], "running")

    def test_waiting_says_what_for_and_does_not_use_up_time(self):
        self.runner.start(self.routine(timeout_minutes=2))
        self.status("t1", "blocked", msg="approve Bash: ls")
        run = self.step()
        self.assertEqual((run["state"], run["detail"]), ("waiting", "approve Bash: ls"))
        for _ in range(10):
            run = self.step()
        self.assertEqual(run["state"], "waiting")
        self.status("t1", "working")
        self.assertEqual(self.step()["state"], "running")

    def test_timeout_counts_work_not_sleep(self):
        self.runner.start(self.routine(timeout_minutes=5))
        self.assertEqual(self.step(8 * 3600)["state"], "running")
        for _ in range(4):
            run = self.step()
        self.assertEqual((run["state"], run["reason"]), ("failed", "timeout"))
        self.assertEqual(self.core.interrupted, ["t1"])
        self.assertEqual(self.core.closed, [])

    def test_failures(self):
        self.runner.start(self.routine())
        self.status("t1", "error", msg="overloaded")
        run = self.step()
        self.assertEqual((run["state"], run["reason"], run["detail"]), ("failed", "agent_error", "overloaded"))
        self.runner.start(self.routine())
        self.core.windows["t2"]["state"] = "finished"
        self.assertEqual(self.step()["reason"], "agent_exited")
        self.runner.start(self.routine())
        del self.core.windows["t3"]
        self.assertEqual(self.step()["reason"], "terminal_lost")

    def test_an_address_taken_by_another_terminal_is_lost(self):
        self.runner.start(self.routine())
        self.core.windows["t1"]["labels"] = {}
        self.status("t1", "done")
        self.assertEqual(self.step()["reason"], "terminal_lost")
        self.assertEqual(self.core.closed, [])

    def test_missing_space_folder_and_core(self):
        self.assertEqual(self.runner.start(self.routine(target="space:gone"))["reason"], "target_missing")
        self.assertEqual(self.runner.start(self.routine(folder="/no/such"))["reason"], "folder_missing")
        self.core.down = True
        self.assertEqual(self.runner.start(self.routine())["reason"], "start_failed")
        self.assertEqual(self.core.windows, {})

    def test_core_away_leaves_a_run_running(self):
        self.runner.start(self.routine())
        self.core.down = True
        self.assertEqual(self.step()["state"], "running")

    def test_no_second_run_while_one_is_on(self):
        routine = self.routine()
        self.runner.start(routine)
        self.assertEqual(self.runner.start(routine)["state"], "skipped")
        self.assertEqual(len(self.core.windows), 1)

    def test_reuse_continues_in_the_same_window(self):
        routine = self.routine(session="reuse")
        self.runner.start(routine)
        self.status("t1", "done")
        self.assertEqual(self.step()["state"], "done")
        self.assertEqual(self.core.closed, [])
        self.now += 60
        self.runner.start(routine)
        self.assertEqual(self.core.sent, [("t1", "일한다")])
        self.assertEqual(self.step()["state"], "running")
        self.status("t1", "done", turn=2)
        self.assertEqual(self.step()["state"], "done")

    def test_precheck_only_on_schedule(self):
        routine = self.routine(precheck="echo 아직; exit 3")
        run = self.runner.start(routine, "schedule")
        self.assertEqual((run["state"], run["detail"]), ("precheck_skipped", "아직"))
        self.assertEqual(self.runner.start(routine)["state"], "running")

    def test_due_once_a_minute_and_only_enabled(self):
        on = self.routine(schedule="0 9 * * *")
        self.routine(schedule="0 9 * * *", enabled=False)
        nine = datetime(2026, 12, 26, 9, 0, 1)
        self.assertEqual(self.runner.due(nine), [on])
        self.assertEqual(self.runner.due(nine.replace(second=40)), [])

    def test_missed_is_noted_once_and_not_run(self):
        routine = self.routine(schedule="0 9 * * *")
        old = datetime(2026, 12, 20).timestamp()
        os.utime(self.store.routine_dir / f"{routine}.md", (old, old))
        self.runner.due(datetime(2026, 12, 23, 8, 0))
        self.assertEqual(self.runner.due(datetime(2026, 12, 25, 10, 0)), [])
        runs = self.store.runs(routine)
        self.assertEqual([(r["state"], r["detail"]) for r in runs], [("missed", "3")])
        self.assertEqual(runs[0]["started"], datetime(2026, 12, 25, 9).timestamp())
        self.assertEqual(self.runner.due(datetime(2026, 12, 25, 10, 1)), [])
        self.assertEqual(len(self.store.runs(routine)), 1)

    def test_full_access_trusts_the_chosen_folder_and_nothing_else(self):
        self.core.asks()
        self.runner.start(self.routine())
        self.assertEqual(self.core.pressed, ANSWERED)
        self.runner.start(self.routine(permission="ask"))
        self.core.picked, self.core.screen = None, " Do you want to proceed?\n ❯ 1. Yes\n"
        self.runner.start(self.routine())
        self.assertEqual(len(self.core.pressed), 2)

    def test_an_unreadable_file_does_not_stop_the_others(self):
        good = self.routine(schedule="0 9 * * *")
        (self.store.routine_dir / "old.md").mkdir()
        self.assertEqual(self.runner.due(datetime(2026, 12, 26, 9)), [good])
        self.assertEqual({r["id"]: r.get("error") for r in self.store.routines()}, {good: None, "old": "bad_file"})

    def test_reuse_opens_a_new_window_after_an_edit_or_an_error(self):
        for change in ({"permission": "ask"}, {"folder": "/"}, {"args": "--model opus"}, {"agent": "codex"}, None):
            with self.subTest(change):
                self.core.windows.clear()
                routine = self.routine(session="reuse")
                self.runner.start(routine)
                self.status("t1", "done" if change else "error")
                self.step()
                if change:
                    self.store.save(change, routine)
                self.now += 60
                self.assertEqual(self.runner.start(routine)["terminal"], "t2")
                self.assertEqual(self.core.sent, [])

    def test_a_surprise_is_recorded_not_lost(self):
        self.core.spaces = mock.Mock(side_effect=ValueError("odd"))
        run = self.runner.start(self.routine(), "schedule")
        self.assertEqual((run["state"], run["reason"]), ("failed", "start_failed"))
        self.assertIn("odd", run["detail"])

    def test_precheck_output_that_is_not_text(self):
        run = self.runner.start(self.routine(precheck="printf '\\377'; exit 1"), "schedule")
        self.assertEqual(run["state"], "precheck_skipped")

    def test_precheck_timeout_ends_what_it_started(self):
        marker = Path(self.folder) / "late"
        with mock.patch("herdr_extender.runner.PRECHECK_SECONDS", 1):
            run = self.runner.start(self.routine(precheck=f"(sleep 3; touch {marker}) | cat"), "schedule")
        self.assertEqual(run["state"], "precheck_skipped")
        time.sleep(3)
        self.assertFalse(marker.exists())

    def test_missing_folder_fails_even_with_a_precheck(self):
        self.assertEqual(self.runner.start(self.routine(folder="/no/such", precheck="true"), "schedule")["reason"], "folder_missing")

    def test_list_keeps_showing_the_run_that_waits(self):
        routine = self.routine()
        self.runner.start(routine)
        self.status("t1", "blocked")
        self.now += 60
        self.assertEqual(self.runner.start(routine, "schedule")["state"], "skipped")
        shown = lambda: listing(self.store, self.core, self.runner, "x")["routines"][0]["last_run"]["state"]
        self.assertEqual(shown(), "waiting")
        self.status("t1", "done")
        self.now += 60
        self.assertEqual(shown(), "done")

    def test_skips_do_not_push_out_real_runs(self):
        routine = self.routine(precheck="exit 1")
        real = self.runner.start(routine)
        self.status("t1", "done")
        self.step()
        with mock.patch("herdr_extender.runner.KEEP_RUNS", 3), mock.patch.object(self.runner, "precheck", lambda _: "no"):
            for _ in range(6):
                self.now += 3600
                self.runner.start(routine, "schedule")
        runs = self.store.runs(routine)
        self.assertEqual((len(runs), runs[-1]["id"]), (4, real["id"]))

    def test_a_window_that_would_not_close_is_closed_later(self):
        self.runner.start(self.routine())
        self.status("t1", "done")
        with mock.patch.object(self.core, "close", side_effect=CoreError("busy")):
            self.assertEqual(self.step()["state"], "done")
        self.assertIn("t1", self.core.windows)
        self.assertEqual(self.step()["state"], "done")
        self.assertEqual(self.core.closed, ["t1"])
        self.step()
        self.assertEqual(self.core.closed, ["t1"])

    def test_time_limit_ends_the_run_when_interrupt_fails(self):
        self.runner.start(self.routine(timeout_minutes=1))
        with mock.patch.object(self.core, "interrupt", side_effect=CoreError("no")):
            self.step()
            self.assertEqual(self.step()["reason"], "timeout")

    def test_delete_waits_for_the_run(self):
        routine = self.routine()
        self.runner.start(routine)
        with self.assertRaises(RoutineError) as caught:
            self.runner.delete(routine)
        self.assertEqual(caught.exception.code, "still_running")
        self.status("t1", "done")
        self.now += 60
        self.runner.delete(routine)
        self.assertEqual((self.store.routines(), self.store.runs()), ([], []))

    def test_a_busy_routine_holds_up_nothing_else(self):
        busy, free = self.routine(schedule="0 9 * * *"), self.routine(schedule="0 9 * * *")
        self.runner.start(busy)
        self.runner.start(free)
        self.status("t1", "done")
        self.status("t2", "done")
        with self.store.routine_lock(busy):
            self.now += 60
            self.runner.reconcile()
            self.assertEqual(self.store.runs(busy)[0]["state"], "running")
            self.assertEqual(self.store.runs(free)[0]["state"], "done")
            self.assertEqual(len(self.runner.due(datetime(2026, 12, 26, 9))), 2)

    def test_the_hour_that_comes_twice(self):
        zone = os.environ.get("TZ")
        def back():
            os.environ.pop("TZ", None) if zone is None else os.environ.update(TZ=zone)
            time.tzset()
        self.addCleanup(back)
        os.environ["TZ"] = "America/New_York"
        time.tzset()
        often, once = self.routine(schedule="*/30 * * * *"), self.routine(schedule="30 1 * * *")
        started = []
        self.now = 1793509200  # 2026-11-01 01:00 EDT; an hour on it is 01:00 again, in EST.
        for _ in range(121):
            started += self.runner.due()
            started += self.runner.due()
            self.now += 60
        self.assertEqual((started.count(often), started.count(once)), (5, 1))

    def test_changes_made_during_the_precheck_count(self):
        def during(change):
            routine, asked = self.routine(precheck="true"), []
            def precheck(found):
                asked.append(found["folder"])
                if len(asked) == 1:
                    change(routine)
            with mock.patch.object(self.runner, "precheck", precheck):
                try:
                    return self.runner.start(routine, "schedule"), asked
                except RoutineError as error:
                    return error.code, asked
        self.assertEqual(during(lambda r: self.store.set_enabled(r, False))[0], None)
        self.assertEqual(during(self.runner.delete)[0], "not_found")
        self.assertEqual((self.core.windows, self.store.runs()), ({}, []))
        run, asked = during(lambda r: self.store.save({"folder": "/"}, r))
        self.assertEqual((self.core.windows[run["terminal"]]["cwd"], asked), ("/", [self.folder, "/"]))

    def test_a_reused_window_the_person_left_busy_is_shown(self):
        routine = self.routine(session="reuse")
        self.runner.start(routine)
        self.status("t1", "done")
        self.step()
        self.status("t1", "blocked", turn=2)
        self.now += 60
        self.runner.start(routine, "schedule")
        last = listing(self.store, self.core, self.runner, "x")["routines"][0]["last_run"]
        self.assertEqual((last["state"], last["reason"], last["terminal"]), ("skipped", "window_busy", "t1"))
        self.status("t1", "done", turn=3)
        self.now += 60
        self.assertEqual(self.runner.start(routine)["terminal"], "t1")

    def test_a_late_close_spares_new_work(self):
        self.runner.start(self.routine())
        self.status("t1", "done")
        with mock.patch.object(self.core, "close", side_effect=CoreError("busy")):
            self.step()
        self.status("t1", "working")
        self.step()
        self.status("t1", "done", turn=2)
        self.step()
        self.assertEqual(self.core.closed, [])

    def test_commands(self):
        base = {**DEFAULTS, "permission": "ask", "prompt": "--help 라고 해", "args": "--model sonnet"}
        ask = command({**base, "allow": ["Read", "Bash(git *)"]})
        self.assertEqual(ask, ["claude", "--settings", '{"promptSuggestionEnabled":false}', "--permission-mode", "manual", "--model", "sonnet", "--allowedTools", "Read,Bash(git *)", "--", "--help 라고 해"])
        self.assertIn("--dangerously-skip-permissions", command({**base, "permission": "full"}))
        self.assertEqual(command({**base, "agent": "codex"})[:6], ["codex", "--no-daemon", "--sandbox", "workspace-write", "--ask-for-approval", "on-request"])

    def test_a_bot_runs_in_its_space_and_knows_itself(self):
        bot = bots.save(self.store, {"name": "총괄"})
        folder = bots.folder(self.store, bot)
        routine = self.routine(target=f"bot:{bot}")
        self.assertEqual((self.runner.start(routine)["reason"], self.core.windows), ("target_missing", {}))
        self.core.open.append(self.core.space("sp2", "총괄", str(folder)))
        self.runner.start(routine)
        window = self.core.windows["t1"]
        self.assertEqual((window["labels"]["herdr.space"], window["cwd"]), ("sp2", self.folder))
        prompt = window["argv"][-1]
        self.assertIn(f"{folder}/SOUL.md", prompt.split("일한다")[0])
        self.assertIn(f"{folder}/MEMORY.md", prompt.split("일한다")[0])
        self.assertTrue(prompt.endswith("일한다"))
        self.runner.start(self.routine(target=f"bot:{bot}", folder=str(folder)))
        self.assertEqual(self.core.windows["t2"]["argv"][-1], "일한다")

    def test_no_such_bot(self):
        for target in ("bot:gone", "bot:../x"):
            with self.subTest(target):
                self.assertEqual(self.runner.start(self.routine(target=target))["reason"], "target_missing")

    def test_a_bot_that_goes_on_in_its_window_is_told_too(self):
        bot = bots.save(self.store, {"name": "총괄"})
        self.core.open.append(self.core.space("sp2", "총괄", str(bots.folder(self.store, bot))))
        routine = self.routine(target=f"bot:{bot}", session="reuse")
        self.runner.start(routine)
        self.status("t1", "done")
        self.step()
        self.now += 60
        self.runner.start(routine)
        self.assertIn("SOUL.md", self.core.sent[0][1])

    def test_several_spaces_of_one_bot_run_nothing(self):
        bot = bots.save(self.store, {"name": "총괄"})
        self.core.open += [self.core.space(s, "총괄", str(bots.folder(self.store, bot))) for s in ("sp2", "sp3")]
        run = self.runner.start(self.routine(target=f"bot:{bot}"))
        self.assertEqual((run["reason"], run["detail"], self.core.windows), ("ambiguous", "sp2, sp3", {}))

    def test_reuse_needs_the_same_place(self):
        bot = bots.save(self.store, {"name": "총괄"})
        made = str(bots.folder(self.store, bot))
        self.core.open.append(self.core.space("sp2", "총괄", made))
        moves = {
            "none": lambda: None,
            "another space": lambda: self.core.open.__setitem__(1, self.core.space("sp9", "총괄", made)),
            "cd": lambda: self.core.windows["t1"].update(foreground={"cwd": "/"}),
        }
        for name, move in moves.items():
            with self.subTest(name):
                self.core.windows.clear()
                routine = self.routine(target=f"bot:{bot}", session="reuse")
                self.runner.start(routine)
                self.status("t1", "idle")
                self.step()
                move()
                self.now += 60
                self.assertEqual(self.runner.start(routine)["terminal"], "t1" if name == "none" else "t2")

    def test_reuse_loses_to_the_person(self):
        routine = self.routine(session="reuse")
        self.runner.start(routine)
        self.status("t1", "idle")
        self.step()
        with mock.patch.object(self.core, "send", side_effect=CoreError("x", "status_mismatch")):
            self.assertEqual(self.runner.start(routine)["reason"], "window_busy")

    def test_removing_waits_for_a_start_that_is_under_way(self):
        routine, start, seen = self.routine(), self.core.run, []
        def slow(*args):
            holder = threading.Thread(target=lambda: seen.append(self.store.hold()))
            holder.start()
            holder.join(0.3)
            seen.append("started")
            self.holder = holder
            return start(*args)
        with mock.patch.object(self.core, "run", slow):
            self.runner.start(routine)
        self.holder.join()
        self.assertEqual(seen, ["started", {"runs": 1, "broken": []}])
        self.assertFalse(self.store.removing.exists())

    def test_what_was_started_before_a_removal_stays_refused(self):
        routine, before = self.routine(schedule="* * * * *"), self.runner
        self.store.hold()
        self.store.release()
        self.assertEqual(before.due(), [routine])  # Nothing was removed after all.
        self.store.write_state({})
        self.store.hold()
        self.store.release(removed=True)
        self.assertFalse(self.store.removing.exists())
        for call in (lambda: before.start(routine), before.due):
            with self.assertRaises(RoutineError) as caught:
                call()
            self.assertEqual(caught.exception.code, "removing")
        self.assertEqual((self.core.windows, self.store.runs()), ({}, []))
        after = Runner(Store(self.folder), self.core, clock=lambda: self.now, sleep=lambda _: None)
        self.assertEqual((after.due(), after.start(routine)["state"]), ([routine], "running"))
        self.store.release(removed=True)
        with self.assertRaises(RoutineError):  # And after the second removal.
            after.due()

    def test_nothing_is_marked_or_started_while_it_is_being_removed(self):
        routine = self.routine(schedule="* * * * *")
        self.store.hold()
        for call in (lambda: self.runner.start(routine, "schedule"), lambda: self.runner.start(routine), self.runner.due):
            with self.assertRaises(RoutineError) as caught:
                call()
            self.assertEqual(caught.exception.code, "removing")
        self.assertEqual((self.core.windows, self.store.runs(), self.store.state()), ({}, [], {}))
        self.store.release()
        self.assertEqual(self.runner.due(), [routine])

    def test_a_window_whose_output_could_not_be_kept_stays(self):
        for name, broken in {"read": mock.Mock(side_effect=CoreError("no")), "empty": lambda *_: " \n"}.items():
            with self.subTest(name), mock.patch.object(self.core, "read", broken):
                run = self.runner.start(self.routine())
                self.status(run["terminal"], "done")
                last = self.step()
                self.assertEqual((last["state"], last["detail"], self.core.closed), ("done", "output_unavailable", []))

    def test_only_the_removal_is_left(self):
        self.runner.start(self.routine())
        self.status("t1", "done")
        def ends(terminal):
            self.core.windows[terminal].update(state="finished", status=None)
            raise CoreError("rm failed")
        with mock.patch.object(self.core, "close", ends):
            self.step()
        with mock.patch.object(self.core, "close", side_effect=AssertionError):
            self.step()
        self.assertEqual(self.core.windows, {})
        self.assertFalse(self.store.runs()[0]["closing"])

    def test_an_interrupt_nobody_saw_work_is_said(self):
        self.runner.start(self.routine(timeout_minutes=1))
        with mock.patch.object(self.core, "interrupt", return_value="still_working"):
            self.step()
            self.assertEqual(self.step()["detail"], "still_working")

    def test_settles_from_when_it_was_seen_without_a_time(self):
        self.runner.start(self.routine())
        self.core.windows["t1"].update(status={"state": "done"}, turn=1, status_ms=None)
        self.assertEqual([self.step(s)["state"] for s in (60, 10, 5)], ["running", "running", "done"])

    CHANGES = {
        "another program": lambda window: window.update(created_ms=1),
        "no time": lambda window: window.update(created_ms=None),
        "another tab": lambda window: window.update(labels={**window["labels"], "herdr.tab": "x"}),
        "another space": lambda window: window.update(labels={**window["labels"], "herdr.space": "x"}),
    }

    # What says so without the window having gone.
    AGENTS = {
        "another agent": lambda window: window.update(status={**window["status"], "app": "codex"}),
        "an agent the core names otherwise": lambda window: window.update(agent="codex"),
        "an agent without a name": lambda window: window.update(status={**window["status"], "app": None}),
    }

    def test_only_what_is_surely_our_window_is_closed(self):
        ways = {
            **self.CHANGES, **self.AGENTS, "a shell": lambda window: window.update(status=None, turn=0), "an ended agent": lambda window: window.update(status=None, reported=True), "a new agent": lambda window: window.update(status={"state": "idle"}, turn=0),
            "ended elsewhere": lambda window: window.update(state="finished", labels={**window["labels"], "herdr.tab": "x"}),
        }
        for name, way in ways.items():
            with self.subTest(name):
                self.core.windows.clear()
                self.runner.start(self.routine())
                self.status("t1", "done")
                with mock.patch.object(self.core, "close", side_effect=CoreError("busy")):
                    self.step()
                way(self.core.windows["t1"])
                self.now += 60
                self.runner.reconcile()
                run = self.store.runs()[0]
                self.assertEqual((run["state"], run["closing"], run["detail"], self.core.closed), ("done", False, "window_kept", []))

    def test_a_window_used_after_the_last_turn_stays(self):
        self.runner.start(self.routine())
        self.status("t1", "done")
        self.assertEqual(self.step(5)["state"], "running")
        self.status("t1", "done", turn=2)
        with mock.patch.object(self.core, "read", side_effect=AssertionError):
            run = self.step(21)
        self.assertEqual((run["state"], run["detail"], run["last_turn"], run["closing"], self.core.closed), ("done", "window_kept", 1, False, []))

    def test_two_turns_at_the_first_look_are_not_both_the_routines(self):
        routine = self.routine(session="reuse")
        for began in (0, 1):  # In a new window, and in the one it had.
            self.runner.start(routine)
            self.status("t1", "done", turn=began + 1)
            self.assertEqual((self.step()["detail"], self.last_output()), ("", LAST))
            self.now += 60
        self.runner.start(routine)
        self.status("t1", "done", turn=4)
        run = self.step()
        self.assertEqual((run["state"], run["detail"], run["last_turn"], self.last_output()), ("done", "window_kept", 3, None))
        self.runner.start(self.routine())
        self.status("t2", "done", turn=2)
        self.assertEqual((self.step()["detail"], self.last_output(), self.core.closed), ("window_kept", None, []))

    def test_an_input_line_without_a_draft(self):
        bar, codex, empty = "\n\n  GPT-6.3 Astra low · /w · 점검", "• OK\n\n› ", "Ask Codex to do anything"
        claude = lambda text, above="⏺ OK\n\n", rule=RULE, end=RULE: f"{above}{rule}\n❯\xa0{text}\n{end}\n\n  ⏸ manual mode on\n"
        screens = {
            True: [
                ("claude", claude("")), ("claude", claude("", rule=RULE + " 점검 ──")), ("claude", claude("  ")), ("claude", f"{RULE}\n❯\n{RULE}\n"),
                ("claude", claude("") + "[hc] incomplete: older output may be missing\n"), ("codex", f"{codex}{empty}{bar}\n[hc] incomplete: older output may be missing"),
                ("claude", claude("", f"❯ 앞 질문\n\n{RULE}\n❯ 앞 질문\n\n⏺ OK\n\n")),  # Only the last one is where people write.
                ("codex", screen("codex")), ("codex", f"{codex}{empty}{bar}"), ("codex", f"{codex}Ask a follow-up question{bar}"), ("codex", f"{codex}Ask Codex to do\n  anything{bar}"),
                ("codex", f"› 앞 질문\n\n{codex}{empty}{bar}\n  · 이어진 상태\n  ? for shortcuts\n"),
            ],
            False: [
                ("claude", claude("초안")), ("claude", claude("\n  둘째 줄")), ("claude", claude("\n\n\n  넷째 줄")), ("claude", claude(f"\n  {RULE}")), ("claude", claude("[Pasted text #1 +10 lines]")),
                ("claude", claude("").replace("❯", "!")), ("claude", f"{RULE}\n  Showing detailed transcript · ctrl+o to toggle\n"), ("claude", f"{RULE}\n Trust this folder?\n\n ❯ No, exit\n"),
                ("claude", f"{RULE}\n❯ \n"), ("claude", "❯ \n"), ("claude", "OK\n"), ("claude", ""), ("claude", screen("codex")), ("claude", claude("") + "위 칸은 지난 것이다\n"),
                # A low window shows the part of a draft where the cursor is.
                ("claude", claude("", end="─── ↓ 5 more ───")), ("claude", claude("").replace("❯", "  마지막 줄").replace(RULE, "─── ↑ 5 more ───", 1)), ("claude", claude("") + f"\n{RULE}\n❯ 초안\n"),
                ("codex", f"{codex}초안{bar}"), ("codex", f"{codex}초안\n  둘째 줄{bar}"), ("codex", f"{codex}\n  둘째 줄{bar}"), ("codex", f"{codex}\n\n  셋째 줄{bar}"), ("codex", f"{codex}{empty} else{bar}"),
                ("codex", f"{codex}1. Switch model\n  2. Keep it{bar}"), ("codex", codex), ("codex", "OK\n"), ("codex", ""), ("codex", screen("claude")),
                ("codex", f"{codex}{bar}"), ("codex", f"{codex}\n\n  초안의 끝"), ("codex", f"{codex}{empty}"), ("codex", f"{codex}{empty}\n\n  초안{bar}"), ("codex", f"{codex}{empty}\n\n{bar}"),
                ("codex", f"{codex}{empty}{bar}\n\n{codex}초안"), ("codex", f"{codex}Ask Codex{bar}"), ("codex", f"{codex}{empty}\n\n[hc] incomplete: older output may be missing\n"), ("codex", f"{codex}Ask Codex to do anythin{bar}"),
            ],
        }
        for unused, some in screens.items():
            for agent, text in some:
                with self.subTest(agent=agent, text=text):
                    self.assertEqual(unwritten(agent, text, 85), unused)

    def test_a_narrow_window_cuts_what_codex_shows_when_nothing_is_written(self):
        bar = "\n\n  GPT-6.3 Astra…\n  · /private/tmp/\n   ∞ Persistent\n"
        for cols, shown, unused in (
            (26, "Ask Codex to do anythin", True), (23, "Ask Codex to do anyt", True), (20, "Ask Codex to do a", True), (19, "Ask Codex to do", True), (27, "Ask Codex to do anything", True), (20, "Ask a follow-up q", True),
            (26, "Ask Codex to do an", False), (26, "Ask Codex about this pr", False), (26, "", False), (20, "Ask Codex to do a\n  test", False),
        ):
            with self.subTest(shown, cols=cols):
                self.assertEqual(unwritten("codex", f"• OK\n\n› {shown}{bar}", cols), unused)
                self.core.windows.clear()
                self.core.closed.clear()
                self.core.screen = f"• OK\n\n› {shown}{bar}"
                self.runner.start(self.routine(agent="codex"))
                self.core.windows["t1"]["cols"] = cols
                self.status("t1", "done")
                self.assertEqual((self.step()["detail"], self.core.closed), ("", ["t1"]) if unused else ("window_kept", []))

    def test_a_window_with_a_draft_stays(self):
        for agent in ("claude", "codex"):
            for draft, other in (("초안", None), ("\n  둘째 줄", None), ("", "아무 입력란도 없다\n")):
                with self.subTest(agent, draft=draft):
                    self.core.windows.clear()
                    self.core.draft, self.core.screen = draft, other
                    self.runner.start(self.routine(agent=agent))
                    self.status("t1", "done")
                    run = self.step()
                    self.assertEqual((run["state"], run["detail"], run["closing"], self.last_output(), self.core.closed), ("done", "window_kept", False, None, []))
        self.core.windows.clear()
        self.runner.start(self.routine(close_when_done=False))  # It stays anyway, so nothing is lost.
        self.status("t1", "done")
        self.assertEqual((self.step()["detail"], self.last_output()), ("", "아무 입력란도 없다\n"))

    def test_a_window_without_a_draft_closes(self):
        for agent in ("claude", "codex"):
            self.core.windows.clear()
            self.runner.start(self.routine(agent=agent))
            self.status("t1", "done")
            self.assertEqual((self.step()["detail"], self.core.closed.pop(), self.core.reads), ("", "t1", ["t1"]))
            self.core.reads.clear()

    def test_a_late_close_spares_a_draft(self):
        for draft, end in (("초안", ("window_kept", [])), ("", ("", ["t1"]))):
            self.core.windows.clear()
            self.core.draft = ""
            self.runner.start(self.routine())
            self.status("t1", "done")
            with mock.patch.object(self.core, "close", side_effect=CoreError("busy")):
                self.step()
            self.core.draft = draft
            run = self.step()
            self.assertEqual((run["state"], run["closing"], run["detail"], self.core.closed, self.last_output()), ("done", False, *end, LAST))

    def test_a_screen_read_while_somebody_goes_on_is_dropped(self):
        window = lambda: self.core.windows["t1"]
        ways = {
            **{name: lambda way=way: way(window()) for name, way in {**self.CHANGES, **self.AGENTS}.items()},
            "a question": lambda: self.status("t1", "working"), "its answer": lambda: self.status("t1", "done", turn=2), "the end": lambda: window().update(state="finished"),
            "gone": lambda: self.core.windows.clear(), "core away": lambda: setattr(self.core, "down", True),
        }
        for closes in (True, False):
            for name, way in ways.items():
                with self.subTest(name, closes=closes):
                    self.core.windows.clear()
                    self.runner.start(self.routine(close_when_done=closes))
                    self.status("t1", "done")
                    self.core.meanwhile = way
                    self.now += 60
                    self.runner.reconcile()
                    self.core.down, self.core.meanwhile = False, lambda: None
                    run = self.store.runs()[0]
                    self.assertEqual((run["state"], run["detail"], run["last_turn"], run["closing"], self.last_output(), self.core.closed), ("done", "window_kept", 1, False, None, []))
        self.core.windows.clear()
        self.runner.start(self.routine())
        self.status("t1", "done")
        self.core.meanwhile = lambda: self.status("t1", "idle")  # They have only looked at it.
        self.assertEqual((self.step()["detail"], self.last_output(), self.core.closed), ("", LAST, ["t1"]))

    def test_a_failure_drops_such_a_screen_too(self):
        self.core.meanwhile = lambda: self.status("t1", "working", turn=5)
        for state, end in (("error", ("agent_error", "overloaded")), ("working", ("timeout", "window_kept"))):
            self.core.windows.clear()
            self.runner.start(self.routine(timeout_minutes=1))
            self.status("t1", state, turn=0, msg="overloaded")
            self.step()
            if state == "working":
                with mock.patch.object(self.core, "interrupt", lambda terminal: self.status(terminal, "idle") or "stopped"):
                    self.step()
            run = self.store.runs()[0]
            self.assertEqual((run["state"], run["reason"], run["detail"], self.last_output(), self.core.closed), ("failed", *end, None, []))

    def last_output(self):
        run = self.store.runs()[0]
        return self.store.output(run["routine"], run["id"])

    def test_a_start_that_was_waited_for_too_long_is_refused(self):
        routine, command = self.routine(), Path(self.folder) / "command"
        command.touch()
        take = self.store.routine_lock
        def slow(*args):  # It is all taken out meanwhile.
            command.unlink()
            return take(*args)
        with mock.patch.dict(os.environ, HERDR_EXTENDER_COMMAND=str(command)), mock.patch.object(self.store, "routine_lock", slow):
            with self.assertRaises(RoutineError) as caught:
                self.runner.start(routine)
        self.assertEqual((caught.exception.code, self.core.windows, self.store.runs()), ("removing", {}, []))

    def test_a_window_the_person_closed_needs_no_word(self):
        self.runner.start(self.routine())
        self.status("t1", "done")
        with mock.patch.object(self.core, "close", side_effect=CoreError("busy")):
            self.step()
        self.core.windows.clear()
        run = self.step()
        self.assertEqual((run["closing"], run["detail"]), (False, ""))

    def test_a_start_that_does_not_say_when_is_known_all_the_same(self):
        start = self.core.run
        with mock.patch.object(self.core, "run", lambda *args: {**start(*args), "created_ms": None}):
            self.runner.start(self.routine())
        self.status("t1", "done")
        self.assertEqual((self.step()["created_ms"], self.core.closed), (100, ["t1"]))

    def test_only_our_window_at_work_is_interrupted(self):
        for name, way in {**self.CHANGES, "idle": lambda window: window.update(status={"state": "idle"}), "a shell": lambda window: window.update(status=None)}.items():
            with self.subTest(name):
                self.core.windows.clear()
                self.runner.start(self.routine(timeout_minutes=1))
                way(self.core.windows["t1"])
                self.step()
                run = self.step()
                lost = name in ("another program", "no time")
                self.assertEqual((run["reason"], self.core.interrupted), ("terminal_lost" if lost else "timeout", []))
                self.assertEqual(run["detail"], "still_working" if name.startswith("another ") and not lost else "")

    def test_another_agent_in_the_window_is_left_alone(self):
        for state in ("working", "done", "idle", "blocked", "error"):
            with self.subTest(state), mock.patch.object(self.core, "read", side_effect=AssertionError):
                self.core.windows.clear()
                self.runner.start(self.routine(timeout_minutes=1))
                self.status("t1", state)
                self.AGENTS["another agent"](self.core.windows["t1"])
                run = self.step()
                self.assertEqual((run["state"], run["reason"], run["detail"]), ("failed", "agent_exited", "window_kept"))
        for state in ("done", "working"):  # Nobody can say which one it is.
            with self.subTest(state), mock.patch.object(self.core, "read", side_effect=AssertionError):
                self.core.windows.clear()
                self.runner.start(self.routine(timeout_minutes=1))
                self.status("t1", state, turn=int(state == "done"))
                self.AGENTS["an agent without a name"](self.core.windows["t1"])
                self.step()
                run = self.step()
                self.assertEqual((run["reason"], run["detail"]), (None, "output_unavailable") if state == "done" else ("timeout", "still_working"))
        self.assertEqual((self.core.interrupted, self.core.closed), ([], []))

    def test_reuse_only_of_what_is_surely_our_window(self):
        for name, way in {**self.CHANGES, **self.AGENTS, "a new agent": lambda window: window.update(turn=0)}.items():
            with self.subTest(name):
                self.core.windows.clear()
                routine = self.routine(session="reuse")
                self.runner.start(routine)
                self.status("t1", "idle")
                self.step()
                way(self.core.windows["t1"])
                self.now += 60
                self.assertEqual((self.runner.start(routine)["terminal"], self.core.sent), ("t2", []))

    def test_a_window_reused_again_and_again_stays_known(self):
        routine = self.routine(session="reuse")
        self.runner.start(routine)
        for turn in (1, 2, 3):
            self.status("t1", "blocked", turn=turn)
            self.step()
            self.status("t1", "idle", turn=turn)
            self.assertEqual(self.step()["state"], "done")
            self.status("t1", "working", turn=turn)
            self.now += 60
            self.assertEqual(self.runner.start(routine)["reason"], "window_busy")
            self.status("t1", "idle", turn=turn)
            self.now += 60
            self.assertEqual(self.runner.start(routine)["terminal"], "t1")
        self.assertEqual(len(self.core.sent), 3)

    def test_trust_is_answered_only_at_the_start_and_where_it_should_be(self):
        said = lambda **changes: lambda window: window.update(status={**TRUST, **changes})
        ways = {
            "": lambda window: None, "a login": said(msg="Sign in to a trusted account"), "another kind": said(kind="auth"), "another agent": said(app="codex"), "no name": said(app=None),
            "elsewhere": lambda window: window.update(foreground={"cwd": "/"}), "after a turn": lambda window: window.update(turn=1), **self.CHANGES,
        }
        for name, way in ways.items():
            with self.subTest(name):
                self.core.windows.clear()
                self.core.pressed.clear()
                self.core.asks()
                start = self.core.run
                def run(*args):
                    made = dict(start(*args))
                    way(self.core.windows[made["address"]])
                    return made
                with mock.patch.object(self.core, "run", run):
                    self.runner.start(self.routine())
                self.assertEqual(self.core.pressed, [] if name else ANSWERED)

    def test_trust_needs_the_very_question_on_the_screen(self):
        good, other = dialog(self.folder), str(Path(self.folder) / "x")
        for name, screen in {
            "another folder": dialog(other), "no folder": dialog(""), "one answer": good.replace("Yes, I trust this folder", ""), "something below": good + " Log in\n",
            "another question": good.replace("Trust this folder?", "Trust this account?"), "not all there": good.split(" enter")[0], "Yes is picked": dialog(self.folder, "yes"),
        }.items():
            with self.subTest(name):
                self.core.windows.clear()
                self.core.first, self.core.screen = TRUST, screen
                self.runner.start(self.routine())
                self.assertEqual((self.store.runs()[0]["state"], self.core.pressed), ("running", []))  # It may still be drawing.
                self.assertEqual((self.step(TRUST_SECONDS + 1)["state"], self.core.pressed), ("waiting", []))

    def test_trust_where_a_narrow_window_breaks_the_lines(self):
        lines = dialog(self.folder).replace(self.folder, f"{self.folder[:9]}\n {self.folder[9:]}").replace("without asking.", "without\n asking.")
        self.core.first = TRUST
        with mock.patch.object(self.core, "read", lambda *_: lines if len(self.core.pressed) == 0 else dialog(self.folder, "yes")):
            self.runner.start(self.routine())
        self.assertEqual(self.core.pressed, ANSWERED)

    def test_trust_waits_until_yes_is_picked(self):
        self.core.asks()
        naps = []
        def nap(_):
            naps.append(1)
            if len(naps) == 5:
                self.core.picked["t1"] = "yes"  # The key took its time.
        self.runner.sleep = nap
        press = lambda terminal, *keys: self.core.pressed.append((terminal, keys))
        with mock.patch.object(self.core, "keys", press):
            self.runner.start(self.routine())
        self.assertEqual((self.core.pressed, len(naps)), (ANSWERED, 5))

    def test_a_key_that_got_lost_is_not_sent_again(self):
        self.core.asks()
        with mock.patch.object(self.core, "keys", side_effect=lambda terminal, *keys: self.core.pressed.append((terminal, keys))):
            self.runner.start(self.routine())
            self.assertEqual((self.step(1)["state"], self.core.pressed), ("running", ANSWERED[:1]))
            self.assertEqual((self.step(TRUST_SECONDS)["state"], self.core.pressed), ("waiting", ANSWERED[:1]))
        self.assertIn("t1", self.core.windows)

    def test_what_changes_while_the_question_is_read_counts(self):
        def late(window):
            self.now += TRUST_SECONDS + 1
        ways = {
            "late": late, "a turn": lambda window: window.update(status={"state": "working"}, turn=1), "gone on": lambda window: window.update(status={"state": "working"}),
            "moved": lambda window: window.update(cwd="/"), **self.CHANGES,
        }
        for pressed in (0, 1):  # Before the first key, and between the two.
            for name, way in ways.items():
                with self.subTest(name, pressed=pressed):
                    self.core.windows.clear()
                    self.core.pressed.clear()
                    self.core.asks()
                    read = self.core.read
                    def slow(*args):
                        screen = read(*args)
                        if len(self.core.pressed) == pressed:
                            way(self.core.windows["t1"])
                        return screen
                    with mock.patch.object(self.core, "read", slow):
                        self.runner.start(self.routine())
                    self.assertEqual(self.core.pressed, ANSWERED[:pressed])

    def test_a_late_trust_question_is_the_persons(self):
        self.core.asks()
        self.core.first = None
        self.runner.start(self.routine())
        self.core.windows["t1"]["status"] = TRUST
        self.assertEqual((self.step(TRUST_SECONDS + 1)["state"], self.core.pressed), ("waiting", []))

    def test_a_reused_window_is_never_answered(self):
        routine = self.routine(session="reuse")
        self.runner.start(routine)
        self.status("t1", "idle", turn=0)
        self.store.write_run({**self.store.runs()[0], "state": "done", "ended": self.now, "last_turn": 0})
        self.core.asks()
        send = self.core.send
        def asks(*args):
            send(*args)
            self.status("t1", "blocked", turn=0, msg="trust this folder")
            return {"turn": 0, "started": None}
        self.now += 60
        with mock.patch.object(self.core, "send", asks):
            self.runner.start(routine)
        self.assertEqual((self.step(1)["state"], len(self.core.sent), self.core.pressed), ("waiting", 1, []))

    def test_trust_is_not_answered_twice(self):
        self.core.asks()
        def broken(terminal, *keys):  # They arrive, but nobody says so.
            press(terminal, *keys)
            raise CoreError("timed out")
        press = self.core.keys
        with mock.patch.object(self.core, "keys", broken):
            self.runner.start(self.routine())
            self.assertEqual((self.step(1)["state"], self.step(1)["state"], self.core.pressed), ("waiting", "waiting", ANSWERED))

    def test_a_broken_bot_runs_nothing(self):
        bot = bots.save(self.store, {"name": "총괄"})
        self.core.open.append(self.core.space("sp2", "총괄", str(bots.folder(self.store, bot))))
        (self.store.bot_dir / bot / "bot.json").write_text("{")
        self.assertEqual((self.runner.start(self.routine(target=f"bot:{bot}"))["reason"], self.core.windows), ("bad_file", {}))
        (self.store.bot_dir / bot / "bot.json").unlink()
        self.assertEqual((self.runner.start(self.routine(target=f"bot:{bot}"))["reason"], self.core.windows), ("target_missing", {}))

    def test_a_broken_time_of_the_last_tick_replays_nothing(self):
        routine = self.routine(schedule="0 9 * * *")
        old = datetime(2026, 12, 20).timestamp()
        os.utime(self.store.routine_dir / f"{routine}.md", (old, old))
        nine = datetime(2026, 12, 26, 9)
        self.store.write_state({"tick": "some time", "minute": nine.timestamp() // 60})
        self.assertEqual(self.runner.due(nine), [])  # That minute has been handled.
        self.store.write_state({"tick": "some time", "minute": "x"})
        self.assertEqual((self.runner.due(nine), self.store.runs()), ([routine], []))

    def test_one_odd_run_does_not_stop_the_others(self):
        self.runner.start(self.routine())
        self.runner.start(self.routine())
        self.status("t2", "done")
        self.status("t1", "done")
        self.core.windows["t1"]["status_ms"] = "x"
        self.now += 60
        self.runner.reconcile()
        self.assertEqual(self.core.closed, ["t2"])
