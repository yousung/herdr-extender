import json
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from herdr_extender import bots, notices
from herdr_extender.core import CoreError
from herdr_extender.jobs import Jobs, about
from herdr_extender.send import QUIET, WAITING
from herdr_extender.store import BOT, SENT, RoutineError, Store
from tests.test_runner import ANSWERED, TRUST, FakeCore


class JobsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store, self.core = Store(self.root / "home"), FakeCore()
        self.store.folder_file = self.root / "folders.json"
        self.now = datetime(2026, 12, 26, 11, 59).timestamp()
        self.jobs = Jobs(self.store, self.core, None, lambda: self.now, clock=lambda: self.now, sleep=self.nap)
        self.bot = self.new()
        (self.root / "w1").mkdir()
        bots.set_work_folder(self.store, self.core.open, "sp1", str(self.root / "w1"))

    def nap(self, seconds):
        self.now += seconds

    def new(self, look=True, memory=True, **data):
        return bots.save(self.store, {"name": "총괄", "schedules": {"look_around": look, "memory": memory}, **data}, language="ko")

    def at(self, day, hour, minute=0):
        self.now = datetime(2026, 12, day, hour, minute).timestamp()
        return self.tick()

    def tick(self, seconds=0):
        self.now += seconds
        due = self.jobs.due()
        self.jobs.reconcile()
        self.jobs.advance()
        self.jobs.start_jobs()
        return due

    def runs(self, **facts):
        return [run for run in self.store.runs(BOT) if all(run[key] == value for key, value in facts.items())]

    def last(self):
        return self.store.runs(BOT)[0]

    def ends(self, text=None, state="done", turn=1, msg=""):
        """The newest job's agent stops, having written this."""
        run = self.last()
        if text is not None:
            self.report(run).write_text(text)
        self.core.windows[run["terminal"]].update(status={"state": state, "msg": msg}, turn=turn, status_ms=self.now * 1000)
        self.tick(60)
        return self.last()

    def path(self, run, name):
        return self.store.output_path(BOT, run["id"]).with_name(name)

    def report(self, run):
        return self.store.bot_dir / run["bot"] / "reports" / f"{run['id']}.md"

    def claim(self):
        return notices.claim(self.store, self.now)

    def about(self):
        return about(self.store, [bots.get(self.store, self.bot)], self.now)[self.bot]

    # When

    def test_a_look_around_is_a_run_of_the_bot(self):
        bots.save(self.store, {"model": "opus", "effort": "high"}, self.bot)
        self.assertEqual(self.at(26, 12), [])
        run, window = self.last(), self.core.windows["t1"]
        self.assertEqual({key: run[key] for key in ("kind", "job", "bot", "bot_name", "state", "terminal", "outcome", "timeout_minutes", "agent", "model", "effort", "before")}, {
            "kind": "bot_job", "job": "look_around", "bot": self.bot, "bot_name": "총괄", "state": "running", "terminal": "t1", "outcome": None, "timeout_minutes": 20,
            "agent": "claude", "model": "opus", "effort": "high", "before": None})
        self.assertEqual((window["labels"], window["cwd"]), ({"herdr-extender.routine": BOT, "herdr-extender.run": run["id"]}, str(self.store.bot_dir / self.bot)))
        self.assertEqual(window["argv"][:-1], [*bots.get(self.store, self.bot)["argv"], "--settings", '{"promptSuggestionEnabled":false}', "--"])
        prompt = window["argv"][-1]
        for part in (str(self.report(run)), QUIET, WAITING, f"--bot {self.bot}"):
            self.assertIn(part, prompt)
        self.assertNotIn("{", prompt)

    def test_only_at_its_times_and_only_when_switched_on(self):
        self.new(look=False, memory=False)
        self.new(active=False)
        (self.store.bot_dir / "broken").mkdir()
        (self.store.bot_dir / "broken/bot.json").write_text("{")
        for hour, minute in ((12, 1), (13, 0), (3, 14), (3, 16)):
            self.at(27, hour, minute)
        self.assertEqual(self.runs(), [])
        self.at(28, 3, 15)
        self.assertEqual([(run["bot"], run["job"]) for run in self.runs()], [(self.bot, "memory")])

    def test_every_hours(self):
        bots.save(self.store, {"schedules": {"every_hours": 8, "memory": False}}, self.bot)
        self.at(26, 12)
        self.assertEqual(self.runs(), [])
        self.at(26, 16)
        self.assertEqual(len(self.runs()), 1)
        self.assertEqual(self.about()["next"], {"look_around": datetime(2026, 12, 27).timestamp(), "memory": None})

    def test_the_same_minute_once(self):
        self.at(26, 12)
        self.tick()
        self.store.write_state({})  # As if the clock had been put back by a day.
        self.tick()
        self.assertEqual(len(self.runs()), 1)

    def test_missed_times_are_not_made_up(self):
        self.at(26, 11)
        self.at(28, 13)
        self.assertEqual(self.runs(), [])

    def test_routines_go_on_when_a_job_can_not(self):
        routine = self.store.save({"name": "a", "target": "space:sp1", "folder": "/", "prompt": "p", "schedule": "0 12 * * *"})
        with mock.patch.object(self.jobs, "_queue_jobs", side_effect=OSError("full")):
            self.assertEqual(self.at(26, 12), [routine])

    def test_looking_starts_nothing(self):
        self.now = datetime(2026, 12, 26, 12).timestamp()
        self.jobs.due()
        self.jobs.reconcile()
        self.jobs.advance()
        self.assertEqual((self.last()["state"], self.core.windows), ("queued", {}))

    def test_at_most_so_many_a_day(self):
        for hour in range(0, 24, 4):
            self.at(26, hour)
            self.ends("# 새 일")
        self.assertEqual(len(self.runs(job="look_around")), 6)
        bots.save(self.store, {"schedules": {"every_hours": 6}}, self.bot)
        self.store.write_state({})
        self.at(26, 18)
        self.assertEqual(len(self.runs(job="look_around")), 6)
        self.at(27, 0)
        self.assertEqual(len(self.runs(job="look_around")), 7)

    def test_two_failures_rest_until_the_next_day(self):
        for hour in (0, 4):
            self.at(26, hour)
            self.assertEqual(self.ends(state="error", msg="overloaded")["reason"], "agent_error")
        self.assertEqual(self.about()["next"]["look_around"], datetime(2026, 12, 27).timestamp())
        self.at(26, 8)
        self.assertEqual(len(self.runs(job="look_around")), 2)
        self.at(27, 0)
        self.assertEqual(self.last()["state"], "running")

    # What it finds

    def test_quiet_leaves_only_a_line_in_the_history(self):
        self.at(26, 12)
        run = self.ends(f"{QUIET}\n")
        self.assertEqual([run[key] for key in ("state", "outcome", "output_source")], ["done", "quiet", None])
        self.assertNotIn("notice", run)
        self.assertEqual((self.core.closed, self.store.output(BOT, run["id"]), self.claim()), (["t1"], None, []))

    def test_a_finding_is_kept_and_told_once(self):
        self.at(26, 12)
        run = self.ends("# 두 작업이 어긋난다")
        self.assertEqual((run["state"], run["outcome"], self.core.closed), ("done", "finding", ["t1"]))
        self.assertEqual(self.store.output(BOT, run["id"]), "# 두 작업이 어긋난다")
        self.assertEqual(self.claim(), [{
            "bot": self.bot, "name": "총괄", "counts": {"permission": 0, "failed": 0, "done": 1},
            "latest": {"run": run["id"], "routine": BOT, "job": "look_around", "type": "done"}}])
        self.assertEqual(self.claim(), [])
        self.assertEqual(self.about()["unread"], 1)
        for _ in range(2):
            self.assertEqual(notices.seen(self.store, self.bot, run["id"], self.now), run["id"])
        found = self.about()
        self.assertEqual((found["unread"], found["last"]["look_around"]["outcome"], found["last"]["memory"]), (0, "finding", None))

    def test_a_question_waits_for_the_person(self):
        self.at(26, 12)
        run = self.ends(f"{WAITING}\n어느 쪽인가요?")
        self.assertEqual((run["state"], run["detail"], run["notice"]["type"]), ("waiting", "어느 쪽인가요?", "permission"))
        self.assertEqual(self.claim()[0]["counts"], {"permission": 1, "failed": 0, "done": 0})
        self.tick(60)
        self.assertEqual(self.claim(), [])
        self.at(26, 16)
        self.assertEqual((self.last()["state"], self.last()["reason"], len(self.core.windows)), ("skipped", "still_running", 1))
        window = self.core.windows["t1"]
        window.update(labels={**window["labels"], "herdr.space": "sp1", "herdr.tab": "tb1"}, status={"state": "working"})  # The app gave it a pane.
        self.tick(60)
        self.assertNotIn("notice", self.runs(id=run["id"])[0])
        self.report(run).write_text("# 정했다")
        window.update(status={"state": "done"}, turn=2, status_ms=self.now * 1000)
        self.tick(60)
        # Herdr tells about what it shows.
        self.assertEqual((self.runs(id=run["id"])[0]["outcome"], self.core.closed, self.claim(), self.about()["unread"]), ("finding", ["t1"], [], 1))

    def test_no_look_around_while_nothing_changed(self):
        self.at(26, 12)
        self.ends(QUIET)
        self.at(26, 16)
        self.assertEqual((self.last()["state"], self.last()["reason"], self.last()["started"]), ("precheck_skipped", "no_change", None))
        self.jobs.send("일", space="sp1", bot=self.bot)
        self.at(26, 20)
        self.assertEqual(self.last()["state"], "running")
        self.ends(QUIET)
        next(w for w in self.core.windows.values() if w["labels"]["herdr-extender.routine"] == SENT)["status"] = {"state": "blocked", "msg": "approve"}
        self.at(27, 0)
        self.assertEqual(self.last()["state"], "running")  # The task has a question now.
        self.ends(QUIET)
        for hour in (4, 8, 12, 16, 20):
            self.at(27, hour)
            self.assertEqual(self.last()["reason"], "no_change")
        self.at(28, 4)
        self.assertEqual(self.last()["state"], "running")  # Once a day all the same.

    def test_a_finding_does_not_stop_the_next_look(self):
        self.at(26, 12)
        self.ends("# 새 일")
        self.at(26, 16)
        self.assertEqual(self.last()["state"], "running")

    def test_memory_is_copied_first(self):
        memory = self.store.bot_dir / self.bot / "MEMORY.md"
        memory.write_text("# 기억\n- 하나\n")
        self.at(27, 3, 15)
        run = self.last()
        self.assertEqual((run["job"], run["before"], Path(run["before"]).read_text()), ("memory", str(self.path(run, "MEMORY.before.md")), "# 기억\n- 하나\n"))
        self.ends("하나를 지웠다")
        memory.unlink()
        self.at(28, 3, 15)
        self.assertEqual((self.last()["state"], self.last()["before"]), ("running", None))
        self.ends(QUIET)
        memory.mkdir()
        self.at(29, 3, 15)
        self.assertEqual((self.last()["state"], self.last()["reason"], self.last()["terminal"]), ("failed", "start_failed", None))

    # Starting

    def test_what_changed_before_it_started(self):
        def queued():
            self.now = datetime(2026, 12, 26, 12).timestamp()
            shutil.rmtree(self.store.run_dir, ignore_errors=True)
            self.store.write_state({})
            self.bot = self.new()
            self.jobs.due()
        for change, reason in (
            (lambda: bots.save(self.store, {"active": False}, self.bot), "bot_inactive"),
            (lambda: bots.save(self.store, {"schedules": {"look_around": False}}, self.bot), "bot_inactive"),
            (lambda: bots.delete(self.store, self.bot), "bot_inactive"),
            (lambda: (self.store.bot_dir / self.bot / "bot.json").write_text("{"), "bad_file"),
        ):
            queued()
            change()
            self.jobs.start_jobs()
            run, = self.runs(bot=self.bot)
            self.assertEqual((run["state"], run["reason"], run["started"], "notice" in run), ("skipped", reason, None, False))
            (self.store.bot_dir / self.bot / "bot.json").unlink(missing_ok=True)

    def slowly(self, change):
        """Something changes while herdr-core is asked for the last time before a start."""
        look = self.core.terminals
        def slow(*args, **options):
            found = look(*args, **options)
            change()
            return found
        return mock.patch.object(self.core, "terminals", slow)

    def test_what_changed_while_the_core_was_asked(self):
        bots.save(self.store, {"active": False}, self.bot)
        for job, change in (
            ("look_around", lambda: bots.save(self.store, {"active": False}, self.bot)), ("look_around", lambda: bots.delete(self.store, self.bot)),
            ("memory", lambda: bots.save(self.store, {"schedules": {"memory": False}}, self.bot)),
        ):
            with self.subTest(job):
                self.bot = self.new(agent="codex")
                self.now = datetime(2026, 12, 27, *((12, 0) if job == "look_around" else (3, 15))).timestamp()
                self.store.write_state({})
                self.jobs.due()
                with self.slowly(change):
                    self.jobs.start_jobs()
                self.assertEqual([(run["state"], run["reason"]) for run in self.runs(bot=self.bot)], [("skipped", "bot_inactive")])
                self.assertFalse((self.store.bot_dir / self.bot / "reports").exists())
                (self.store.bot_dir / self.bot / "bot.json").unlink(missing_ok=True)
        self.assertEqual(self.core.windows, {})

    def test_it_starts_with_the_settings_of_that_moment(self):
        self.now = datetime(2026, 12, 26, 12).timestamp()
        self.jobs.due()
        changes = {"agent": "codex", "permission": "ask", "model": "new", "effort": "low", "language": "en"}
        with self.slowly(lambda: bots.save(self.store, changes, self.bot)):
            self.jobs.start_jobs()
        run, argv = self.last(), self.core.windows["t1"]["argv"]
        self.assertEqual(argv[:-1], [*bots.get(self.store, self.bot)["argv"], "--"])
        self.assertIn("Look around", argv[-1])
        self.assertEqual([run[key] for key in ("state", "agent", "model", "effort", "trust")], ["running", "codex", "new", "low", None])

    def test_a_task_waits_when_its_bot_is_switched_off_at_the_last_moment(self):
        run, = self.jobs.send("일", space="sp1", bot=self.bot)
        with self.slowly(lambda: bots.save(self.store, {"active": False}, self.bot)):
            self.jobs.advance()
        found = self.store.run(SENT, run)
        self.assertEqual((found["state"], found["reason"], self.core.windows), ("queued", "bot_inactive", {}))
        bots.save(self.store, {"active": True}, self.bot)
        self.jobs.advance()
        self.assertEqual(self.store.run(SENT, run)["state"], "running")

    def test_one_that_could_not_start_in_time_is_missed(self):
        self.core.down = True
        self.at(26, 12)
        self.assertEqual((self.last()["state"], self.last()["reason"]), ("queued", "core_unavailable"))
        self.core.down = False
        self.tick(60)
        self.assertEqual(self.last()["state"], "running")
        self.ends(QUIET)
        self.core.down = True
        self.at(27, 3, 15)
        self.tick(180)
        self.assertEqual((self.last()["state"], self.last()["reason"], self.last()["started"]), ("missed", "core_unavailable", None))

    def test_what_was_accepted_does_not_start_while_it_is_being_removed(self):
        self.now = datetime(2026, 12, 26, 12).timestamp()
        self.jobs.send("일", space="sp1")
        self.jobs.due()
        self.store.removing.write_text("")
        for call in (self.jobs.advance, self.jobs.start_jobs, lambda: self.jobs.send("일", space="sp1")):
            with self.assertRaises(RoutineError) as caught:
                call()
            self.assertEqual(caught.exception.code, "removing")
        self.assertEqual((self.core.windows, [run["state"] for run in self.store.runs()]), ({}, ["queued"] * 2))

    def test_needs_no_space_and_no_free_place(self):
        self.core.open = []
        self.at(26, 12)
        self.assertEqual(self.last()["state"], "running")

    def test_does_not_count_among_the_sent_tasks(self):
        for _ in range(3):
            self.new()
        self.at(26, 12)
        self.assertEqual(len(self.core.windows), 4)
        self.assertEqual(self.jobs.wait(self.jobs.send("일", space="sp1"), 0)[0]["state"], "running")

    def test_one_that_never_stopped_keeps_the_next_from_starting(self):
        self.at(26, 12)
        with mock.patch.object(self.core, "interrupt", return_value="still_working"):
            for _ in range(21):
                self.tick(60)
        self.assertEqual((self.last()["state"], self.last()["reason"], self.last()["detail"]), ("failed", "timeout", "still_working"))
        self.at(26, 16)
        self.assertEqual((self.last()["state"], self.last()["reason"]), ("skipped", "still_running"))

    def test_trust_is_answered_for_full_access_only(self):
        self.core.asks()
        self.at(26, 12)
        self.jobs.answer(SENT, BOT)
        self.assertEqual(self.core.pressed, ANSWERED)
        self.core.pressed.clear()
        bots.save(self.store, {"active": False}, self.bot)
        self.new(permission="ask")
        self.at(26, 16)
        self.jobs.answer(SENT, BOT)
        self.tick(5)
        self.assertEqual((self.last()["state"], self.core.pressed), ("waiting", []))

    # Its report

    def test_the_report_is_written_in_the_bots_folder_and_taken_out(self):
        for agent in ("claude", "codex"):
            for permission in ("full", "ask"):
                with self.subTest(agent, permission=permission):
                    bots.save(self.store, {"active": False}, self.bot)
                    self.bot = self.new(agent=agent, permission=permission)
                    self.now += 86400
                    self.at(datetime.fromtimestamp(self.now).day, 12)
                    run = self.last()
                    argv = self.core.windows[run["terminal"]]["argv"]
                    self.assertNotIn("--add-dir", argv)
                    self.assertIn(str(self.report(run)), argv[-1])
                    self.assertTrue(self.report(run).parent.is_dir())
                    run = self.ends(f"{WAITING}\n어느 쪽?")
                    self.assertEqual((run["state"], self.report(run).exists(), self.path(run, "result.md").exists()), ("waiting", True, False))
                    run = self.ends("# 새 일", turn=2)
                    self.assertEqual((run["state"], self.store.output(BOT, run["id"]), self.path(run, "result.md").read_text()), ("done", "# 새 일", "# 새 일"))
                    self.assertEqual(list(self.report(run).parent.iterdir()), [])

    def test_a_report_is_taken_out_after_a_failure_too(self):
        self.at(26, 12)
        run = self.ends("# 반쯤", state="error", msg="overloaded")
        self.assertEqual((run["state"], self.store.output(BOT, run["id"]), self.report(run).exists()), ("failed", "# 반쯤", False))

    def test_a_link_for_a_report_is_not_followed(self):
        secret = self.root / "secret"
        secret.write_text("비밀")
        for hour, whole in ((12, False), (16, True)):
            with self.subTest(whole_folder=whole):
                self.at(26, hour)
                run, folder = self.last(), self.store.bot_dir / self.bot / "reports"
                if whole:
                    folder.rmdir()
                    (self.root / "elsewhere").mkdir()
                    (self.root / "elsewhere" / f"{run['id']}.md").write_text("비밀")
                    folder.symlink_to(self.root / "elsewhere")
                else:
                    self.report(run).symlink_to(secret)
                run = self.ends()
                self.assertEqual((run["output_source"], self.path(run, "result.md").exists()), ("screen", False))
        self.assertEqual((secret.read_text(), len(list((self.root / "elsewhere").iterdir()))), ("비밀", 1))

    def test_the_copy_is_not_written_through_a_link(self):
        mine = self.root / "mine"
        mine.write_text("내 것")
        self.at(26, 12)
        copy = self.path(self.last(), "result.md")
        copy.symlink_to(mine)
        run = self.ends(b"# \xff".decode("latin-1"))
        self.assertEqual((run["state"], copy.is_symlink(), mine.read_text(), copy.read_text(), self.report(run).exists()), ("done", False, "내 것", "# \xff", False))
        self.at(26, 16)
        run = self.last()
        self.report(run).write_bytes(b"\xff")  # Kept, too, though nobody can read it as text.
        self.ends()
        self.assertEqual(self.path(run, "result.md").read_bytes(), b"\xff")

    def test_a_report_where_it_was_written_before(self):
        self.at(26, 12)
        self.path(self.last(), "result.md").write_text("# 새 일")
        self.assertEqual(self.store.output(BOT, self.ends()["id"]), "# 새 일")

    # What a failure leaves

    def test_a_hidden_window_goes_after_a_failure(self):
        self.core.screen = "model not supported"
        for hour, end in ((0, {"state": "error", "msg": "model"}), (4, None)):
            self.at(26, hour)
            if end:
                run = self.ends(**end)
            else:
                self.core.windows[self.last()["terminal"]].update(state="finished", status=None, reason="exited")
                self.tick(60)
                run = self.last()
            self.assertEqual((run["state"], run["reason"], run["detail"], run["closing"]), ("failed", *(("agent_error", "model") if end else ("agent_exited", "exited")), False))
            self.assertEqual((self.store.output(BOT, run["id"]), self.core.windows), ("model not supported\n", {}))

    def test_a_window_that_was_stopped_goes_too(self):
        self.at(26, 12)
        def stop(terminal):
            self.core.windows[terminal].update(status={"state": "idle"}, turn=1)
            return "stopped"
        with mock.patch.object(self.core, "interrupt", stop):
            for _ in range(21):
                self.tick(60)
        self.assertEqual((self.last()["reason"], self.last()["detail"], self.core.closed), ("timeout", "", ["t1"]))

    def test_a_window_somebody_needs_stays_after_a_failure(self):
        ways = {
            "a pane": lambda window: window["labels"].update({"herdr.space": "sp1", "herdr.tab": "x"}), "another": lambda window: window.update(created_ms=5),
            "a turn": lambda window: window.update(turn=2), "work": lambda window: window.update(status={"state": "working"}),
        }
        for name, way in ways.items():
            with self.subTest(name):
                self.core.windows.clear()
                shutil.rmtree(self.store.run_dir, ignore_errors=True)
                self.store.write_state({})
                self.at(26, 12)
                read = self.core.read
                def slow(terminal, *args):  # It changes after the last look but one.
                    way(self.core.windows[terminal])
                    return read(terminal, *args)
                with mock.patch.object(self.core, "read", slow):
                    run = self.ends(state="error", msg="overloaded")
                self.assertEqual((run["state"], run["detail"], run["closing"]), ("failed", "overloaded", False))
        with mock.patch.object(self.core, "read", return_value=""):  # The window is all there is to look at.
            self.core.windows.clear()
            shutil.rmtree(self.store.run_dir, ignore_errors=True)
            self.store.write_state({})
            self.at(26, 12)
            self.ends(state="error", msg="overloaded")
        self.at(26, 16)
        self.core.windows["t2"].update(status=None)  # A prompt it doesn't report.
        for _ in range(21):
            self.tick(60)
        self.assertEqual((self.last()["reason"], self.core.closed, len(self.core.windows)), ("timeout", [], 2))

    def test_a_failed_window_that_would_not_close_is_closed_later(self):
        self.at(26, 12)
        with mock.patch.object(self.core, "close", side_effect=CoreError("busy")):
            run = self.ends(state="error", msg="overloaded")
        self.assertEqual((run["state"], run["closing"], self.store.unfinished()["runs"]), ("failed", True, 1))
        self.tick(60)
        self.assertEqual((self.last()["closing"], self.last()["detail"], self.core.closed, len(self.claim())), (False, "overloaded", ["t1"], 1))

    # Notices

    def test_kinds_and_mute(self):
        def failed():
            self.now += 86400
            self.at(datetime.fromtimestamp(self.now).day, 12)
            return self.ends(state="error", msg=str(self.now))
        for change, told in (({"failed": False}, 0), ({"failed": True, "mute": True}, 0), ({"mute": False}, 1)):
            bots.save(self.store, {"notifications": change}, self.bot)
            self.store.write_run({**failed(), "reason": "other"})  # So that the next one isn't the same again.
            self.assertEqual(len(self.claim()), told)
        self.assertEqual(self.about()["unread"], 3)

    def test_what_was_muted_is_not_told_later(self):
        self.at(26, 12)
        self.ends("# 새 일")
        bots.save(self.store, {"notifications": {"mute": True}}, self.bot)
        bots.save(self.store, {"notifications": {"mute": False}}, self.bot)
        self.assertEqual(self.claim(), [])

    def test_what_was_read_or_belongs_to_nobody_is_not_told(self):
        self.at(26, 12)
        notices.seen(self.store, self.bot, self.ends("# 새 일")["id"], self.now)
        self.assertEqual(self.claim(), [])
        self.at(26, 16)
        self.ends("# 또")
        bots.delete(self.store, self.bot)
        self.assertEqual(self.claim(), [])

    def test_the_same_failure_again_is_not_told_again(self):
        for hour, told in ((0, 1), (4, 0)):
            self.at(26, hour)
            self.ends(state="error", msg="overloaded")
            self.assertEqual(len(self.claim()), told)

    def test_another_failure_is_told(self):
        for hour, msg in ((0, "overloaded"), (4, "no permission")):
            self.at(26, hour)
            self.ends(state="error", msg=msg)
            self.assertEqual(len(self.claim()), 1)

    def test_the_same_question_is_told_once(self):
        self.at(26, 12)
        self.ends(f"{WAITING}\n어느 쪽?")
        self.assertEqual(len(self.claim()), 1)
        for state, unread in (("working", 0), ("idle", 1), ("working", 0), ("done", 1)):
            self.ends(state=state)
            self.assertEqual((self.claim(), self.about()["unread"]), ([], unread))
        notices.seen(self.store, self.bot, self.last()["id"], self.now)
        self.ends(state="working")
        self.assertEqual((self.ends(state="idle")["state"], self.about()["unread"]), ("waiting", 0))
        self.ends(state="working")
        self.ends(state="done", turn=2)  # It asks again.
        self.assertEqual((len(self.claim()), self.about()["unread"]), (1, 1))

    def test_two_turns_at_the_first_look_are_not_both_the_jobs(self):
        self.at(26, 12)
        run = self.ends("# 새 일", turn=2)
        self.assertEqual((run["state"], run["detail"], self.store.output(BOT, run["id"]), self.core.closed), ("done", "window_kept", "# 새 일", []))

    def test_a_draft_keeps_only_a_window_with_a_pane(self):
        self.core.draft = "초안"
        for day, hour, text, shown in ((26, 0, "# 새 일", True), (26, 4, None, True), (26, 8, "# 새 일", False), (26, 12, f"{QUIET}\n", False), (28, 0, f"{QUIET}\n", True)):
            with self.subTest(text=text, shown=shown):
                self.at(day, hour)
                address = self.last()["terminal"]
                if shown:
                    self.core.windows[address]["labels"] = {**self.core.windows[address]["labels"], "herdr.space": "sp1", "herdr.tab": "x"}
                self.core.reads.clear()
                run = self.ends(text)
                self.assertEqual((run["state"], run["detail"], run["closing"]), ("done" if text else "failed", "window_kept" if shown else "", False))
                self.assertEqual((address in self.core.windows, len(self.core.reads)), (shown, int(shown)))
                self.assertNotIn("초안", self.store.output(BOT, run["id"]) or "")
                self.core.windows.pop(address, None)

    def test_only_jobs_start_without_suggestions(self):
        codex = self.new(agent="codex")
        self.at(26, 12)
        for run in self.runs():
            self.assertEqual("--settings" in self.core.windows[run["terminal"]]["argv"], run["bot"] != codex)
        self.assertNotIn("--settings", bots.get(self.store, self.bot)["argv"])

    def test_another_question_in_the_same_turn_is_told_once(self):
        self.at(26, 12)
        for msg, told, unread in (("A", 1, 1), ("B", 1, 1), ("A", 0, 1), ("B", 0, 1)):
            self.ends(state="blocked", msg=msg)
            self.assertEqual((len(self.claim()), self.about()["unread"]), (told, unread))
        notices.seen(self.store, self.bot, self.last()["id"], self.now)
        self.ends(state="blocked", msg="A")
        self.assertEqual(self.about()["unread"], 1)
        self.ends(state="working")
        self.ends(state="blocked", msg="B")
        self.assertEqual((self.claim(), self.about()["unread"]), ([], 0))

    def test_a_question_nobody_was_told_yet_comes_back(self):
        self.at(26, 12)
        for msg in "ABA":
            self.ends(state="blocked", msg=msg)
        self.assertEqual((len(self.claim()), len(self.claim())), (1, 0))

    def test_an_update_tells_nothing_again(self):
        for older in (("turn", "text"), ("text",)):
            for read in (False, True):
                with self.subTest(older=older, read=read):
                    self.store.write_state({})
                    shutil.rmtree(self.store.run_dir, ignore_errors=True)
                    self.core.windows.clear()
                    self.at(26, 12)
                    run = self.ends(state="blocked", msg="A")
                    self.assertEqual(len(self.claim()), 1)
                    at = run["notice"]["created_at"]
                    self.store.write_run({**run, "notice": {key: value for key, value in run["notice"].items() if key not in older}})
                    self.path(run, "notice.json").write_text(json.dumps({"at": at, "claimed_at": 5, "read_at": 6 if read else None}))
                    for state in ("blocked", "working", "blocked"):
                        self.ends(state=state, msg="A")
                    self.assertEqual((self.claim(), self.about()["unread"]), ([], 0 if read else 1))
                    self.ends(state="blocked", msg="B")
                    self.assertEqual(len(self.claim()), 1)

    def test_a_prompt_after_some_work_is_another_question(self):
        self.at(26, 12)
        for turn in (1, 2):
            self.ends(state="blocked", turn=turn, msg="approve")
            self.assertEqual(len(self.claim()), 1)
            self.ends(state="working", turn=turn)

    def test_a_cleared_folder_is_told(self):
        self.jobs.send("일", space="sp1", bot=self.bot)
        bots.set_work_folder(self.store, self.core.open, "sp1", "")
        self.jobs.drop_unset()
        self.assertEqual((self.claim()[0]["counts"]["failed"], self.store.runs(SENT)[0]["reason"]), (1, "folder_unset"))

    def test_seen_needs_the_right_bot(self):
        self.at(26, 12)
        run = self.ends("# 새 일")["id"]
        for bot, other in ((self.new(), run), (self.bot, "../x"), (self.bot, "20261226-090000-abcd"), ("gone", run)):
            with self.subTest(bot=bot, run=other), self.assertRaises(RoutineError) as caught:
                notices.seen(self.store, bot, other, self.now)
            self.assertEqual(caught.exception.code, "not_found")

    def test_sent_tasks_are_told_only_when_herdr_has_nothing_to_show(self):
        bots.set_work_folder(self.store, self.core.open, "sp1", "")
        run, = self.jobs.send("일", space="sp1", bot=self.bot)
        self.jobs.send("일", space="sp1")  # Nobody's.
        self.assertEqual(self.claim(), [{"bot": self.bot, "name": "총괄", "counts": {"permission": 0, "failed": 1, "done": 0},
                                         "latest": {"run": run, "routine": SENT, "job": None, "type": "failed"}}])
        bots.set_work_folder(self.store, self.core.open, "sp1", str(self.root / "w1"))
        run, = self.jobs.send("일", space="sp1", bot=self.bot)
        self.jobs.cancel(run)
        run, = self.jobs.send("일", space="sp1", bot=self.bot)
        self.jobs.advance()
        self.core.windows["t1"].update(status={"state": "error", "msg": "x"})
        self.jobs.advance()
        self.assertEqual((self.store.run(SENT, run)["state"], self.claim()), ("failed", []))
        with mock.patch.object(self.core, "run", side_effect=CoreError("timed out")):
            run, = self.jobs.send("일", space="sp1", bot=self.bot)
            self.jobs.advance()
        for _ in range(3):
            self.tick(60)
        self.assertEqual((self.store.run(SENT, run)["reason"], self.claim()), ("start_unknown", []))

    # An inactive bot, and one that is deleted

    def test_an_inactive_bot_sends_nothing_new_and_holds_what_waits(self):
        run, = self.jobs.send("일", space="sp1", bot=self.bot)
        bots.save(self.store, {"active": False}, self.bot)
        with self.assertRaises(RoutineError) as caught:
            self.jobs.send("일", space="sp1", bot=self.bot)
        self.assertEqual((caught.exception.code, caught.exception.detail), ("bot_inactive", "총괄"))
        began = self.now
        result, = self.jobs.wait([run], 540)
        self.assertEqual((result["state"], result["reason"], self.now), ("queued", "bot_inactive", began))
        self.assertEqual(self.jobs.wait(self.jobs.send("내 일", space="sp1"), 0)[0]["state"], "running")  # Not held up by it.
        self.core.windows.clear()
        self.tick()
        bots.save(self.store, {"active": True}, self.bot)
        self.jobs.advance()
        self.assertEqual(self.store.run(SENT, run)["state"], "running")

    def test_a_held_task_can_be_cancelled(self):
        run, = self.jobs.send("일", space="sp1", bot=self.bot)
        bots.save(self.store, {"active": False}, self.bot)
        self.jobs.advance()
        self.assertEqual(self.jobs.cancel(run)["reason"], "cancelled")

    def test_a_bot_at_work_is_not_deleted(self):
        self.at(26, 12)
        with self.assertRaises(RoutineError) as caught:
            bots.delete(self.store, self.bot)
        self.assertEqual(caught.exception.code, "still_running")

    # The chat's first question

    def chat(self, bot=None, cwd=None, labels=None, **facts):
        home = str(self.store.bot_dir / (bot or self.bot))
        window = {"state": "live", "status": TRUST, "status_ms": 0, "turn": 0, "labels": labels or {"herdr.space": "sp9", "herdr.tab": "x"},
                  "cwd": cwd or home, "created_ms": self.now * 1000, **facts}
        self.core.asks()
        self.core.windows["c1"] = window
        self.core.pressed.clear()
        return self.jobs.trust_chat("c1")

    def test_the_first_question_of_a_new_chat_is_answered(self):
        self.assertTrue(self.chat())
        self.assertEqual(self.core.pressed, [("c1", ("down",)), ("c1", ("enter",))])

    def test_a_chat_whose_cursor_does_not_move_is_left_alone(self):
        with mock.patch.object(self.core, "keys", lambda terminal, *keys: self.core.pressed.append((terminal, keys))):
            self.assertFalse(self.chat())
        self.assertEqual(self.core.pressed, [("c1", ("down",))])

    def test_no_other_question_is(self):
        ask, codex = self.new(permission="ask"), self.new(agent="codex")
        for name, options in {
            "ask": {"bot": ask}, "codex": {"bot": codex}, "elsewhere": {"cwd": str(self.root)}, "below": {"cwd": str(self.store.bot_dir / self.bot / "x")},
            "late": {"created_ms": (self.now - 21) * 1000}, "no time": {"created_ms": None}, "a turn": {"turn": 1}, "another": {"status": {**TRUST, "msg": "Sign in to a trusted account"}},
            "past it": {"status": {"state": "idle"}}, "ours": {"labels": {"herdr-extender.routine": SENT}}, "over": {"state": "finished"},
        }.items():
            with self.subTest(name):
                self.assertFalse(self.chat(**options))
                self.assertEqual(self.core.pressed, [])
        self.assertFalse(self.jobs.trust_chat("gone"))

    def test_it_waits_for_the_question(self):
        naps = []
        def nap(seconds):
            self.now += seconds
            naps.append(seconds)
            if len(naps) == 3:
                self.core.windows["c1"]["status"] = TRUST
        self.jobs.sleep = nap
        self.assertTrue(self.chat(status=None))
        began = self.now
        self.assertFalse(self.chat(status=None, created_ms=began * 1000))
        self.assertLess(self.now - began, 25)


if __name__ == "__main__":
    unittest.main()
