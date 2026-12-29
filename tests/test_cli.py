import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from herdr_extender import cli
from herdr_extender.store import BOT, SENT, Store
from tests.test_bots import SETTINGS
from tests.test_store import past, rid

ROOT = Path(__file__).resolve().parent.parent
CRONTAB = """#!/bin/sh
f="$FAKE_CRONTAB"
case "$1" in
  -l) [ -f "$f" ] && cat "$f" || { echo "crontab: no crontab for me" >&2; exit 1; } ;;
  -r) rm "$f" ;;
  -) cat > "$f" ;;
esac
"""

HC = """#!/usr/bin/env python3
import json, os, sys
not_found = json.dumps({"error": {"kind": "not_found", "message": "no terminal"}})
here = os.path.dirname(sys.argv[0])
facts = json.load(open(here + "/hc.json"))
if sys.argv[1] == "connect":
    asked = json.loads(sys.stdin.readline())["method"]
    print(json.dumps({"id": 1, "result": {"value": facts} if asked == "doc.get" else facts}))
elif sys.argv[1] == "run":
    json.dump(sys.argv, open(here + "/hc.ran", "w"))
    print('{"address": "t1"}')
else:
    sys.exit(not_found)
"""


class CliTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "bin").mkdir()
        fake = self.root / "bin/crontab"
        fake.write_text(CRONTAB)
        fake.chmod(0o755)
        self.crontab = self.root / "crontab.txt"
        self.env = {
            **os.environ, "PATH": f"{self.root}/bin:{os.environ['PATH']}", "FAKE_CRONTAB": str(self.crontab),
            "HERDR_EXTENDER_HOME": str(self.root / "home"), "HOME": str(self.root), "HERDR_EXTENDER_HC": "/usr/bin/false",
        }
        self.env.pop("HC_TERMINAL_ID", None)  # The one the tests run in.

    def call(self, *args):
        done = subprocess.run([ROOT / "bin/herdr-extender", *args], capture_output=True, text=True, env=self.env)
        return done.returncode, json.loads(done.stdout)

    def test_create_is_paused_and_save_is_on(self):
        data = json.dumps({"name": "a", "target": "space:s", "folder": "/", "prompt": "p", "enabled": True})
        made, saved = self.call("create", data)[1]["id"], self.call("save", data)[1]["id"]
        found = {r["id"]: r for r in self.call("list")[1]["routines"]}
        self.assertFalse(found[made]["enabled"])
        self.assertIsNone(found[made]["next_run"])
        self.assertTrue(found[saved]["enabled"])
        self.assertGreater(found[saved]["next_run"], 0)

    def test_errors_are_codes(self):
        self.assertEqual(self.call("run", "nope"), (1, {"error": "not_found", "detail": "nope"}))
        self.assertEqual(self.call("save", "{")[1]["error"], "bad_json")
        self.assertEqual(self.call("save", "{}")[1]["error"], "bad_field")

    def test_list_works_without_the_core(self):
        code, found = self.call("list")
        self.assertEqual((code, found["routines"], found["spaces"]), (0, [], []))
        self.assertIsNotNone(found["core_error"])

    def test_crontab_line_comes_and_goes(self):
        mine = "# mine\n5 4 * * * /bin/echo 50\\% done\n"
        self.crontab.write_text(mine)
        self.assertTrue(self.call("cron", "install")[1]["cron"])
        self.call("cron", "install")
        text = self.crontab.read_text()
        self.assertTrue(text.startswith(mine))
        self.assertEqual(text.count("# herdr-extender"), 1)
        self.assertFalse(self.call("cron", "remove")[1]["cron"])
        self.assertEqual(self.crontab.read_text(), mine)

    def test_nothing_is_accepted_once_the_command_is_gone(self):
        self.queue()
        routine = self.call("save", json.dumps({"name": "a", "target": "space:s2", "folder": "/", "prompt": "p"}))[1]["id"]
        command, run = self.root / "herdr-extender", self.call("runs")[1]["runs"][0]["id"]
        self.env["HERDR_EXTENDER_COMMAND"] = str(command)
        for there, wanted in ((False, "removing"), (True, None)):
            command.touch() if there else None
            for args in (["send", "s2", "일"], ["run", routine], ["run-scheduled", routine], ["tick"], ["wait", run]):
                with self.subTest(args, there=there):
                    self.assertEqual(self.call(*args)[1].get("error"), wanted)
        command.unlink()
        self.assertEqual(self.call("unfinished")[0], 0)  # install.sh and the screens still get their answers.
        self.assertEqual(self.call("cron", "status")[0], 0)

    def test_cron_status(self):
        self.assertEqual(self.call("cron", "status"), (0, {"on": False}))
        self.call("cron", "install")
        self.assertEqual(self.call("cron", "status"), (0, {"on": True}))
        ours = self.crontab.read_text()
        self.crontab.write_text("# " + ours + ours.replace("* * * * * /", "* * * * * /elsewhere/"))
        self.assertEqual(self.call("cron", "status"), (0, {"on": False}))
        (self.root / "bin/crontab").write_text("#!/bin/sh\necho not allowed >&2\nexit 1\n")
        self.assertEqual(self.call("cron", "status"), (1, {"error": "cron_failed", "detail": "not allowed"}))
        with mock.patch.object(cli.subprocess, "run", side_effect=FileNotFoundError("crontab")), self.assertRaises(cli.RoutineError) as caught:
            cli.crontab_lines()
        self.assertEqual(caught.exception.code, "cron_failed")

    def test_empty_crontab_is_left_as_none(self):
        self.call("cron", "install")
        self.call("cron", "remove")
        self.assertFalse(self.crontab.exists())

    def core(self, **facts):
        """A herdr-core with these spaces; it notes each run it is asked for."""
        hc = self.root / "hc"
        hc.write_text(HC)
        hc.chmod(0o755)
        (self.root / "hc.json").write_text(json.dumps({"spaces": [], "terminals": [], **facts}))
        self.env["HERDR_EXTENDER_HC"] = str(hc)

    def test_only_our_whole_line_is_ours(self):
        self.call("cron", "install")
        ours = self.crontab.read_text()
        others = ["1 2 * * * echo a\u2028b\x0cc\n", "PATH=/x\n", "# " + ours, "* * * * * /elsewhere/herdr-extender tick >/dev/null 2>&1 # herdr-extender\n", "# note # herdr-extender\n"]
        mine = "".join(others)
        self.crontab.write_text(others[0] + ours + "".join(others[1:]))
        self.assertTrue(self.call("cron", "install")[1]["cron"])
        self.assertEqual(self.crontab.read_text(), others[0] + ours + "".join(others[1:]))
        self.assertFalse(self.call("cron", "remove")[1]["cron"])
        self.assertEqual(self.crontab.read_text(), mine)
        self.assertFalse(self.call("list")[1]["cron"])

    def test_an_update_leaves_a_line_turned_off(self):
        self.call("cron", "install")
        self.crontab.write_text("# " + self.crontab.read_text())
        self.assertFalse(self.call("cron", "install", "--keep-off")[1]["cron"])
        self.assertTrue(self.call("cron", "install")[1]["cron"])
        self.crontab.unlink()
        self.assertTrue(self.call("cron", "install", "--keep-off")[1]["cron"])

    def test_a_crontab_changed_in_between_is_read_again(self):
        reads = [["a"], ["a", "b"], ["a", "b"], ["a", "b"]]
        with mock.patch.object(cli, "crontab_lines", lambda: reads.pop(0)), mock.patch.object(cli, "write_crontab") as write:
            cli.set_cron(True, "x")
        write.assert_called_once_with(["a", "b", cli.tick_line("x")])

    def folders(self, data):
        config = self.root / ".config/herdr-space-folders.json"
        config.parent.mkdir(exist_ok=True)
        config.write_text(json.dumps(data))

    def test_bots_come_and_go(self):
        code, made = self.call("bot-save", '{"name": "총괄"}', "--language", "ko")
        bot, home = made["id"], str(self.root / "home/bots" / made["id"])
        shown = {"id": bot, "name": "총괄", **SETTINGS, "language": "ko", "folder": home, "space": None, "space_error": None, "argv": ["claude", "--dangerously-skip-permissions"],
                 "next": {"look_around": None, "memory": None}, "last": {"look_around": None, "memory": None}, "unread": 0}
        code, found = self.call("bots")
        self.assertEqual((code, found["bots"], found["spaces"], found["cron"], found["home"]), (0, [shown], [], False, str(self.root / "home")))
        self.assertIsNotNone(found["core_error"])
        pane = lambda t: [{"root": {"content": {"terminal": t}}}]
        doc = [{"id": "s1", "name": "총괄", "folder": home, "tabs": pane("t1")}, {"id": "s2", "name": "블로그", "folder": "/", "tabs": pane("t2")}]
        terminals = [{"address": "t1", "cwd": "/", "foreground": {"cwd": "/tmp"}}, {"address": "t2", "cwd": home, "foreground": {"cwd": home}}]
        self.core(spaces=doc, terminals=terminals)
        self.folders({"list": [{"id": "f", "name": "묶음", "color": "ansi4"}], "of": {"s2": "f", "s1": "f"}})
        self.assertEqual(self.call("space-folder", "블로그", str(self.root)), (0, {"id": "s2"}))
        found = self.call("bots")[1]
        self.assertEqual(found["bots"], [{**shown, "space": "s1"}])
        self.assertEqual(found["spaces"], [
            {"id": "s1", "name": "총괄", "made": home, "current_folder": "/tmp", "folder": "/tmp", "work_folder": "", "bot": bot, "folder_id": None},
            {"id": "s2", "name": "블로그", "made": "/", "current_folder": home, "folder": home, "work_folder": str(self.root), "bot": None, "folder_id": "f"}])
        self.assertEqual(found["folders"], [{"id": "f", "name": "묶음", "color": "ansi4", "spaces": ["s2"]}])
        self.assertEqual([found[key] for key in ("core_error", "folders_error", "spaces_error")], [None] * 3)
        self.assertEqual(self.call("list")[1]["spaces"], found["spaces"])
        self.core(spaces=[*doc, {**doc[0], "id": "s3"}], terminals=terminals)
        found = self.call("bots")[1]["bots"][0]
        self.assertEqual((found["space"], found["space_error"]), (None, "ambiguous"))
        self.assertEqual(self.call("bot-delete", bot), (0, {"id": bot}))
        self.assertEqual(self.call("bots")[1]["bots"], [])

    def test_errors_of_the_new_commands_are_codes(self):
        self.assertEqual(self.call("bot-save", "[]")[1]["error"], "bad_json")
        self.assertEqual(self.call("bot-save", "{}")[1]["error"], "bad_name")
        self.assertEqual(self.call("bot-delete", "nope"), (1, {"error": "not_found", "detail": "nope"}))
        self.assertEqual(self.call("space-folder", "x", "/")[1]["error"], "core_failed")
        self.assertEqual(self.call("send", "x", "일")[1]["error"], "core_failed")
        self.core()
        self.assertEqual(self.call("send", "x", "일"), (1, {"error": "target_missing", "detail": "x"}))
        self.assertEqual(self.call("send", "--folder", "x", "일"), (1, {"error": "not_found", "detail": "x"}))
        self.assertEqual(self.call("wait", "x")[1]["error"], "not_found")
        self.assertEqual(self.call("cancel", "x")[1]["error"], "not_found")
        for wrong in ([], ["nope"], ["send"], ["send", "a", "b", "--agent", "x"], ["send", "a", "b", "--wait", "x"]):
            with self.subTest(wrong):
                code, said = self.call(*wrong)
                self.assertEqual((code, said["error"]), (1, "bad_field"))

    def test_send_then_wait_then_history(self):
        self.core(spaces=[{"id": "s2", "name": "블로그", "folder": "/"}])
        self.call("space-folder", "s2", str(self.root))
        code, sent = self.call("send", "블로그", "첫 줄\n둘째", "--wait", "0", "--agent", "codex", "--timeout-minutes", "5")
        result, = sent["results"]
        self.assertEqual((code, set(result)), (0, {"run", "space", "name", "state", "reason", "detail", "output", "output_source"}))
        self.assertEqual((result["state"], result["name"]), ("running", "블로그"))
        asked = json.loads((self.root / "hc.ran").read_text())
        self.assertEqual(asked[asked.index("--cwd") + 1], str(self.root.resolve()))
        self.assertIn("codex", asked)
        self.assertEqual(self.call("cancel", result["run"])[1]["error"], "already_started")
        self.assertEqual(len(self.call("runs", "--open")[1]["runs"]), 1)
        result, = self.call("wait", result["run"], "--wait", "0")[1]["results"]
        self.assertEqual((result["state"], result["reason"]), ("failed", "terminal_lost"))
        run, = self.call("runs")[1]["runs"]
        self.assertEqual((run["kind"], run["name"], run["agent"], run["timeout_minutes"]), ("send", "첫 줄", "codex", 5))
        self.assertEqual(self.call("output", run["routine"], run["id"]), (0, {"output": None}))

    def queue(self):
        """One task that waits for an agent of the person's, who then stops working."""
        doc = [{"id": "s2", "name": "블로그", "folder": "/"}]
        self.core(spaces=doc, terminals=[{"address": "t9", "cwd": str(self.root), "status": {"state": "working"}}])
        self.call("space-folder", "s2", str(self.root))
        result, = self.call("send", "s2", "일", "--wait", "0", "--agent", "codex")[1]["results"]
        self.assertEqual((result["state"], result["reason"]), ("queued", "folder_busy"))
        self.core(spaces=doc)
        return result["run"]

    def test_looking_starts_nothing(self):
        run = self.queue()
        for look in (["list"], ["bots"], ["runs"], ["runs", "--open"], ["output", "_sent", run]):
            self.assertEqual(self.call(*look)[0], 0)
        self.assertFalse((self.root / "hc.ran").exists())
        self.call("tick")
        self.assertTrue((self.root / "hc.ran").exists())
        self.assertEqual(self.call("runs")[1]["runs"][0]["state"], "running")

    def test_cancel(self):
        run = self.queue()
        code, found = self.call("cancel", run)
        self.assertEqual((code, found["results"][0]["reason"]), (0, "cancelled"))
        self.call("tick")
        self.assertFalse((self.root / "hc.ran").exists())

    def test_runs_are_chosen_before_they_are_counted(self):
        store = Store(self.root / "home")
        made = lambda n, **facts: store.write_run(past(f"r{n}", SENT, **{"started": n, **facts}))
        for n in range(105):
            made(n + 10)
        made(1, state="queued", started=None, queued_at=1)
        made(2, closing=True, terminal="t1", last_turn=1, bot="b-1")
        made(3, bot="b-1")
        ids = lambda *args: [run["id"] for run in self.call("runs", *args)[1]["runs"]]
        self.assertEqual(len(ids()), 100)
        self.assertEqual(ids("--open"), [rid("r2"), rid("r1")])
        self.assertEqual(ids("--id", "_sent", "--bot", "b-1", "--limit", "10"), [rid("r3"), rid("r2")])
        self.assertEqual(ids("--bot", "b-1", "--limit", "1"), [rid("r3")])
        (store.run_dir / "_sent" / rid("r3") / "run.json").write_text("{")
        self.assertEqual(len(self.call("runs")[1]["broken"]), 1)

    def test_unfinished_counts_all_that_is_on_without_the_core(self):
        self.assertEqual(self.call("unfinished"), (0, {"runs": 0, "broken": []}))
        store = Store(self.root / "home")
        for run in (past("a"), past("b", state="running", terminal="t1"), past("c", "x", "waiting", terminal="t1"), past("d", closing=True, terminal="t1", last_turn=1),
                    past("e", SENT, "queued"), past("f", SENT), past("g", "x", "skipped"), past("h", BOT, "queued"), past("i", BOT)):
            store.write_run(run)
        self.assertEqual(self.call("unfinished"), (0, {"runs": 5, "broken": []}))

    def test_unfinished_names_what_nobody_can_read_as_over(self):
        store, home = Store(self.root / "home"), self.root / "home/runs/r"
        for run in (past("a", worked="1"), past("b", state="running", worked="1"), past("c", closing=1), past("d", state="odd", worked="1"), past("e", SENT, "queued")):
            store.write_run(run)
        (home / rid("f")).mkdir()
        (home / rid("f") / "run.json").write_text("{")
        code, found = self.call("unfinished")
        self.assertEqual((code, found["runs"], sorted(found["broken"])), (0, 1, sorted(str(home / rid(name) / "run.json") for name in "bcdf")))

    def test_without_the_mark_of_a_removal_nothing_starts_again(self):
        self.assertEqual(self.call("unfinished", "--hold")[0], 0)
        full = subprocess.run(["sh", "-c", 'ulimit -f 0; exec "$@"', "sh", ROOT / "bin/herdr-extender", "unfinished", "--release", "--removed"], capture_output=True, env=self.env)
        self.assertNotEqual(full.returncode, 0)
        self.assertEqual([(self.root / "home" / name).exists() for name in ("removing", "removed")], [True, False])
        self.assertEqual(self.call("tick"), (1, {"error": "removing", "detail": ""}))

    def test_nothing_starts_while_it_is_being_removed(self):
        self.queue()
        marker = self.root / "home/removing"
        self.assertEqual(self.call("unfinished", "--hold"), (0, {"runs": 1, "broken": []}))
        self.assertFalse(marker.exists())
        self.call("cancel", self.call("runs")[1]["runs"][0]["id"])
        routine = self.call("save", json.dumps({"name": "a", "target": "space:s2", "folder": "/", "prompt": "p"}))[1]["id"]
        self.assertEqual(self.call("unfinished", "--hold"), (0, {"runs": 0, "broken": []}))
        run = self.call("runs")[1]["runs"][0]["id"]
        for command in (["send", "s2", "일"], ["send", "s2", "일", "--session"], ["run", routine], ["run-scheduled", routine], ["tick"], ["wait", run]):
            with self.subTest(command):
                self.assertEqual(self.call(*command), (1, {"error": "removing", "detail": ""}))
        self.assertFalse((self.root / "hc.ran").exists())
        self.assertEqual(len(self.call("runs")[1]["runs"]), 1)
        self.assertEqual(self.call("unfinished", "--release"), (0, {"runs": 0, "broken": []}))
        self.assertEqual(self.call("unfinished", "--release")[0], 0)
        self.assertFalse((self.root / "home/removed").exists())
        marks = set()
        for _ in range(2):
            self.call("unfinished", "--hold")
            self.assertEqual(self.call("unfinished", "--release", "--removed"), (0, {"runs": 0, "broken": []}))
            self.assertFalse(marker.exists())
            marks.add((self.root / "home/removed").read_text())
        self.assertEqual(len(marks), 2)
        for args in (["--removed"], ["--hold", "--removed"]):
            self.assertEqual(self.call("unfinished", *args)[1]["error"], "bad_field")
        self.assertEqual(self.call("tick")[0], 0)
        self.call("unfinished", "--hold")
        long_ago = time.time() - 601
        os.utime(marker, (long_ago, long_ago))  # Whoever wrote it is gone.
        self.assertEqual(self.call("tick")[0], 0)
        self.assertEqual(self.call("unfinished", "--hold", "--release")[1]["error"], "bad_field")

    def test_trouble_with_the_schedule_does_not_hold_up_tasks(self):
        self.queue()
        (self.root / "home/state.json").write_text('{"tick": "some time"}')
        self.assertEqual(self.call("tick"), (0, {"started": []}))
        self.assertTrue((self.root / "hc.ran").exists())

    def test_tasks_go_on_when_the_schedule_fails(self):
        runner = mock.Mock(due=mock.Mock(side_effect=OSError("full")))
        with self.assertRaises(OSError):
            cli.dispatch(cli.build_parser().parse_args(["tick"]), None, None, runner, "x")
        runner.advance.assert_called_once_with()
        runner.start_jobs.assert_called_once_with()
        runner.reconcile.assert_called_once_with()

    def test_a_wrong_wait_starts_nothing(self):
        run = self.queue()
        self.assertEqual(self.call("wait", run, "20261226-090000-abcd", "--wait", "0")[1]["error"], "not_found")
        self.assertFalse((self.root / "hc.ran").exists())

    def test_what_a_bot_found_without_being_asked(self):
        bot = self.call("bot-save", '{"name": "총괄", "schedules": {"look_around": true}}')[1]["id"]
        store, notice = Store(self.root / "home"), {"type": "done", "created_at": 1, "suppressed": False}
        first, second = "20261226-090000-aaaa", "20261226-090000-bbbb"
        store.write_run(past(first, BOT, bot=bot, job="look_around", outcome="finding", notice=notice))
        store.output_path(BOT, first).write_text("# 새 일")
        store.write_run(past(second, SENT, bot=bot))
        row = lambda: self.call("bots")[1]["bots"][0]
        self.assertEqual((row()["unread"], row()["last"]["look_around"]["run"], row()["next"]["look_around"] > 0), (1, first, True))
        self.assertEqual(self.call("runs", "--id", BOT, "--bot", bot)[1]["runs"][0]["notice"], {**notice, "claimed_at": None, "read_at": None})
        ids = lambda *args: {run["id"] for run in self.call("runs", *args)[1]["runs"]}
        self.assertEqual((ids("--bot", bot), ids()), ({second}, {first, second}))
        self.assertEqual(self.call("output", BOT, first)[1], {"output": "# 새 일"})
        self.assertEqual(self.call("bot-notices")[1]["error"], "bad_field")
        store.write_run(past("20261226-090000-cccc", BOT, bot="b-gone", job="look_around", outcome="finding", notice=notice))  # Nobody can open that one.
        told = [self.call("bot-notices", "--claim")[1] for _ in range(2)]
        self.assertEqual([(len(answer["items"]), answer["unread"]) for answer in told], [(1, 1), (0, 1)])
        self.assertIsNotNone(self.call("runs", "--id", BOT, "--bot", bot)[1]["runs"][0]["notice"]["claimed_at"])
        self.assertEqual(self.call("bot-seen", bot, first), (0, {"id": first}))
        self.assertEqual((row()["unread"], self.call("bot-notices", "--claim")[1]), (0, {"items": [], "unread": 0}))

    def test_models(self):
        fake = self.root / "bin/codex"
        fake.write_text("#!/bin/sh\n[ \"$*\" = 'debug models --bundled' ] && echo '{\"models\": []}'\n")
        fake.chmod(0o755)
        self.assertEqual(self.call("bot-models", "codex"), (0, {"agent": "codex", "source": "none", "models": [], "efforts": [], "problem": "catalog_empty"}))
        self.assertEqual(self.call("bot-models", "sh")[1]["error"], "bad_field")

    def test_trust_of_something_else(self):
        self.core()
        self.assertEqual(self.call("bot-trust", "t1"), (0, {"answered": False}))

    def test_a_job_starts_from_the_tick_alone(self):
        self.core()
        self.call("bot-save", '{"name": "총괄", "agent": "codex"}')
        store = Store(self.root / "home")
        bot = self.call("bots")[1]["bots"][0]
        self.call("bot-save", '{"schedules": {"memory": true}}', "--id", bot["id"])
        now = time.time()
        store.write_run(past("20261226-090000-aaaa", BOT, "queued", bot=bot["id"], started=None, queued_at=now, folder=bot["folder"], real=os.path.realpath(bot["folder"])))
        self.call("bots")
        self.assertFalse((self.root / "hc.ran").exists())
        self.call("tick")
        self.assertIn("codex", json.loads((self.root / "hc.ran").read_text()))
