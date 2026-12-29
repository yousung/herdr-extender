import shutil
import tempfile
import unittest
import zlib
from unittest import mock

from herdr_extender.store import BOT, OPEN, RUN, SENT, RoutineError, Store

ROUTINE = {"name": "점검", "target": "space:sp1", "folder": "~/x", "prompt": "일한다"}


def rid(name):
    """The id of the run a test calls that."""
    return f"20261226-090000-{zlib.crc32(name.encode()) & 0xffff:04x}"


def past(run="r", routine="r", state="done", **facts):
    """A run as every version has written it."""
    base = {"id": run if RUN.match(run) else rid(run), "routine": routine, "name": "a", "trigger": "manual", "state": state, "reason": None, "detail": "", "terminal": None,
            "started": 1, "ended": None if state in OPEN else 1, "seen": 1, "worked": 0, "turn": 0}
    return {**base, **{SENT: SENT_FACTS, BOT: BOT_FACTS}.get(routine, {}), **facts}


SENT_FACTS = {
    "kind": "send", "bot": None, "bot_name": None, "agent": "claude", "timeout_minutes": 60, "owned": True, "phase": None, "queued_at": 1,
    "output_source": None, "closing": False, "seq": 1, "space": "sp1", "space_name": "a", "made": "/", "folder": "/", "real": "/",
}


BOT_FACTS = {
    "kind": "bot_job", "bot": "b-1", "bot_name": "a", "job": "memory", "agent": "claude", "timeout_minutes": 20, "owned": True, "phase": None, "queued_at": 1,
    "output_source": None, "outcome": None, "closing": False, "folder": "/", "real": "/",
}


class StoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)

    def test_round_trip_keeps_awkward_text(self):
        prompt = '첫 줄 "따옴표" \\ 백슬래시\n---\nname: 가짜\n\n  들여쓰기 # 샵\n끝'
        routine = self.store.save({**ROUTINE, "name": '이름: "콜론" #1', "args": "--model 'a b'", "prompt": prompt, "allow": ["Bash(git *)"]})
        found = self.store.get(routine)
        self.assertEqual(found["prompt"], prompt)
        self.assertEqual(found["name"], '이름: "콜론" #1')
        self.assertEqual(found["args"], "--model 'a b'")
        self.assertEqual(found["allow"], ["Bash(git *)"])
        self.assertEqual(found["permission"], "full")

    def test_hand_written_file_without_quotes(self):
        self.store.routine_dir.mkdir(parents=True)
        (self.store.routine_dir / "hand.md").write_text(
            "---\nname: 손으로 쓴 것\nschedule: 0 9 * * *\ntarget: space:sp1\nfolder: ~/x\nenabled: false\n---\n할 일\n")
        found = self.store.get("hand")
        self.assertEqual((found["name"], found["schedule"], found["enabled"]), ("손으로 쓴 것", "0 9 * * *", False))

    def test_one_broken_file_does_not_hide_the_others(self):
        good = self.store.save(ROUTINE)
        (self.store.routine_dir / "broken.md").write_text("no front matter")
        (self.store.routine_dir / "late.md").write_text("---\nname: x\nschedule: 99 * * * *\ntarget: space:a\nfolder: /\n---\nx")
        (self.store.routine_dir / "이름.md").write_text("x")
        found = {r["id"]: r for r in self.store.routines()}
        self.assertNotIn("error", found[good])
        self.assertEqual(found["broken"]["error"], "bad_file")
        self.assertEqual(found["late"]["error"], "bad_schedule")
        self.assertEqual(found["이름"]["error"], "bad_id")

    def test_rejects_bad_values(self):
        for change in ({"name": " "}, {"prompt": ""}, {"target": "sp1"}, {"target": "space:"}, {"folder": ""}, {"agent": "x"},
                       {"permission": "root"}, {"enabled": "yes"}, {"timeout_minutes": 0}, {"schedule": "daily"}, {"allow": [1]},
                       {"args": "--append-system-prompt don't"}, {"folder": "work/app"}, {"folder": "~nobody-here/x"}, {"folder": "/a\nb"}):
            with self.subTest(change), self.assertRaises(RoutineError):
                self.store.save({**ROUTINE, **change})
        self.assertEqual(self.store.routines(), [])

    def test_toggle_keeps_the_rest(self):
        routine = self.store.save({**ROUTINE, "args": "--model sonnet"})
        self.store.set_enabled(routine, False)
        found = self.store.get(routine)
        self.assertEqual((found["enabled"], found["args"], found["prompt"]), (False, "--model sonnet", "일한다"))

    def test_edits_leave_the_rest_of_the_file_alone(self):
        self.store.routine_dir.mkdir(parents=True)
        real = self.store.home / "elsewhere.md"
        real.write_text("---\n# 내 메모\nname: 손으로\nmine: 1\ntarget: space:sp1\nfolder: ~/x\n---\n할 일\n")
        link = self.store.routine_dir / "hand.md"
        link.symlink_to(real)
        self.store.set_enabled("hand", False)
        self.store.save({"name": "새 이름", "prompt": "새 일"}, "hand")
        self.assertTrue(link.is_symlink())
        self.assertEqual(
            real.read_text(),
            '---\n# 내 메모\nname: "새 이름"\nmine: 1\ntarget: space:sp1\nfolder: ~/x\nenabled: false\n---\n새 일\n')

    def test_line_endings_stay(self):
        self.store.routine_dir.mkdir(parents=True)
        path = self.store.routine_dir / "hand.md"
        path.write_bytes("---\r\nname: a\r\ntarget: space:s\r\nfolder: /\r\n---\r\n할\r\n일\r\n".encode())
        self.store.set_enabled("hand", False)
        self.assertEqual(path.read_bytes().decode(), "---\r\nname: a\r\ntarget: space:s\r\nfolder: /\r\nenabled: false\r\n---\r\n할\r\n일\r\n")

    def test_ids_cannot_leave_the_folder(self):
        for bad in ("../x", "a/b", "", ".hidden"):
            with self.subTest(bad), self.assertRaises(RoutineError):
                self.store.delete(bad)
        with self.assertRaises(RoutineError):
            self.store.output_path("ok", "../../x")

    def test_runs_that_cannot_be_read_are_left_out(self):
        elsewhere = b'{"id": "x", "routine": "../..", "state": "done", "started": 1}'
        for name, content in {"a": b"\xff", "b": b"[]", "c": b'{"id": "c"}', "d": b"{", "f": elsewhere}.items():
            path = self.store.run_dir / "r" / name / "run.json"
            path.parent.mkdir(parents=True)
            path.write_bytes(content)
        self.store.write_run(past("e"))
        self.assertEqual([run["id"] for run in self.store.runs()], [rid("e")])
        self.assertEqual({path.split("/")[-2] for path in self.store.broken_runs}, {"a", "b", "c", "d", "f"})

    def test_a_run_with_a_field_missing_or_odd_is_broken(self):
        starting, active = {"phase": "starting", "claimed_at": 1, "tab": "tb"}, {"phase": "active", "terminal": "t1"}
        good = [
            past("a"), past("b", state="running", terminal="t1"), past("c", closing=True, terminal="t1", last_turn=1), past("d", SENT, "queued", started=None),
            past("e", SENT, "running", **starting, trust=True), past("f", SENT, "waiting", **active, created_ms=None, asked=1, trust=None),
            past("g", SENT, "running", phase="starting", claimed_at=1, owned=False, terminal="t1", sent_at=None),
            past("h", BOT, "running", phase="starting", claimed_at=1), past("j", BOT, "skipped"), past("i", BOT, notice={"type": "done", "created_at": 1, "suppressed": False}, before=None),
        ]
        for run in good:
            self.store.write_run(run)
        ids = {rid(name) for name in "abcdefghij"}
        self.assertEqual(({run["id"] for run in self.store.runs()}, self.store.broken_runs), (ids, []))
        gone = object()
        odd = [
            past(reason=gone), past(seen="1"), past(worked=None), past(turn="0"), past(started="1"), past(name=1), past(detail=None), past(terminal=5),
            past(state="running"), past(closing=True, terminal="t1"), past(closing=1), past(setup="x"), past(created_ms="1"), past(turn=True),
            *(past("r", SENT, "queued", **{key: value}) for key, value in {
                "seq": "1", "queued_at": "x", "owned": None, "timeout_minutes": "5", "space": gone, "space_name": gone, "agent": 1, "real": gone, "output_source": gone}.items()),
            past("r", SENT, "running", **{**starting, "claimed_at": gone}), past("r", SENT, "running", **{**starting, "tab": gone}),
            past("r", SENT, "running", **{**active, "terminal": None}),
            *(past("r", BOT, "queued", **facts) for facts in ({"bot": None}, {"job": gone}, {"notice": 1}, {"notice": {"type": "done"}}, {"outcome": 1}, {"real": gone})),
            # What doesn't go together, or that kind of run never says.
            past(state="running", terminal="t1", phase="starting"), past(state="queued"), past(state="odd"), past(ended=None), past(state="running", terminal=""),
            past(state="waiting", closing=True, terminal="t1", last_turn=1), past("r", SENT, "skipped"), past("r", SENT, "queued", phase="active"),
            past("r", SENT, "running", terminal="t1"), past("r", SENT, "waiting", **{**starting, "terminal": "t1"}),
            past("r", BOT, notice={"type": "odd", "created_at": 1, "suppressed": False}),
        ]
        for run in odd:
            with self.subTest({key: value for key, value in run.items() if value != past("r", run["routine"]).get(key)}):
                self.store.write_run({key: value for key, value in run.items() if value is not gone})
                self.assertIsNone(self.store.run(run["routine"], rid("r")))
                self.assertEqual(({run["id"] for run in self.store.runs()}, len(self.store.broken_runs)), (ids, 1))
                shutil.rmtree(self.store.run_dir / run["routine"] / rid("r"))

    def test_a_run_whose_id_is_none_is_broken(self):
        for name in ("x", "20261226-090000-ABCD", "20261226-090000-abcd-2"):
            self.store.write_run({**past(), "id": name})
        self.assertEqual((self.store.runs(), len(self.store.broken_runs)), ([], 3))

    def test_what_is_wrong_in_the_state_is_left_out(self):
        path = self.store.home / "state.json"
        self.assertEqual(self.store.state(), {})
        for text, good in {
            '{"tick": "2026-12-26T09:00:00", "minute": 5.0}': {"tick": "2026-12-26T09:00:00", "minute": 5.0}, '{"tick": "some time", "minute": 5}': {"minute": 5},
            '{"tick": 5, "minute": "5"}': {}, '{"tick": "2026-12-26T09:00:00+09:00"}': {}, '{"tick": null, "minute": null}': {}, "[]": {}, "{": {}, "5": {}, "\udcff": {},
        }.items():
            with self.subTest(text):
                path.write_bytes(text.encode("utf-8", "surrogateescape"))
                self.assertEqual(self.store.state(), good)

    def test_ids_of_runs_are_never_shared(self):
        with mock.patch("herdr_extender.store.secrets.token_hex", side_effect=["aaaa", "aaaa", "bbbb"]):
            self.assertEqual([self.store.new_run("r", 0)[-4:] for _ in range(2)], ["aaaa", "bbbb"])

    def test_runs_without_a_start_count_from_when_they_came(self):
        for run, times in {"a": {"started": 5}, "b": {"started": None, "queued_at": 7}, "c": {"started": 9, "queued_at": 1}}.items():
            self.store.write_run(past(run, SENT, **times))
        self.assertEqual([run["id"] for run in self.store.runs()], [rid(name) for name in "cba"])

    def test_output(self):
        run = "20261226-090000-abcd"
        self.assertIsNone(self.store.output(SENT, run))
        path = self.store.output_path(SENT, run)
        path.parent.mkdir(parents=True)
        path.write_text(" \n")
        self.assertIsNone(self.store.output(SENT, run))
        path.write_text("화면")
        self.assertEqual(self.store.output(SENT, run), "화면")
        path.unlink()
        path.mkdir()
        with self.assertRaises(RoutineError):
            self.store.output(SENT, run)
