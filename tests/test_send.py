import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from herdr_extender import bots
from herdr_extender.core import Core, CoreError
from herdr_extender.runner import TRUST_SECONDS
from herdr_extender.send import WAITING, Sender, inside
from herdr_extender.store import SENT, RoutineError, Store
from tests.test_runner import ANSWERED, LAST, FakeCore


class SendTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store, self.core, self.now = Store(self.root / "home"), FakeCore(), time.time()
        self.store.folder_file = self.root / "folders.json"
        self.naps = []
        self.sender = self.new_sender()
        self.core.open = [self.core.space(f"sp{n}", f"이름{n}") for n in range(1, 6)]
        for n in range(1, 6):
            (self.root / f"w{n}").mkdir()
            self.work(n, self.root / f"w{n}")

    def new_sender(self, terminal=None):
        return Sender(self.store, self.core, terminal, lambda: self.now, clock=lambda: self.now, sleep=self.nap)

    def nap(self, seconds):
        self.now += seconds
        if self.naps:
            self.naps.pop(0)()

    def work(self, n, folder):
        bots.set_work_folder(self.store, self.core.open, f"sp{n}", str(folder))

    def send(self, task="일한다", wait=0, **options):
        self.now += 1  # So that the newest is the last one sent.
        if "folder" not in options:
            options.setdefault("space", "sp1")
        return self.sender.wait(self.sender.send(task, **options), wait)

    def group(self, *numbers):
        self.store.folder_file.write_text(json.dumps({"list": [{"id": "f1", "name": "묶음"}], "of": {f"sp{n}": "f1" for n in numbers}}))

    def status(self, terminal, state, turn=1, msg=""):
        self.core.windows[terminal].update(status={"state": state, "msg": msg}, turn=turn, status_ms=self.now * 1000)

    def person(self, folder="/", space="sp1", state="idle", **facts):
        address = f"p{len(self.core.windows)}"
        self.core.windows[address] = {"state": "live", "status": {"state": state}, "status_ms": 0, "turn": 3, "created_ms": 7,
                                      "labels": {"herdr.space": space, "herdr.tab": f"tb-{address}"}, "cwd": "/", "foreground": {"cwd": str(folder)}, **facts}
        next(s for s in self.core.open if s["id"] == space)["terminals"][address] = f"tb-{address}"
        return address

    def tick(self, seconds=60):
        self.now += seconds
        self.sender.advance()
        self.sender.reconcile()
        return {run["space"]: run["state"] for run in self.store.runs()}

    def last(self):
        return self.store.runs()[0]

    def report(self, text, run=None):
        path = self.store.output_path(SENT, (run or self.last())["id"]).with_name("result.md")
        path.write_bytes(text) if isinstance(text, bytes) else path.write_text(text)
        return path

    def refused(self, *args, **options):
        with self.assertRaises(RoutineError) as caught:
            self.sender.send(*args, **options)
        return caught.exception.code

    # What is accepted

    def test_starts_in_a_new_tab_in_the_work_folder(self):
        result, = self.send("첫 줄\n둘째 {줄}", space="이름1")
        self.assertEqual((result["state"], result["space"], result["name"], result["output"]), ("running", "sp1", "이름1", None))
        window, run = self.core.windows["t1"], self.last()
        self.assertEqual(window["cwd"], str(self.root / "w1"))
        self.assertEqual(window["labels"], {
            "herdr.space": "sp1", "herdr.tab": run["tab"], "herdr-extender.routine": SENT, "herdr-extender.run": run["id"]})
        self.assertIn("--dangerously-skip-permissions", window["argv"])
        prompt = window["argv"][-1]
        self.assertTrue(prompt.startswith("첫 줄\n둘째 {줄}\n"))
        self.assertIn(str(self.store.run_dir / SENT / run["id"] / "result.md"), prompt)
        self.assertIn(WAITING, prompt)
        self.assertEqual([run[key] for key in ("kind", "routine", "bot", "bot_name", "space_name", "name", "folder", "phase", "owned")],
                         ["send", SENT, None, None, "이름1", "첫 줄", str(self.root / "w1"), "active", True])
        self.assertNotIn("둘째", json.dumps(self.store.runs(), ensure_ascii=False))
        self.assertEqual((self.store.run_dir / SENT / run["id"] / "task.md").read_text(), "첫 줄\n둘째 {줄}")

    def test_both_agents_start_with_full_access(self):
        self.send(agent="codex")
        self.assertEqual(self.core.windows["t1"]["argv"][:3], ["codex", "--no-daemon", "--dangerously-bypass-approvals-and-sandbox"])

    def test_nothing_starts_without_a_work_folder(self):
        self.work(1, "")
        result, = self.send(wait=540)
        self.assertEqual((result["state"], result["reason"], self.last()["started"]), ("failed", "folder_unset", None))
        (self.root / "w2").rmdir()
        self.assertEqual(self.send(space="sp2")[0]["reason"], "folder_missing")
        self.assertEqual(self.core.windows, {})

    def test_what_cannot_be_sent(self):
        bot = bots.save(self.store, {"name": "a"})
        self.core.open += [self.core.space("sp9", "이름1"), self.core.space("sp8", "봇", str(bots.folder(self.store, bot)))]
        for options, code in (
            ({"space": "이름1"}, "ambiguous"), ({"space": "gone"}, "target_missing"), ({"space": "sp8"}, "bot_target"), ({}, "bad_field"),
            ({"space": "sp1", "folder": "f1"}, "bad_field"), ({"space": "sp1", "timeout_minutes": 0}, "bad_field"), ({"space": "sp1", "bot": "gone"}, "not_found"),
            ({"folder": "f1", "in_session": True}, "bad_field"), ({"space": "sp1", "agent": "codex", "in_session": True}, "bad_field"),
        ):
            with self.subTest(options):
                self.assertEqual(self.refused("x", **options), code)
        self.assertEqual(self.refused(" ", space="sp1"), "bad_field")
        (self.store.home / "spaces.json").write_text("{")
        self.assertEqual(self.refused("x", space="sp1"), "spaces_error")
        self.core.down = True
        with self.assertRaises(CoreError):
            self.sender.send("x", space="sp1")
        self.assertEqual((self.store.runs(), self.core.windows), ([], {}))

    def test_the_bot_that_sent_it_is_kept(self):
        bot = bots.save(self.store, {"name": "편집장"})
        self.send(bot=bot)
        self.assertEqual((self.last()["bot"], self.last()["bot_name"]), (bot, "편집장"))
        self.status("t1", "done")
        self.tick()
        bots.delete(self.store, bot)
        self.assertEqual(self.refused("x", space="sp1", bot=bot), "not_found")

    def test_folder_skips_bots_and_closed_spaces(self):
        bot = bots.save(self.store, {"name": "a"})
        self.core.open[1]["made"] = str(bots.folder(self.store, bot))
        self.group(1, 2, 77)
        self.assertEqual([result["space"] for result in self.send(folder="f1")], ["sp1"])
        self.group(2, 77)
        self.assertEqual(self.refused("x", folder="f1"), "empty_folder")
        self.assertEqual(self.refused("x", folder="없음"), "not_found")
        self.store.folder_file.write_text("{")
        self.assertEqual(self.refused("x", folder="f1"), "folders_error")
        self.assertEqual(self.send(space="sp3")[0]["state"], "running")

    # The queue

    def test_three_at_once_and_the_rest_later(self):
        self.group(1, 2, 3, 4, 5)
        results = self.send(folder="묶음")
        self.assertEqual([r["space"] for r in results], [f"sp{n}" for n in range(1, 6)])
        self.assertEqual([r["state"] for r in results], ["running"] * 3 + ["queued"] * 2)
        self.assertEqual([r["reason"] for r in results[3:]], ["capacity"] * 2)
        self.status("t1", "done")
        self.status("t2", "blocked", msg="approve")
        self.assertEqual(self.tick(), {"sp1": "done", "sp2": "waiting", "sp3": "running", "sp4": "running", "sp5": "queued"})

    def test_one_at_a_time_in_a_folder_however_it_is_written(self):
        (self.root / "w1/sub").mkdir()
        (self.root / "link").symlink_to(self.root / "w1")
        (self.root / "w12").mkdir()
        self.work(2, self.root / "link")
        self.work(3, self.root / "w1/sub")
        self.work(4, self.root)
        self.work(5, self.root / "w12")
        self.group(1, 2, 3, 4, 5)
        results = self.send(folder="f1")
        self.assertEqual([(r["state"], r["reason"]) for r in results], [("running", None)] + [("queued", "folder_busy")] * 4)
        self.status("t1", "done")
        self.assertEqual(self.tick(), {"sp1": "done", "sp2": "running", "sp3": "queued", "sp4": "queued", "sp5": "queued"})

    def test_a_blocked_one_holds_up_only_its_folder(self):
        self.person(self.root / "w1", state="working")
        self.send(space="sp1")
        self.assertEqual(self.send(space="sp2")[0]["state"], "running")
        (self.root / "w1/sub").mkdir()
        self.work(3, self.root / "w1/sub")
        self.assertEqual(self.send(space="sp3")[0]["reason"], "folder_busy")  # Behind the first one.

    def test_inside_goes_by_parts(self):
        self.assertFalse(inside(self.root / "w12", self.root / "w1"))
        self.assertTrue(inside("/no/such/x", "/no/such"))

    def test_waits_for_the_person_working_in_that_folder(self):
        (self.root / "w1/src").mkdir()
        person = self.person(self.root / "w1/src", state="working")
        self.assertEqual(self.send()[0]["reason"], "folder_busy")
        self.status(person, "blocked")
        self.assertEqual(self.tick(), {"sp1": "queued"})
        self.status(person, "done")
        self.assertEqual(self.tick(), {"sp1": "running"})
        self.assertIsNone(self.last()["reason"])

    def test_a_person_elsewhere_or_idle_does_not_hold_it_up(self):
        self.person(self.root, state="working", cwd=str(self.root / "w1"))
        self.person(self.root / "w1", state="idle")
        self.person(self.root / "w1", status=None)
        self.assertEqual(self.send()[0]["state"], "running")

    def test_a_sender_does_not_wait_for_itself(self):
        me = self.person(self.root / "w1", state="working")
        self.group(1, 2)
        self.sender = self.new_sender(me)
        self.assertEqual([(r["state"], r["reason"]) for r in self.send(folder="f1")], [("failed", "self_busy"), ("running", None)])
        self.status(me, "idle")
        self.assertEqual(self.tick(), {"sp1": "failed", "sp2": "running"})

    def test_a_queued_task_starts_without_its_first_process(self):
        person = self.person(self.root / "w1", state="working")
        result, = self.send()
        self.status(person, "idle")
        self.sender.reconcile()  # As the screens do.
        self.assertEqual((self.last()["state"], self.last()["started"]), ("queued", None))
        self.assertEqual(self.new_sender().wait([result["run"]], 0)[0]["state"], "running")

    def test_a_queued_task_goes_where_it_was_sent(self):
        person = self.person(self.root / "w1", state="working")
        self.send()
        self.work(1, self.root / "w3")
        self.assertEqual(self.send()[0]["state"], "running")
        self.status(person, "idle")
        self.tick()
        self.assertEqual([w["cwd"] for t, w in self.core.windows.items() if t != person], [str(self.root / "w3"), str(self.root / "w1")])

    def test_a_queued_task_whose_place_is_gone(self):
        def link(n):
            (self.root / "link").unlink()
            (self.root / "link").symlink_to(self.root / f"w{n}")
        ways = {
            "target_missing": lambda: self.core.open.pop(0),
            "target_missing ": lambda: self.core.open[0].update(made="/other"),
            "folder_missing": lambda: shutil.rmtree(self.root / "w1"),
            "folder_changed": lambda: link(2),
            "folder_unset": lambda: self.work(1, ""),
            "spaces_error": lambda: (self.store.home / "spaces.json").write_text("{"),
        }
        for reason, way in ways.items():
            with self.subTest(reason):
                shutil.rmtree(self.store.run_dir, ignore_errors=True)
                (self.store.home / "spaces.json").unlink(missing_ok=True)
                self.core.windows.clear()
                self.core.open = [self.core.space("sp1", "이름1"), self.core.space("sp2", "이름2")]
                (self.root / "w1").mkdir(exist_ok=True)
                if not (self.root / "link").is_symlink():
                    (self.root / "link").symlink_to(self.root / "w1")
                link(1)
                self.work(1, self.root / "link")
                person = self.person(self.root / "w1", state="working")
                self.assertEqual(self.send()[0]["state"], "queued")
                way()
                self.assertEqual(self.tick(), {"sp1": "failed"})
                self.assertEqual((self.last()["reason"], list(self.core.windows)), (reason.strip(), [person]))

    def test_core_away_keeps_the_queue(self):
        person = self.person(self.root / "w1", state="working")
        self.send()
        self.status(person, "idle")
        self.core.down = True
        self.assertEqual((self.tick(), self.last()["reason"]), ({"sp1": "queued"}, "core_unavailable"))
        self.core.down = False
        self.assertEqual(self.tick(), {"sp1": "running"})

    def test_cancel_only_before_it_starts(self):
        self.person(self.root / "w1", state="working")
        queued, = self.send(space="sp1")
        running, = self.send(space="sp2")
        with self.store.routine_lock(SENT):  # Someone else is starting tasks.
            result = self.sender.cancel(queued["run"])
        self.assertEqual((result["state"], result["reason"]), ("failed", "cancelled"))
        for run, code in ((queued["run"], "already_started"), (running["run"], "already_started"), ("x", "not_found")):
            with self.subTest(run), self.assertRaises(RoutineError) as caught:
                self.sender.cancel(run)
            self.assertEqual(caught.exception.code, code)
        self.assertEqual(self.tick(), {"sp1": "failed", "sp2": "running"})

    def test_a_task_cancelled_while_it_was_about_to_start(self):
        find = self.core.terminals
        def terminals(*args):
            for run in self.store.runs(SENT):
                if run["state"] == "queued":
                    self.sender.cancel(run["id"])
            return find(*args)
        with mock.patch.object(self.core, "terminals", terminals):
            self.assertEqual(self.send()[0]["reason"], "cancelled")
        self.assertEqual(self.core.windows, {})

    # Waiting for results

    def test_result_comes_back_and_the_tab_closes(self):
        self.naps = [lambda: (self.report("# 됐다"), self.status("t1", "done"))]
        result, = self.send(wait=540)
        self.assertEqual((result["state"], result["output"], result["output_source"], self.core.closed), ("done", "# 됐다", "result", ["t1"]))
        self.assertEqual(self.store.output(SENT, result["run"]), "# 됐다")

    def test_wait_running_out_leaves_the_work_going(self):
        began = self.now
        result, = self.send(wait=30)
        self.assertEqual((result["state"], self.core.interrupted), ("running", []))
        self.assertLess(self.now - began, 35)
        self.naps = [lambda: self.status("t1", "done")]
        results = self.sender.wait([result["run"]] * 2, 540)
        self.assertEqual(([r["state"] for r in results], len(self.core.closed)), (["done"], 1))

    def test_one_that_needs_the_person_does_not_end_the_wait(self):
        self.group(1, 2)
        self.naps = [lambda: self.status("t1", "blocked", msg="approve"), lambda: None, lambda: self.status("t2", "done")]
        results = self.send(folder="f1", wait=540)
        self.assertEqual([(r["state"], r["detail"]) for r in results], [("waiting", "approve"), ("done", "")])
        self.assertEqual(self.core.closed, ["t2"])

    def test_waiting_alone_comes_back_at_once(self):
        began = self.now
        self.naps = [lambda: self.status("t1", "blocked")]
        self.assertEqual(self.send(wait=540)[0]["state"], "waiting")
        self.assertLess(self.now - began, 30)

    def test_a_failure_in_one_space_does_not_stop_the_others(self):
        self.group(1, 2, 3)
        self.work(1, "")
        start = self.core.run
        def run(argv, cwd, labels):
            if labels["herdr.space"] == "sp2":
                raise CoreError("no claude", "spawn_failed")
            return start(argv, cwd, labels)
        with mock.patch.object(self.core, "run", run):
            results = [(r["state"], r["reason"]) for r in self.send(folder="f1")]
        self.assertEqual(results, [("failed", "folder_unset"), ("failed", "start_failed"), ("running", None)])

    def test_wait_for_an_unknown_run(self):
        for bad in ("20261226-090000-abcd", "../../x"):
            with self.subTest(bad), self.assertRaises(RoutineError) as caught:
                self.sender.wait([bad], 0)
            self.assertEqual(caught.exception.code, "not_found")

    # Following

    def test_is_not_done_too_early(self):
        self.send()
        self.status("t1", "idle", turn=0)
        self.report("벌써")
        self.assertEqual(self.tick(), {"sp1": "running"})
        self.status("t1", "done")
        self.assertEqual(self.tick(5), {"sp1": "running"})
        self.status("t1", "working")
        self.assertEqual(self.tick(), {"sp1": "running"})
        self.status("t1", "done")
        self.assertEqual((self.tick(14), self.tick(1), self.core.closed), ({"sp1": "running"}, {"sp1": "done"}, ["t1"]))

    def test_what_comes_after_the_last_turn_is_the_persons(self):
        after = {
            "another turn": lambda: self.status("t1", "done", turn=2), "a prompt": lambda: self.status("t1", "blocked", turn=2, msg="approve"),
            "an error": lambda: self.status("t1", "error", turn=2), "the end": lambda: self.core.windows["t1"].update(state="finished", turn=2),
            "another agent": lambda: self.core.windows["t1"].update(status={"state": "idle", "app": "codex"}, turn=0),
            "long work": lambda: [self.tick() for _ in range(3)],
        }
        for report in ("# 됐다", None):
            for name, way in after.items():
                with self.subTest(name, report=report), mock.patch.object(self.core, "read", side_effect=AssertionError):
                    self.core.windows.clear()
                    self.send(timeout_minutes=2)
                    if report:
                        self.report(report)
                    self.status("t1", "done")
                    self.tick(5)
                    self.status("t1", "working")
                    self.tick(8)
                    self.assertEqual(self.last()["state"], "running")
                    way()
                    self.tick(21)
                    run = self.last()
                    self.assertEqual([run[key] for key in ("state", "reason", "detail", "last_turn", "closing")],
                                     ["done", None, "window_kept", 1, False] if report else ["failed", "output_unavailable", "window_kept", 1, False])
                    self.assertEqual(self.store.output(SENT, run["id"]), report)
        self.assertEqual((self.core.closed, self.core.interrupted), ([], []))

    def test_two_turns_nobody_looked_between_are_not_both_its_own(self):
        for report in ("# 됐다", None):
            for saw_work in (False, True):
                for state, turn in (("done", 2), ("working", 2), ("blocked", 2), ("error", 3)):
                    with self.subTest(report=report, saw_work=saw_work, state=state), mock.patch.object(self.core, "read", side_effect=AssertionError):
                        self.core.windows.clear()
                        self.send(timeout_minutes=1)
                        if report:
                            self.report(report)
                        if saw_work:
                            self.status("t1", "working")
                            self.tick(7)
                            self.assertEqual(self.last()["state"], "running")
                        self.status("t1", state, turn=turn)
                        self.tick(70)
                        run = self.last()
                        self.assertEqual([run[key] for key in ("state", "reason", "detail", "last_turn", "closing")],
                                         ["done", None, "window_kept", 1, False] if report else ["failed", "output_unavailable", "window_kept", 1, False])
        self.assertEqual((self.core.closed, self.core.interrupted), ([], []))

    def test_a_tab_somebody_writes_or_goes_on_in_stays(self):
        for report in ("# 됐다", None):
            for name, draft, meanwhile in (("draft", "초안", lambda: None), ("goes on", "", lambda: self.status("t1", "working"))):
                with self.subTest(name, report=report):
                    self.core.windows.clear()
                    self.send()
                    if report:
                        self.report(report)
                    self.status("t1", "done")
                    self.core.draft, self.core.meanwhile = draft, meanwhile
                    self.tick()
                    run = self.last()
                    self.assertEqual([run[key] for key in ("state", "reason", "detail", "output_source", "closing")],
                                     ["done", None, "window_kept", "result", False] if report else ["failed", "output_unavailable", "window_kept", None, False])
                    self.assertEqual((self.store.output(SENT, run["id"]), self.core.closed), (report, []))

    def test_each_question_that_was_seen_gives_it_another_turn(self):
        for after, state in ((4, ["done", "", ["t1"]]), (5, ["done", "window_kept", []])):
            with self.subTest(after=after):
                self.core.windows.clear()
                self.core.closed.clear()
                self.send()
                for turn in (1, 2):
                    self.status("t1", "blocked", turn=turn, msg="approve")
                    self.tick()
                    self.assertEqual(self.last()["state"], "waiting")
                    self.status("t1", "working", turn=turn)
                    self.tick()
                    self.assertEqual(self.last()["state"], "running")
                self.report(f"{WAITING}\n어디에?")
                self.status("t1", "done", turn=3)
                self.tick()
                self.assertEqual(self.last()["state"], "waiting")
                self.report("# 됐다")
                self.status("t1", "done", turn=after)
                self.tick()
                self.assertEqual([self.last()["state"], self.last()["detail"], self.core.closed], state)

    def test_an_answer_that_came_at_once_belongs_to_the_task(self):
        self.send()
        self.report(f"{WAITING}\n어디에?")
        self.status("t1", "done")
        self.assertEqual(self.tick(5), {"sp1": "running"})
        self.status("t1", "working")
        self.tick(5)
        self.report("# 됐다")
        self.status("t1", "done", turn=2)
        self.assertEqual((self.tick(), self.core.closed, self.last()["last_turn"]), ({"sp1": "done"}, ["t1"], 2))

    def test_a_session_goes_on_after_the_task(self):
        person = self.person()
        self.send(in_session=True)
        self.status(person, "done", turn=4)
        self.tick(5)
        self.status(person, "done", turn=5)
        self.assertEqual((self.tick(5), self.last()["detail"], self.last()["output_source"]), ({"sp1": "done"}, "", "session"))

    def test_what_an_interrupt_leaves_is_looked_at_again(self):
        window = lambda **facts: self.core.windows["t1"].update(facts)
        ways = {
            "another agent": lambda: window(status={"state": "idle", "app": "codex"}, turn=1),
            "another terminal": lambda: window(created_ms=500, labels={}, turn=0),
            "work after it": lambda: window(turn=1), "a later turn": lambda: window(status={"state": "idle"}, turn=2), "core away": lambda: setattr(self.core, "down", True),
        }
        for fails in (True, False):
            for name, way in {**ways, "nothing": lambda: None, "it stopped": lambda: window(status={"state": "idle"}, turn=1)}.items():
                with self.subTest(name, fails=fails):
                    self.core.windows.clear()
                    self.send(timeout_minutes=1)
                    self.status("t1", "working", turn=0)
                    def interrupt(terminal):
                        way()
                        if fails:
                            raise CoreError("no reply")
                        return "stopped"
                    reads = []
                    with mock.patch.object(self.core, "interrupt", interrupt), mock.patch.object(self.core, "read", lambda *_: reads.append(1) or "화면"):
                        self.now += 62
                        self.sender.reconcile()
                    self.core.down = False
                    run = self.last()
                    if name in ways:
                        self.assertEqual((run["reason"], run["detail"], reads, self.store.output(SENT, run["id"])), ("timeout", "window_kept", [], None))
                    else:
                        self.assertEqual((run["reason"], run["detail"], reads), ("timeout", "no reply" if fails else "", [1]))
        self.assertEqual(self.core.closed, [])

    def test_a_question_waits_for_the_person(self):
        self.send(timeout_minutes=5)
        self.report(f"{WAITING}\n어느 채널에 올릴까요?\n")
        self.status("t1", "done")
        self.tick()
        for _ in range(9):
            self.tick()
        run = self.last()
        self.assertEqual((run["state"], run["detail"], self.core.closed), ("waiting", "어느 채널에 올릴까요?", []))
        self.assertIsNone(self.sender.wait([run["id"]], 0)[0]["output"])
        self.status("t1", "working")
        self.tick()
        self.assertEqual((self.last()["state"], self.last()["detail"]), ("running", ""))
        self.report("# 올렸다")
        self.status("t1", "done", turn=2)
        self.tick()
        result, = self.sender.wait([run["id"]], 0)
        self.assertEqual((result["state"], result["output"], self.core.closed), ("done", "# 올렸다", ["t1"]))

    def test_the_screen_stands_in_for_a_report_that_cannot_be_read(self):
        outside = self.root / "secret.txt"
        outside.write_text("비밀")
        for name, text in {"none": None, "empty": " \n", "bytes": b"\xff\xfe", "link": ""}.items():
            with self.subTest(name):
                self.send()
                run = self.last()
                if text is not None:
                    path = self.report(text)
                if name == "link":
                    path.unlink()
                    path.symlink_to(outside)
                self.status(run["terminal"], "done")
                self.tick()
                result, = self.sender.wait([run["id"]], 0)
                self.assertEqual((result["state"], result["output"], result["output_source"]), ("done", LAST, "screen"))
                self.core.windows["gap" + name] = {"state": "finished", "labels": {}}

    def test_without_an_output_it_failed_and_the_window_stays(self):
        self.send()
        self.status("t1", "done")
        with mock.patch.object(self.core, "read", side_effect=CoreError("no")):
            self.assertEqual(self.tick(), {"sp1": "failed"})
        self.assertEqual((self.last()["reason"], self.core.closed), ("output_unavailable", []))
        self.send()
        self.report("# 됐다")
        self.status("t2", "done")
        with mock.patch("herdr_extender.runner.write_atomic", side_effect=OSError("full")):
            self.tick()
        self.assertEqual((self.last()["reason"], self.core.closed), ("output_unavailable", []))

    def test_failed_and_timed_out_tabs_stay(self):
        self.send(timeout_minutes=1)
        self.tick()
        self.assertEqual(self.tick(), {"sp1": "failed"})
        self.tick()
        self.assertEqual((self.core.interrupted, self.core.closed, self.last()["reason"]), (["t1"], [], "timeout"))

    def test_ways_to_fail(self):
        ways = {
            "agent_error": lambda t: self.status(t, "error", msg="overloaded"),
            "agent_exited": lambda t: self.core.windows[t].update(state="finished"),
            "terminal_lost": lambda t: self.core.windows.pop(t),
            "terminal_lost ": lambda t: self.core.windows[t].update(labels={**self.core.windows[t]["labels"], "herdr-extender.run": "x"}),
            "terminal_lost  ": lambda t: self.core.windows[t].update(created_ms=1),
        }
        for reason, way in ways.items():
            with self.subTest(reason):
                self.core.windows.clear()
                self.send()
                self.status("t1", "done")
                way("t1")
                self.tick()
                self.assertEqual((self.last()["reason"], self.core.closed), (reason.strip(), []))

    def test_a_tab_the_person_moved_is_left_open(self):
        self.send()
        self.status("t1", "done")
        self.core.windows["t1"]["labels"] = {**self.core.windows["t1"]["labels"], "herdr.tab": "elsewhere"}
        self.assertEqual((self.tick(), self.core.closed, self.last()["closing"], self.last()["detail"]), ({"sp1": "done"}, [], False, "window_kept"))

    def test_trust_is_answered_once_for_claude(self):
        self.core.asks()
        self.naps = [lambda: None, lambda: self.status("t1", "working", 0), lambda: self.status("t1", "done")]
        self.assertEqual(self.send(wait=540)[0]["state"], "done")
        self.assertEqual(self.core.pressed, ANSWERED)
        self.core.pressed.clear()
        self.send(agent="codex")
        self.tick()
        self.send(space="sp2")
        window = self.last()["terminal"]
        self.status(window, "working", 0)
        self.tick()
        self.status(window, "blocked")
        self.assertEqual(self.tick()["sp2"], "waiting")
        self.assertEqual(self.core.pressed, [])

    def test_other_questions_are_the_persons(self):
        self.core.first = {"state": "blocked", "msg": "approve"}
        self.core.screen = " Do you want to proceed?\n ❯ 1. Yes\n"
        self.assertEqual(self.send(wait=540)[0]["state"], "waiting")
        self.assertEqual(self.core.pressed, [])

    # Starts that went wrong

    def test_a_starter_that_died_does_not_start_it_twice(self):
        start = self.core.run
        def dies(*args):
            start(*args)
            raise KeyboardInterrupt
        with mock.patch.object(self.core, "run", dies), self.assertRaises(KeyboardInterrupt):
            self.send()
        self.assertEqual((self.last()["phase"], self.last()["started"]), ("starting", None))
        self.assertEqual(self.tick(), {"sp1": "running"})
        self.assertEqual((list(self.core.windows), self.last()["terminal"], self.last()["phase"]), (["t1"], "t1", "active"))

    def test_a_start_nobody_confirmed_is_looked_for_and_given_up(self):
        with mock.patch.object(self.core, "run", side_effect=CoreError("timed out")) as run:
            self.assertEqual(self.send(wait=30)[0]["state"], "running")
            self.core.down = True
            self.tick(600)
            self.core.down = False
            # Only the time it could be looked for counts.
            self.assertEqual([self.tick(n)["sp1"] for n in (1, 25, 11)], ["running", "running", "failed"])
            self.assertEqual(self.last()["reason"], "start_unknown")
            self.tick()
            self.assertEqual(run.call_count, 1)
        self.assertEqual(self.send(space="sp1")[0]["state"], "running")

    def test_a_late_answer_is_found_by_its_labels(self):
        start = self.core.run
        def lost(*args):
            start(*args)
            raise CoreError("timed out")
        with mock.patch.object(self.core, "run", lost):
            self.assertEqual(self.send()[0]["state"], "running")
        self.core.windows["t9"] = {**self.core.windows["t1"], "labels": {"herdr-extender.routine": SENT}}
        self.tick()
        self.assertEqual((self.last()["terminal"], self.last()["phase"]), ("t1", "active"))

    def test_core_is_never_called_under_the_global_lock(self):
        def free(name):
            real = getattr(self.core, name)
            def call(*args, **options):
                with self.store.lock(wait=False) as mine:
                    self.assertTrue(mine, name)
                return real(*args, **options)
            return call
        for name in ("spaces", "terminals", "run", "get", "read", "close", "send", "keys"):
            setattr(self.core, name, free(name))
        self.naps = [lambda: self.status("t1", "done")]
        self.assertEqual(self.send(wait=540)[0]["state"], "done")
        self.person()
        self.assertEqual(self.send(in_session=True)[0]["state"], "running")

    # History

    def test_history_is_pruned_but_not_what_is_on(self):
        self.person(self.root / "w2", state="working")
        self.send(space="sp2")
        with mock.patch("herdr_extender.runner.KEEP_RUNS", 2):
            for _ in range(4):
                self.send()
                run = self.last()
                (self.store.run_dir / SENT / run["id"] / "extra").mkdir()
                self.status(run["terminal"], "done")
                self.tick()
            self.send()
            self.assertEqual([run["state"] for run in self.store.runs()], ["running", "done", "done", "done", "done", "queued"])
            self.now += 3600  # Until then whoever sent them may still ask.
            self.send(space="sp3")
        self.assertEqual([run["state"] for run in self.store.runs()], ["running", "running", "done", "done", "queued"])

    def test_a_routine_called_send_is_another_matter(self):
        self.send()
        routine = self.store.save({"name": "a", "target": "space:sp1", "folder": "/", "prompt": "p"}, "send")
        self.sender.delete(routine)
        self.assertEqual(len(self.store.runs(SENT)), 1)

    def test_one_unreadable_run_does_not_stop_the_rest(self):
        for name, content in {"a": "{", "b": '{"id": "b", "routine": "_sent", "state": "queued", "started": 1}',
                              "c": '{"id": "c", "routine": "_sent", "state": "running", "started": 1}'}.items():
            path = self.store.run_dir / SENT / name / "run.json"
            path.parent.mkdir(parents=True)
            path.write_text(content)
        self.assertEqual(self.send()[0]["state"], "running")

    # The person's own conversation

    def test_session_goes_to_the_one_idle_agent_there(self):
        self.assertEqual(self.send(in_session=True)[0]["reason"], "no_session")
        self.person(status=None)  # A plain shell.
        self.person(space="sp2")
        person = self.person()
        self.core.windows["hidden"] = {**self.core.windows[person]}  # In no tab of the space.
        self.send()  # Our own tab.
        self.core.open[0]["terminals"]["t5"] = self.core.windows["t5"]["labels"]["herdr.tab"]
        result, = self.send(in_session=True)
        self.assertEqual((result["state"], self.core.sent), ("running", [(person, "일한다")]))
        self.assertEqual(self.send(in_session=True)[0]["reason"], "session_busy")
        self.status(person, "working", turn=3)
        self.tick()
        self.assertEqual(self.sender.wait([result["run"]], 0)[0]["state"], "running")
        self.status(person, "done", turn=4)
        self.tick()
        with mock.patch.object(self.core, "read", side_effect=AssertionError):
            result, = self.sender.wait([result["run"]], 0)
        self.assertEqual((result["state"], result["output"], result["output_source"]), ("done", None, "session"))
        self.assertNotIn(person, self.core.closed)
        self.person()
        self.assertEqual(self.send(in_session=True)[0]["reason"], "ambiguous")

    def test_session_needs_no_work_folder_and_no_free_place(self):
        self.group(2, 3, 4)
        self.send(folder="f1")
        self.work(1, "")
        self.person()
        self.assertEqual(self.send(in_session=True)[0]["state"], "running")

    def test_session_that_is_busy_is_left_alone(self):
        person = self.person()
        for state in ("working", "blocked", "error", "done"):
            self.status(person, state)
            self.assertEqual(self.send(in_session=True)[0]["reason"], "session_busy")
        self.status(person, "idle")
        for kind, reason in {"status_mismatch": "session_busy", "blocked": "session_busy", "finished": "no_session", None: "delivery_unknown"}.items():
            with self.subTest(kind), mock.patch.object(self.core, "send", side_effect=CoreError("x", kind)):
                self.assertEqual(self.send(in_session=True)[0]["reason"], reason)
        self.assertEqual(self.core.sent, [])

    def test_session_that_never_takes_it_up(self):
        self.person()
        self.send(in_session=True)
        self.assertEqual(self.tick(59), {"sp1": "running"})
        self.assertEqual(self.tick(1), {"sp1": "failed"})
        self.assertEqual((self.last()["reason"], self.last()["started"], len(self.core.sent)), ("delivery_unknown", None, 1))

    def test_session_whose_sender_died(self):
        person = self.person()
        with mock.patch.object(self.core, "send", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.send(in_session=True)
        self.status(person, "working")  # Nobody knows whether that is the task.
        self.assertEqual(self.tick(), {"sp1": "running"})
        self.tick()
        self.assertEqual((self.tick(), self.last()["reason"]), ({"sp1": "failed"}, "delivery_unknown"))

    def test_session_is_never_touched(self):
        person = self.person()
        for name in ("read", "keys", "interrupt", "close", "remove"):
            setattr(self.core, name, mock.Mock(side_effect=AssertionError(name)))
        self.send(in_session=True, timeout_minutes=1)
        self.status(person, "blocked", msg="trust this folder", turn=4)
        self.assertEqual(self.tick(), {"sp1": "waiting"})
        self.status(person, "working", turn=4)
        for _ in range(3):
            self.tick()
        self.assertEqual(self.last()["reason"], "timeout")
        self.status(person, "idle", turn=9)
        self.send(in_session=True)
        self.status(person, "working", turn=9)
        self.tick()
        self.core.windows[person]["status"] = None  # Back to the shell.
        self.tick()
        self.assertEqual(self.last()["reason"], "agent_exited")


    # What is surely our window

    def test_a_tab_that_was_moved_is_not_interrupted(self):
        self.send(timeout_minutes=1)
        self.core.windows["t1"]["labels"] = {**self.core.windows["t1"]["labels"], "herdr.space": "sp2"}
        self.tick()
        self.tick()
        self.assertEqual((self.last()["reason"], self.last()["detail"], self.core.interrupted), ("timeout", "still_working", []))

    def test_session_only_where_the_tree_and_the_labels_agree(self):
        person = self.person()
        labels = self.core.windows[person]["labels"]
        for other in ({"herdr.space": "sp2"}, {"herdr.tab": "x"}):
            self.core.windows[person]["labels"] = {**labels, **other}
            self.assertEqual(self.send(in_session=True)[0]["reason"], "no_session")
        self.core.windows[person]["labels"] = labels
        take = self.store.routine_lock
        def slow(*args, **options):  # The tab goes while another process has the lock.
            self.core.open = [{**s, "terminals": {}} for s in self.core.open]
            return take(*args, **options)
        before = self.core.open
        with mock.patch.object(self.store, "routine_lock", slow):
            self.assertEqual(self.send(in_session=True)[0]["reason"], "no_session")
        self.core.open = before
        self.assertEqual((self.send(in_session=True)[0]["state"], self.last()["tab"], len(self.core.sent)), ("running", f"tb-{person}", 1))

    def test_session_needs_to_be_known_for_sure(self):
        person = self.person()
        def no_tab():
            self.core.open[0]["terminals"][person] = None
            self.core.windows[person]["labels"].pop("herdr.tab")
        for name, way in {"no time": lambda: self.core.windows[person].update(created_ms=None), "no tab": no_tab}.items():
            with self.subTest(name):
                way()
                self.assertEqual(self.send(in_session=True)[0]["reason"], "no_session")
        self.assertEqual((self.core.sent, self.store.broken_runs), ([], []))

    def test_session_is_looked_at_again_before_the_text_goes_out(self):
        ways = {
            "another terminal": lambda window: window.update(created_ms=8), "another agent": lambda window: window.update(status={"state": "idle", "app": "codex"}),
            "another tab": lambda window: window.update(labels={**window["labels"], "herdr.tab": "x"}), "gone": lambda window: self.core.windows.clear(),
            "core away": lambda window: setattr(self.core, "down", True),
        }
        for name, way in ways.items():
            with self.subTest(name):
                self.core.down = False
                self.core.windows.clear()
                self.core.open[0]["terminals"].clear()
                window, write = self.core.windows[self.person()], self.store.write_run
                def writes(run):
                    write(run)
                    way(window)
                with mock.patch.object(self.store, "write_run", writes):
                    result, = self.sender.send("일", space="sp1", in_session=True)
                run = self.store.run(SENT, result)
                self.assertEqual((run["state"], run["reason"], self.core.sent), ("failed", "core_failed" if name == "core away" else "no_session", []))

    def test_session_whose_agent_was_changed_is_over(self):
        person = self.person()
        self.send(in_session=True)
        self.status(person, "working", turn=3)
        self.tick()
        self.core.windows[person]["status"] = {"state": "working", "app": "codex"}
        self.assertEqual((self.tick(), self.last()["reason"], self.last()["detail"]), ({"sp1": "failed"}, "agent_exited", ""))

    def test_a_question_nobody_waited_for_is_answered_by_the_next_tick(self):
        self.core.asks()
        first, self.core.first = self.core.first, None
        self.sender.wait(self.sender.send("일", space="sp1"), 0)
        self.core.windows["t1"]["status"] = first
        self.tick(60)
        self.assertEqual(self.core.pressed, ANSWERED)

    def test_a_late_question_is_not_answered(self):
        self.core.asks()
        first, self.core.first = self.core.first, None
        self.send()
        self.core.windows["t1"]["status"] = first
        self.assertEqual((self.tick(TRUST_SECONDS + 1), self.core.pressed), ({"sp1": "waiting"}, []))

    def test_trust_in_a_start_of_the_tick(self):
        person = self.person(self.root / "w1", state="working")
        self.send()
        self.status(person, "idle")
        self.core.asks()
        self.sender.advance()
        self.sender.answer(SENT)
        self.assertEqual([keys for _, keys in self.core.pressed], [("down",), ("enter",)])

    # Batches

    def slow_first(self, change):
        """The first start takes long, and something changes meanwhile."""
        start = self.core.run
        def run(*args):
            made = start(*args)
            if len(self.core.windows) == 1:
                self.now += 35
                change()
            return made
        self.core.run = run

    def test_what_changed_during_a_start_counts(self):
        for change, expected in (
            (lambda: self.core.open.pop(1), ("failed", "target_missing")),
            (lambda: self.person(self.root / "w2", "sp3", "working"), ("queued", "folder_busy")),
        ):
            with self.subTest(expected):
                self.core.windows.clear()
                shutil.rmtree(self.store.run_dir, ignore_errors=True)
                self.core.open = [self.core.space(f"sp{n}", f"이름{n}") for n in range(1, 6)]
                self.group(1, 2)
                with mock.patch.object(self.core, "run", self.core.run):
                    self.slow_first(change)
                    results = [(r["state"], r["reason"]) for r in self.sender.wait(self.sender.send("일", folder="f1"), 60)]
                    self.assertEqual(results[1], expected)

    def test_a_space_listed_twice_gets_one_task(self):
        self.group(1)
        self.core.open.append(dict(self.core.open[0]))
        self.assertEqual(len(self.send(folder="f1")), 1)

    def test_clearing_the_folder_ends_what_waits_for_it(self):
        person = self.person(self.root / "w1", state="working")
        self.send()
        self.person(self.root / "w2", "sp2", "working")
        self.send(space="sp2")
        self.work(1, "")
        self.work(1, self.root / "w3")
        self.status(person, "idle")
        self.assertEqual(self.tick(), {"sp1": "failed", "sp2": "queued"})
        run = next(run for run in self.store.runs() if run["space"] == "sp1")
        self.assertEqual((run["reason"], run["ended"] is None, [t for t in self.core.windows if t.startswith("t")]), ("folder_unset", False, []))

    def clear(self, n):
        """Clears the folder and sets it again before anyone looks at the queue."""
        self.work(n, "")
        self.work(n, self.root / f"w{n}")

    def test_a_folder_changed_while_tasks_come_in(self):
        self.group(1, 2)
        (self.root / "w9").mkdir()
        def change():
            self.work(1, "")
            self.work(1, self.root / "w9")
        with mock.patch.object(self.sender, "_sender_folder", change):
            self.assertEqual([r["state"] for r in self.send(folder="f1")], ["running"] * 2)
        self.assertEqual([w["cwd"] for w in self.core.windows.values()], [str(self.root / name) for name in ("w9", "w2")])

    def test_a_folder_that_was_cleared_does_not_come_back(self):
        self.group(1, 2)
        sent = self.sender.send("일", folder="f1")
        self.clear(1)
        self.assertEqual([(r["state"], r["reason"]) for r in self.sender.wait(sent, 0)], [("failed", "folder_unset"), ("running", None)])
        self.assertEqual(self.send()[0]["state"], "running")  # What comes after it has the new one.

    def test_a_folder_cleared_at_the_last_moment(self):
        problem = self.sender._problem
        def slow(*args):
            found = problem(*args)
            self.clear(1)
            return found
        with mock.patch.object(self.sender, "_problem", slow):
            self.assertEqual((self.send()[0]["reason"], self.core.windows), ("folder_unset", {}))

    def test_a_cleared_folder_ends_what_waits_at_once(self):
        self.person(self.root / "w1", state="working")
        self.send()
        self.person(self.root / "w2", "sp2", "working")
        self.send(space="sp2")
        self.work(1, "")
        self.sender.drop_unset()
        self.assertEqual({r["space"]: (r["state"], r["reason"]) for r in self.store.runs()}, {"sp1": ("failed", "folder_unset"), "sp2": ("queued", "folder_busy")})

    def test_another_folder_does_not_end_what_waits(self):
        person = self.person(self.root / "w1", state="working")
        self.send()
        self.work(1, self.root / "w3")
        self.status(person, "idle")
        self.assertEqual((self.tick(), self.core.windows["t2"]["cwd"]), ({"sp1": "running"}, str(self.root / "w1")))

    def test_what_waits_does_not_push_out_results(self):
        self.send(space="sp2")
        done = self.last()["id"]
        self.status("t1", "done")
        self.tick()
        self.person(self.root / "w1", state="working")
        with mock.patch("herdr_extender.runner.KEEP_RUNS", 2):
            for _ in range(4):
                self.send()
        self.assertEqual(self.store.run(SENT, done)["state"], "done")

    def test_a_batch_comes_back_whole(self):
        for n in range(1, 6):
            self.work(n, "")
        self.group(1, 2, 3, 4, 5)
        with mock.patch("herdr_extender.runner.KEEP_RUNS", 2):
            sent = self.sender.send("일", folder="f1")
            self.new_sender().send("일", space="sp1")  # Another process.
            self.assertEqual([r["reason"] for r in self.sender.wait(sent, 0)], ["folder_unset"] * 5)

    def test_one_that_went_on_after_its_time_keeps_its_place(self):
        self.group(1, 2, 3, 4, 5)
        self.send(folder="f1", timeout_minutes=1)
        with mock.patch.object(self.core, "interrupt", return_value="still_working"):
            self.tick()
            states = self.tick()
        self.assertEqual(([states[f"sp{n}"] for n in range(1, 6)], len(self.core.windows)), (["failed"] * 3 + ["queued"] * 2, 3))
        self.assertEqual(self.send(space="sp1")[0]["reason"], "folder_busy")
        for n in (1, 2, 3):  # They ask something, by either way to count turns, and still aren't over.
            self.status(f"t{n}", "blocked", turn=n % 2)
        states = self.tick()
        self.assertEqual([states[f"sp{n}"] for n in (4, 5)], ["queued"] * 2)
        self.status("t2", "working", turn=0)
        self.status("t3", "working", turn=0)
        self.status("t1", "idle")
        self.assertEqual(self.tick()["sp4"], "running")
        self.status("t2", "idle")
        self.status("t2", "working")  # The person goes on in it.
        self.assertEqual(self.tick()["sp5"], "running")

    def test_a_wait_ends_in_time(self):
        self.group(1, 2, 3, 4, 5)
        start, given = self.core.run, []
        def slow(*args):
            given.append(self.core.until - self.now)
            self.now += 17
            return start(*args)
        with mock.patch.object(self.core, "run", slow):
            began = self.now
            results = self.sender.wait(self.sender.send("일", folder="f1"), 1)
        self.assertEqual(([r["state"] for r in results], self.now - began), (["running"] + ["queued"] * 4, 17))
        self.assertEqual((given, self.core.until), ([5], None))
        self.assertEqual(len([state for state in self.tick().values() if state == "running"]), 3)

    def test_the_time_to_wait_counts_from_the_start_of_the_command(self):
        for took, wait, state in ((4, 0, "running"), (6, 1, "queued"), (6, 60, "running")):
            with self.subTest(took=took, wait=wait):
                self.core.windows.clear()
                shutil.rmtree(self.store.run_dir, ignore_errors=True)
                began = self.now
                sent = self.sender.send("일", space="sp1")
                self.now += took
                result, = self.sender.wait(sent, wait, began)
                self.assertEqual((result["state"], self.now - began), (state, max(took, wait)))

    def test_the_time_is_up_before_a_slow_core_is_asked_again(self):
        core = Core("hc")
        core.until = None
        sender, given = Sender(self.store, core, "t0", lambda: self.now, clock=lambda: self.now), []
        with mock.patch.object(core, "spaces", side_effect=lambda: given.append(core.until) or self.core.spaces()), \
             mock.patch.object(core, "terminals", side_effect=lambda: given.append(core.until) or []):
            for wait, limit in ((0, 5), (60, 60)):
                given.clear()
                sender.limit(wait, self.now)
                sender.send("일", space="sp1")
                self.assertEqual(given, [self.now + limit] * 2)

    def test_a_text_on_its_way_to_a_session_is_not_cut_short(self):
        self.person()
        send, given = self.core.send, []
        self.sender.limit(0, self.now)
        with mock.patch.object(self.core, "send", lambda *args: given.append(self.core.until) or send(*args)):
            self.sender.send("일", space="sp1", in_session=True)
        self.assertEqual((given, self.core.until), ([None], self.now + 5))

    def test_a_wait_looks_at_no_more_than_there_is_time_for(self):
        self.group(1, 2, 3)
        sent = [r["run"] for r in self.send(folder="f1")]
        for n in (1, 2, 3):
            self.status(f"t{n}", "done")
            self.report("# 됐다", self.store.run(SENT, sent[n - 1]))
        self.now += 60
        get, looked = self.core.get, []
        def slow(terminal):
            looked.append(terminal)
            self.now += 4.05
            return get(terminal)
        with mock.patch.object(self.core, "get", slow):
            self.sender.wait(sent, 1)
        self.assertEqual((len(looked), self.core.closed), (3, []))  # The last one is where the time is up.
        self.assertEqual(self.tick(), {f"sp{n}": "done" for n in (1, 2, 3)})
        self.assertEqual(sorted(self.core.closed), ["t1", "t2", "t3"])

    def test_no_time_left_is_no_trouble_of_the_core(self):
        person = self.person(self.root / "w1", state="working")
        self.send()
        self.status(person, "idle")
        spaces = self.core.spaces
        for late in (lambda: self.fail_late(), lambda: (spaces(), self.pass_time())[0]):
            with mock.patch.object(self.core, "spaces", late):
                result, = self.sender.wait([self.last()["id"]], 0)
            self.assertEqual((result["state"], result["reason"], list(self.core.windows)), ("queued", "folder_busy", [person]))
        self.assertEqual(self.tick(), {"sp1": "running"})

    def pass_time(self):
        self.now += 6

    def fail_late(self):
        self.pass_time()
        raise CoreError("timed out")

    def test_a_screen_there_was_no_time_for_is_read_later(self):
        self.send()
        self.status("t1", "done")
        self.now += 60
        with mock.patch.object(self.core, "read", lambda *_: self.fail_late()):
            self.assertEqual(self.sender.wait([self.last()["id"]], 0)[0]["state"], "running")
        self.assertEqual((self.tick(), self.last()["output_source"]), ({"sp1": "done"}, "screen"))

    def test_an_interrupt_is_not_begun_without_time_nor_repeated(self):
        self.send(timeout_minutes=1)
        self.tick(50)
        self.now += 50
        get = self.core.get
        with mock.patch.object(self.core, "get", lambda terminal: (get(terminal), self.pass_time())[0]):
            self.assertEqual(self.sender.wait([self.last()["id"]], 0)[0]["state"], "running")
        self.assertEqual(self.core.interrupted, [])
        with mock.patch.object(self.core, "read", lambda *_: self.fail_late()):
            result, = self.sender.wait([self.last()["id"]], 0)
        self.assertEqual((result["reason"], self.core.interrupted), ("timeout", ["t1"]))

    def test_a_wrong_wait_starts_nothing(self):
        person = self.person(self.root / "w1", state="working")
        run = self.send()[0]["run"]
        self.status(person, "idle")
        with self.assertRaises(RoutineError):
            self.sender.wait([run, "20261226-090000-abcd"], 0)
        self.assertEqual(self.last()["state"], "queued")

    # Turns

    def test_a_question_stays_until_there_is_a_new_turn(self):
        self.send()
        path = self.report(f"{WAITING}\n어디에?")
        self.status("t1", "done")
        self.tick()
        path.unlink()
        self.assertEqual((self.tick(), self.last()["detail"], self.core.closed), ({"sp1": "waiting"}, "어디에?", []))
        self.report("# 됐다")
        self.assertEqual(self.tick(), {"sp1": "waiting"})
        self.status("t1", "done", turn=2)
        self.assertEqual((self.tick(), self.core.closed), ({"sp1": "done"}, ["t1"]))

    def test_a_question_comes_back_when_its_turn_only_paused(self):
        self.send(timeout_minutes=5)
        self.report(f"{WAITING}\n어디에?")
        self.status("t1", "done")
        self.tick()
        self.status("t1", "working")
        self.assertEqual((self.tick(), self.last()["detail"]), ({"sp1": "running"}, ""))
        self.status("t1", "idle")
        self.assertEqual((self.tick(), self.last()["detail"]), ({"sp1": "waiting"}, "어디에?"))
        worked = self.last()["worked"]
        for _ in range(10):
            self.assertEqual(self.tick(), {"sp1": "waiting"})
        self.assertEqual(self.last()["worked"], worked)

    def test_each_turn_settles_by_itself(self):
        self.send()
        def done(turn):
            self.core.windows["t1"].update(status={"state": "done"}, turn=turn, status_ms=None)
        self.report(f"{WAITING}\n어디에?")
        done(1)
        self.tick(1)
        self.report("# 됐다")
        done(2)
        self.assertEqual([self.tick(n)["sp1"] for n in (16, 14, 1)], ["running", "running", "done"])

    # Broken files and answers

    def test_an_agent_at_work_nobody_knows_where_holds_up_all(self):
        person = self.person("", state="working", cwd="")
        self.assertEqual([(r["state"], r["reason"]) for r in self.send()], [("queued", "core_unavailable")])
        self.assertEqual(list(self.core.windows), [person])
        self.status(person, "idle")  # Now it's in nobody's way.
        self.assertEqual(self.tick(), {"sp1": "running"})

    def test_two_windows_that_look_like_the_start_are_left_alone(self):
        start = self.core.run
        def twice(*args):
            start(*args)
            start(*args)
            raise CoreError("timed out")
        with mock.patch.object(self.core, "run", twice):
            self.send()
        self.assertEqual((self.tick(), self.tick(30), self.last()["terminal"]), ({"sp1": "running"}, {"sp1": "running"}, None))
        self.assertEqual((self.tick(30), self.last()["reason"], self.last()["terminal"]), ({"sp1": "failed"}, "start_unknown", None))
        self.assertEqual((self.core.closed, self.core.interrupted, self.core.pressed), ([], [], []))

    def test_a_broken_run_does_not_stop_the_others(self):
        self.send()
        good = self.last()
        for n, facts in enumerate(({"seq": "9"}, {"seen": "x"}, {"turn": None})):
            run = {**good, "id": f"20261226-090000-000{n}", **facts}
            (self.store.run_dir / SENT / run["id"]).mkdir()
            self.store.write_run(run)
        self.status("t1", "done")
        self.now += 60
        result, = self.sender.wait([good["id"]], 0)
        self.assertEqual((result["state"], self.send()[0]["state"]), ("done", "running"))
        self.store.runs()
        self.assertEqual(len(self.store.broken_runs), 3)

    def test_a_broken_work_folder_starts_nothing(self):
        person = self.person(self.root / "w1", state="working")
        self.send()
        path = self.store.home / "spaces.json"
        data = json.loads(path.read_text())
        data["sp1"]["folder"] = [data["sp1"]["folder"]]
        path.write_text(json.dumps(data))
        self.assertEqual(self.refused("x", space="sp1"), "spaces_error")
        self.status(person, "idle")
        self.assertEqual((self.tick(), self.last()["reason"]), ({"sp1": "failed"}, "spaces_error"))


if __name__ == "__main__":
    unittest.main()
