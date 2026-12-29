import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from herdr_extender.core import Core, CoreError

FAKE = """#!/usr/bin/env python3
import json, sys
facts = json.loads(open(sys.argv[0] + ".json").read())
open(sys.argv[0] + ".args", "w").write(json.dumps(sys.argv[1:]))
if sys.argv[1] == "connect":
    asked = json.loads(sys.stdin.readline())
    answer = facts["doc"] if asked["method"] == "doc.get" else {"result": facts.get("answers", {"terminals": facts.get("list", [])})}
    print(json.dumps({"id": 1, **answer}))
elif facts.get("answer"):
    print(facts["answer"])
else:
    sys.exit(facts["error"])
"""


def tab(*blocks):
    return {"id": "tb1", "root": {"type": "row", "children": [{"type": "column", "children": [{"type": "block", "content": b} for b in blocks]}]}}


class CoreTest(unittest.TestCase):
    def ask(self, question, **facts):
        with tempfile.TemporaryDirectory() as folder:
            hc = Path(folder) / "hc"
            hc.write_text(FAKE)
            hc.chmod(0o755)
            Path(f"{hc}.json").write_text(json.dumps(facts))
            try:
                return question(Core(str(hc)))
            finally:
                self.args = json.loads(Path(f"{hc}.args").read_text())

    def spaces(self, spaces, terminals=()):
        return self.ask(lambda core: core.spaces(), doc={"result": {"value": {"spaces": spaces}}}, list=list(terminals))

    def test_the_folder_it_was_made_in_and_the_one_it_is_in(self):
        made = {"id": "s", "name": "", "folder": "/made/here", "tabs": [tab({"mod": "x"}, {"terminal": "t1"}, {"terminal": "t2"})]}
        found = self.spaces([made], [{"address": "t2", "cwd": "/other"}, {"address": "t1", "cwd": "/started/here", "foreground": {"cwd": "/work/blog"}}])
        self.assertEqual(found, [{
            "id": "s", "name": "blog", "named": False, "made": "/made/here", "current_folder": "/work/blog", "folder": "/work/blog", "terminals": {"t1": "tb1", "t2": "tb1"}}])

    def test_falls_back_when_there_is_no_terminal_to_ask(self):
        base = {"name": "이름", "folder": "/made/here"}
        found = self.spaces(
            [{**base, "id": "gone", "tabs": [tab({"terminal": "t9"})]}, {**base, "id": "empty", "tabs": []},
             {**base, "id": "ended", "tabs": [tab({"terminal": "t1"})]}],
            [{"address": "t1", "cwd": "/started/here", "foreground": None}],
        )
        self.assertEqual([(s["folder"], s["current_folder"]) for s in found], [("/made/here", None), ("/made/here", None), ("/started/here", None)])
        self.assertEqual({(s["name"], s["named"]) for s in found}, {("이름", True)})

    def test_an_error_is_not_an_empty_list(self):
        self.assertEqual(self.ask(lambda core: core.spaces(), doc={"result": {"value": None, "version": 0}}), [])
        value = lambda value: {"result": {"value": value}}
        for doc in ({"error": {"code": -32601, "message": "no"}}, {}, {"result": {}}, {"result": {"version": 1}}, value([1]), value({}), value({"spaces": "x"}), value({"spaces": None}),
                    value({"spaces": ["x"]}), value({"spaces": [{"name": "a"}]}), value({"spaces": [{"id": 1}]}), value({"spaces": [{"id": "s", "tabs": 5}]}),
                    value({"spaces": [{"id": "s", "name": 5}]}), value({"spaces": [{"id": "s", "tabs": [{"id": "t", "root": "x"}]}]}),
                    value({"spaces": [{"id": ""}]}), {"error": "no"}):
            with self.subTest(doc), self.assertRaises(CoreError):
                self.ask(lambda core: core.spaces(), doc=doc)
        good = {"address": "t1", "labels": None, "status": None, "foreground": None}
        self.assertEqual(self.ask(lambda core: core.terminals(), answers={"terminals": [good]}), [good])
        for answers in ({}, {"terminals": None}, {"terminals": {}}, {"terminals": ["t1"]}, {"terminals": [{"cwd": "/"}]}, {"terminals": [{**good, "status": "idle"}]},
                        {"terminals": [{**good, "labels": []}]}, {"terminals": [{**good, "address": ""}]}, {"terminals": [{**good, "status": {"state": ["working"]}}]},
                        {"terminals": [{**good, "status": {"app": "x"}}]}, {"terminals": [{**good, "cwd": 5}]}, {"terminals": [{**good, "foreground": {"cwd": ["/"]}}]},
                        {"terminals": [{**good, "turn": "1"}]}, {"terminals": [{**good, "created_ms": "1"}]}):
            with self.subTest(answers), self.assertRaises(CoreError):
                self.ask(lambda core: core.terminals(), answers=answers)
        for answer in ("odd", "[]", "{}", '{"address": "t1", "labels": 5}'):
            with self.subTest(answer), self.assertRaises(CoreError):
                self.ask(lambda core: core.get("t1"), answer=answer)

    def test_an_answer_that_is_no_object(self):
        core = Core("hc")
        for out in ("[]\n", '[{"id": 1}]\n', "5\n"):
            with self.subTest(out), mock.patch.object(core, "_call", return_value=out), self.assertRaises(CoreError):
                core.terminals()
        with mock.patch.object(core, "_call", return_value='[]\n{"id": 1, "result": {"terminals": []}}\n'):
            self.assertEqual(core.terminals(), [])

    def test_a_space_listed_twice_counts_once(self):
        one, two = {"id": "a", "name": "하나", "folder": "/"}, {"id": "b", "name": "둘", "folder": "/"}
        self.assertEqual([s["id"] for s in self.spaces([one, two, dict(one)])], ["a", "b"])
        with self.assertRaises(CoreError):
            self.spaces([one, two, {**one, "folder": "/other"}])

    def test_no_call_takes_longer_than_there_is_time(self):
        core, given = Core("hc"), []
        def run(*args, timeout, **options):
            given.append(timeout)
            return subprocess.CompletedProcess(args, 0, "", "")
        with mock.patch("herdr_extender.core.subprocess.run", run), mock.patch("herdr_extender.core.time.monotonic", lambda: 100):
            for core.until in (None, 1000, 107, 90):
                core.keys("t1", "enter")
            for core.until in (None, 107, 101):  # What only looks gets what is left.
                core.read("t1")
            for core.until in (100, 90):
                with self.assertRaises(CoreError):
                    core.read("t1")
        self.assertEqual(given, [60, 60, 7, 5, 20, 7, 1])

    def test_terminals_of_this_computer_come_with_their_labels(self):
        mine = {"address": "t1", "labels": {"herdr.space": "s"}, "status": {"state": "working"}}
        self.assertEqual(self.ask(lambda core: core.terminals(), list=[mine, {**mine, "address": "vps/t1"}]), [mine])

    def test_errors_keep_the_core_word(self):
        said = json.dumps({"error": {"kind": "not_found", "message": "no terminal", "hint": "x"}})
        self.assertIsNone(self.ask(lambda core: core.get("t1"), error=said))
        for error, kind in ((said, "not_found"), ("odd", None), ('{"error": 1}', None)):
            with self.subTest(error), self.assertRaises(CoreError) as caught:
                self.ask(lambda core: core.close("t1"), error=error)
            self.assertEqual(caught.exception.kind, kind)
        with self.assertRaises(CoreError) as caught:
            Core("/no/such/hc").get("t1")
        self.assertEqual(caught.exception.kind, "not_called")

    def test_send_only_if_idle(self):
        found = self.ask(lambda core: core.send("t1", "-일", "idle"), answer='{"turn": 3, "started": true, "status": "idle"}')
        self.assertEqual((found, self.args), ({"turn": 3, "started": True}, ["send", "--json", "--if", "idle", "t1", "--", "-일"]))
        with self.assertRaises(CoreError):
            self.ask(lambda core: core.send("t1", "x"), answer="odd")

    def test_run_and_interrupt_answers(self):
        self.assertEqual(self.ask(lambda core: core.run(["claude"], "/", {}), answer='{"address": "t5", "created_ms": 9}'), {"address": "t5", "created_ms": 9})
        for answer in ('{"address": null}', '{"address": 5}', '{"address": ""}', "{}", "[]"):
            with self.subTest(answer), self.assertRaises(CoreError) as caught:
                self.ask(lambda core: core.run(["claude"], "/", {}), answer=answer)
            self.assertIsNone(caught.exception.kind)  # It may run all the same.
        with self.assertRaises(CoreError):
            self.ask(lambda core: core.send("t1", "x"), answer='{"turn": null}')
        for answer in ("[]", "{}", '{"outcome": null}', "odd"):
            self.assertEqual(self.ask(lambda core: core.interrupt("t1"), answer=answer), "unknown")
        self.assertEqual(self.ask(lambda core: core.interrupt("t1"), answer='{"outcome": "still_working", "key": "esc"}'), "still_working")


if __name__ == "__main__":
    unittest.main()
