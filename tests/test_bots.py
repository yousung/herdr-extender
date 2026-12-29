import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from herdr_extender import bots
from herdr_extender.store import SENT, RoutineError, Store
from tests.test_store import past

HERE = Path.home() / ".local/bin/herdr-extender"
CHAT = {
    ("claude", "full"): ["claude", "--dangerously-skip-permissions"],
    ("claude", "ask"): ["claude", "--permission-mode", "acceptEdits", "--allowedTools", ",".join(
        f"Bash({path} {word} *)" for path in ("~/.local/bin/herdr-extender", HERE) for word in ("send", "wait", "cancel", "bots", "runs", "output"))],
    ("codex", "full"): ["codex", "--no-daemon", "--dangerously-bypass-approvals-and-sandbox"],
    ("codex", "ask"): ["codex", "--no-daemon", "--sandbox", "workspace-write", "--ask-for-approval", "on-request"],
}


SETTINGS = {
    "description": "", "agent": "claude", "model": None, "effort": None, "permission": "full", "active": True,
    "schedules": {"look_around": False, "every_hours": 4, "memory": False},
    "notifications": {"mute": False, "permission": True, "done": True, "failed": True}, "language": "en",
}


class BotsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.store.folder_file = Path(folder.name) / "folders.json"

    def code(self, call, *args, **options):
        with self.assertRaises(RoutineError) as caught:
            call(*args, **options)
        return caught.exception.code

    def test_templates_say_the_same_things(self):
        for code in ("en", "ko"):
            text = (bots.TEMPLATES / code / "SOUL.md").read_text(encoding="utf-8")
            for word in ("{name}", "{id}", "~/.local/bin/herdr-extender bots", " send ", " wait ", " create ", "--folder"):
                self.assertIn(word, text, code)
            self.assertTrue((bots.TEMPLATES / code / "MEMORY.md").read_text(encoding="utf-8").strip())

    def text(self, bot, name="SOUL.md"):
        return (self.store.bot_dir / bot / name).read_text(encoding="utf-8")

    def space(self, space, name, made="/", named=True):
        return {"id": space, "name": name, "named": named, "made": made, "current_folder": None, "folder": "/", "terminals": {}}

    def test_new_bot_has_everything_it_needs(self):
        bot = bots.save(self.store, {"name": " 총괄 👩‍💻 "}, language="ko")
        home, found = self.store.bot_dir / bot, bots.get(self.store, bot)
        self.assertEqual(found, {"id": bot, "name": "총괄 👩‍💻", **SETTINGS, "language": "ko", "folder": str(home), "argv": CHAT["claude", "full"]})
        self.assertEqual(json.loads((home / "bot.json").read_text()), {"name": "총괄 👩‍💻", **SETTINGS, "language": "ko"})
        self.assertIn("총괄", self.text(bot))
        self.assertIn(f"--bot {bot}", self.text(bot))
        for left in ("{name}", "{id}", "{description}"):
            self.assertNotIn(left, self.text(bot) + self.text(bot, "MEMORY.md"))
        self.assertEqual(self.text(bot, "CLAUDE.md"), "@SOUL.md\n@MEMORY.md\n")
        self.assertIn("SOUL.md", self.text(bot, "AGENTS.md"))
        self.assertEqual(len(list(home.iterdir())), 5)

    def test_the_chat_has_the_permission_of_its_bot(self):
        for (agent, permission), argv in CHAT.items():
            found = bots.get(self.store, bots.save(self.store, {"name": "a", "agent": agent, "permission": permission}))
            self.assertEqual((found["permission"], found["argv"]), (permission, argv))

    def test_permission_is_full_until_someone_changes_it(self):
        bot = bots.save(self.store, {"name": "a"})
        path = self.store.bot_dir / bot / "bot.json"
        path.write_text('{"name": "a", "agent": "claude"}')  # From before there was a choice.
        self.assertEqual(bots.get(self.store, bot)["argv"], CHAT["claude", "full"])
        bots.save(self.store, {"permission": "ask"}, bot)
        bots.save(self.store, {"name": "b", "agent": "codex"}, bot)
        self.assertEqual(json.loads(path.read_text()), {"name": "b", "agent": "codex", "permission": "ask"})
        path.write_text('{"name": "a", "permission": "root"}')
        self.assertEqual(bots.every(self.store)[0]["error"], "bad_file")

    def test_the_chat_has_the_model_and_effort_of_its_bot(self):
        for (agent, permission), argv in CHAT.items():
            effort = ["--effort", "high"] if agent == "claude" else ["-c", 'model_reasoning_effort="high"']
            at = argv.index("--allowedTools") if "--allowedTools" in argv else len(argv)
            for facts, more in (({"model": "m-1"}, ["--model", "m-1"]), ({"effort": "high"}, effort), ({"model": "m-1", "effort": "high"}, ["--model", "m-1", *effort])):
                found = bots.get(self.store, bots.save(self.store, {"name": "a", "agent": agent, "permission": permission, **facts}))
                self.assertEqual(found["argv"], [*argv[:at], *more, *argv[at:]])

    def test_an_old_bot_is_read_and_left_alone(self):
        path = self.store.bot_dir / "old" / "bot.json"
        path.parent.mkdir(parents=True)
        for text in ('{"name":"a"}', '{"name":"a","agent":"codex"}', '{"name":"a","schedules":{"memory":true},"notifications":{}}'):
            path.write_text(text)
            told = path.stat().st_mtime_ns
            found = bots.get(self.store, "old")
            for key, value in {"active": True, "permission": "full", "model": None, "effort": None, "language": "en", "notifications": SETTINGS["notifications"]}.items():
                self.assertEqual(found[key], value)
            self.assertEqual(found["schedules"], {**SETTINGS["schedules"], "memory": "memory" in text})
            self.assertEqual((path.read_text(), path.stat().st_mtime_ns), (text, told))

    def test_saving_changes_only_what_was_given(self):
        bot = bots.save(self.store, {"name": "a", "soul": "나", "memory": "기억"})
        path = self.store.bot_dir / bot / "bot.json"
        old = {"name": "a", "schedules": {"every_hours": 8, "mine": 1}, "mine": {"x": 2}}
        path.write_text(json.dumps(old))
        bots.save(self.store, {"notifications": {"mute": True}}, bot)
        bots.save(self.store, {"description": "한 줄\r\n두 줄"}, bot)
        bots.save(self.store, {"schedules": {"memory": True}, "active": False}, bot)
        self.assertEqual(json.loads(path.read_text()), {
            **old, "notifications": {"mute": True}, "description": "한 줄\n두 줄", "schedules": {"every_hours": 8, "mine": 1, "memory": True}, "active": False})
        self.assertEqual((self.text(bot), self.text(bot, "MEMORY.md")), ("나", "기억"))

    def test_another_agent_or_model_takes_the_rest_along(self):
        bot = bots.save(self.store, {"name": "a", "model": "opus", "effort": "high", "permission": "ask"})
        what = lambda: [bots.get(self.store, bot)[key] for key in ("agent", "model", "effort", "permission")]
        bots.save(self.store, {"agent": "claude", "model": "opus"}, bot)  # Nothing new.
        self.assertEqual(what(), ["claude", "opus", "high", "ask"])
        bots.save(self.store, {"model": "sonnet"}, bot)
        self.assertEqual(what(), ["claude", "sonnet", None, "ask"])
        bots.save(self.store, {"effort": "low"}, bot)
        bots.save(self.store, {"agent": "codex"}, bot)
        self.assertEqual(what(), ["codex", None, None, "ask"])
        bots.save(self.store, {"agent": "claude", "model": "opus", "effort": "max"}, bot)
        self.assertEqual(what(), ["claude", "opus", "max", "ask"])

    def test_bad_settings_write_nothing(self):
        bot = bots.save(self.store, {"name": "a"})
        path = self.store.bot_dir / bot / "bot.json"
        before = path.read_text()
        odd = {
            "description": ["x" * 501, None, "a\x07b"], "agent": ["x", None, 1], "model": ["--help", "", "a b", "x" * 129, 5, "a\n"], "effort": ["High", "", 1, "a\n"],
            "permission": ["root", None], "active": [0, "false", None], "schedules": [None, [], True], "notifications": [1], "language": ["../x", None, "ko\n"],
            "schedules.look_around": [1, "true", None], "schedules.every_hours": [True, 4.0, 5, "4", None], "schedules.memory": [0], "schedules.when": [1],
            "notifications.mute": [0], "notifications.other": [True], "argv": [["sh"]], "folder": ["/"], "id": ["x"],
        }
        for key, values in odd.items():
            for value in values:
                data = {key.split(".")[0]: {key.split(".")[1]: value}} if "." in key else {key: value}
                for call, which in ((lambda: bots.save(self.store, data, bot), "edit"), (lambda: bots.save(self.store, {"name": "a", **data}), "new")):
                    with self.subTest(key, value=value, which=which), self.assertRaises(RoutineError) as caught:
                        call()
                    self.assertEqual((caught.exception.code, caught.exception.detail), ("bad_field", key))
                    if key not in ("argv", "folder", "id", "schedules.when", "notifications.other"):
                        path.write_text(json.dumps({"name": "a", **data}))
                        self.assertEqual((bots.every(self.store)[0]["error"], key in bots.every(self.store)[0]["detail"]), ("bad_file", True))
                        path.write_text(before)
        self.assertEqual((path.read_text(), len(list(self.store.bot_dir.iterdir()))), (before, 1))

    def test_the_description_goes_into_the_first_soul(self):
        for language in ("en", "ko"):
            said = self.text(bots.save(self.store, {"name": "이름 {id}", "description": "{name}을 돕는다.\n둘째 줄"}, language=language))
            self.assertTrue(said.startswith("# 이름 {id}\n\n{name}을 돕는다.\n둘째 줄\n\n"), said[:80])
            plain = self.text(bots.save(self.store, {"name": "a"}, language=language))
            self.assertRegex(plain, r"\A# a\n\n\w")

    def test_the_language_is_kept(self):
        bot = bots.save(self.store, {"name": "a"}, language="ko")
        language = lambda: bots.get(self.store, bot)["language"]
        bots.save(self.store, {"name": "b"}, bot)
        self.assertEqual(language(), "ko")
        bots.save(self.store, {"schedules": {"memory": True}}, bot, "fr")
        self.assertEqual(language(), "fr")
        bots.save(self.store, {"name": "c"}, bot, "../x")
        self.assertEqual(language(), "fr")

    def test_the_texts_of_the_jobs_say_what_they_need(self):
        for language in ("en", "ko"):
            for name in ("LOOK_AROUND.md", "MEMORY_UPKEEP.md"):
                text = (bots.TEMPLATES / language / name).read_text(encoding="utf-8")
                for word in ("{report}", "{quiet}", "{waiting}", "{id}", "MEMORY.md"):
                    self.assertIn(word, text, f"{language}/{name}")

    def test_template_language(self):
        soul = lambda language: self.text(bots.save(self.store, {"name": "a", "agent": "codex"}, language=language))
        self.assertNotEqual(soul("ko"), soul("en"))
        for unknown in ("fr", "../ko", "", None):
            with self.subTest(unknown):
                self.assertEqual(soul(unknown).splitlines()[2:4], soul("en").splitlines()[2:4])

    def test_half_a_bot_is_never_seen(self):
        seen, write = [], bots.write_atomic
        def watched(path, text):
            seen.append(bots.every(self.store))
            if path.name == "MEMORY.md":
                raise OSError("full")
            write(path, text)
        with mock.patch.object(bots, "write_atomic", watched), self.assertRaises(OSError):
            bots.save(self.store, {"name": "a"})
        self.assertEqual((seen, list(self.store.bot_dir.iterdir())), ([[]] * 4, []))

    def test_an_edit_leaves_the_texts_and_unknown_fields_alone(self):
        bot = bots.save(self.store, {"name": "a", "agent": "codex", "soul": "", "memory": "기억"})
        self.assertEqual((self.text(bot), self.text(bot, "MEMORY.md")), ("", "기억"))
        path = self.store.bot_dir / bot / "bot.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "mine": 1}))
        self.assertEqual(bots.save(self.store, {"name": "b"}, bot), bot)
        self.assertEqual(json.loads(path.read_text()), {"name": "b", **SETTINGS, "agent": "codex", "mine": 1})
        self.assertEqual(self.code(bots.save, self.store, {"soul": "새 글"}, bot), "bad_field")
        self.assertEqual(self.text(bot, "MEMORY.md"), "기억")

    def test_bad_values_make_nothing(self):
        for data, code in (({}, "bad_name"), ({"name": " "}, "bad_name"), ({"name": 1}, "bad_name"), ({"name": "a\nb"}, "bad_name"),
                           ({"name": "a", "agent": "x"}, "bad_field"), ({"name": "a", "agent": []}, "bad_field"), ({"name": "a", "permission": "root"}, "bad_field"), ({"name": "a", "permission": None}, "bad_field"), ({"name": "a", "soul": 1}, "bad_field")):
            with self.subTest(data):
                self.assertEqual(self.code(bots.save, self.store, data), code)
        self.assertFalse(self.store.bot_dir.exists())
        for bad in ("gone", "../x", ""):
            self.assertEqual(self.code(bots.save, self.store, {"name": "a"}, bad), "not_found")

    def test_one_broken_bot_does_not_hide_the_others(self):
        good = bots.save(self.store, {"name": "a"})
        for name, content in {"bad-1": b"{", "bad-2": b"[]", "bad-3": b"\xff", "bad-4": b'{"name": ""}', "Bad 5": b"{}"}.items():
            (self.store.bot_dir / name).mkdir()
            (self.store.bot_dir / name / "bot.json").write_bytes(content)
        (self.store.bot_dir / "no-bot").mkdir()
        (self.store.bot_dir / ".DS_Store").write_text("")
        found = bots.every(self.store)
        self.assertEqual({b["id"]: b.get("error") for b in found}, {good: None, "Bad 5": "bad_id", **{f"bad-{n}": "bad_file" for n in range(1, 5)}})
        self.assertEqual({b["folder"] for b in found}, {str(self.store.bot_dir / b["id"]) for b in found})
        bots.delete(self.store, "bad-1")
        self.assertNotIn("bad-1", {b["id"] for b in bots.every(self.store)})

    def test_delete_spares_a_bot_that_is_needed_and_its_files_always(self):
        bot = bots.save(self.store, {"name": "a"})
        home = self.store.bot_dir / bot
        (home / "mine.txt").write_text("x")
        routine = self.store.save({"name": "점검", "target": f"bot:{bot}", "folder": "/", "prompt": "p", "enabled": False})
        (self.store.routine_dir / "broken.md").write_text("x")
        with self.assertRaises(RoutineError) as caught:
            bots.delete(self.store, bot)
        self.assertEqual((caught.exception.code, caught.exception.detail), ("bot_in_use", "점검"))
        self.store.delete(routine)
        window, sent, own = {"terminal": "t1", "last_turn": 1}, {"routine": SENT, "bot": bot}, {"setup": {"target": f"bot:{bot}"}}
        for about in (sent, own):  # The routine may have another target by now.
            for on in ({"state": "queued"} if about is sent else {"state": "running", **window}, {"state": "waiting", "phase": "active" if about is sent else None, **window},
                       {"state": "done", "closing": True, **window}):
                self.store.write_run(past(**about, **on))
                self.assertEqual(self.code(bots.delete, self.store, bot), "still_running")
            self.store.write_run(past(**about))
        bots.delete(self.store, bot)
        self.assertEqual(bots.every(self.store), [])
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["AGENTS.md", "CLAUDE.md", "MEMORY.md", "SOUL.md", "bot.deleted.json", "mine.txt"])
        # A screen still open on it can't bring it back.
        self.assertEqual(self.code(bots.save, self.store, {"name": "b"}, bot), "not_found")
        self.assertEqual(self.code(bots.delete, self.store, bot), "not_found")
        self.assertEqual(bots.owner(self.store, self.space("s", "a", str(home))), bot)

    def test_space_by_id_then_by_name(self):
        spaces = [self.space("s1", "s2"), self.space("s2", "블로그"), self.space("s3", "둘"), self.space("s4", "둘")]
        self.assertEqual(bots.pick(spaces, "s2", "target_missing")["id"], "s2")
        self.assertEqual(bots.pick(spaces, "블로그", "target_missing")["id"], "s2")
        with self.assertRaises(RoutineError) as caught:
            bots.pick(spaces, "둘", "target_missing")
        self.assertEqual((caught.exception.code, caught.exception.detail), ("ambiguous", "s3, s4"))
        self.assertEqual(self.code(bots.pick, spaces, "블로", "target_missing"), "target_missing")

    def where(self, space, *others):
        return bots.work_folder(bots.work_folders(self.store), [space, *others], space)

    def test_a_space_made_anew_keeps_its_work_folder(self):
        old, new, here = self.space("s1", "블로그"), self.space("s9", "블로그"), str(self.store.home)
        bots.set_work_folder(self.store, [old], "블로그", here)
        self.assertEqual((self.where(old), self.where(new)), (here, here))
        self.assertEqual(self.where(new, old), "")  # The old one is still there.
        self.assertEqual(self.where(new, self.space("s8", "블로그")), "")
        self.assertEqual(self.where({**new, "named": False}), "")
        self.assertEqual(self.where({**new, "made": "/other"}), "")
        self.assertEqual(self.where({**new, "name": "다른 이름"}), "")
        path = self.store.home / "spaces.json"
        data = json.loads(path.read_text())
        path.write_text(json.dumps({**data, "s0": data["s1"]}))  # Two old ones.
        self.assertEqual(self.where(new), "")
        path.write_text(json.dumps({"s1": {"name": "블로그", "folder": here}}))  # From before "named" and "made".
        self.assertEqual((self.where(old), self.where(new)), (here, ""))

    def test_a_cleared_folder_stays_cleared(self):
        old, new, path = self.space("s1", "블로그"), self.space("s9", "블로그"), self.store.home / "spaces.json"
        bots.set_work_folder(self.store, [old], "s1", str(self.store.home))
        data = json.loads(path.read_text())
        data["s1"]["mine"] = 1
        path.write_text(json.dumps(data))
        bots.set_work_folder(self.store, [new], "s9", " ")
        self.assertEqual(self.where(new), "")
        after = json.loads(path.read_text())
        self.assertEqual((after["s1"], after["s9"]["folder"]), (data["s1"], ""))
        bots.set_work_folder(self.store, [old], "s1", "")
        self.assertEqual(json.loads(path.read_text())["s1"], {**data["s1"], "folder": "", "cleared": 1})
        bots.set_work_folder(self.store, [old], "s1", str(self.store.home))
        self.assertEqual(json.loads(path.read_text())["s1"], {**data["s1"], "cleared": 1})

    def test_work_folder_has_to_be_a_folder(self):
        bot = bots.save(self.store, {"name": "봇"})
        spaces = [self.space("s1", "a"), self.space("s2", "봇", str(self.store.bot_dir / bot))]
        for space, path, code in (("s1", "work/app", "bad_field"), ("s1", "/a\nb", "bad_field"), ("s1", "/no/such", "folder_missing"),
                                  ("gone", "/", "target_missing"), ("s2", "/", "bot_target")):
            with self.subTest(path=path, space=space):
                self.assertEqual(self.code(bots.set_work_folder, self.store, spaces, space, path), code)
        self.assertFalse((self.store.home / "spaces.json").exists())

    def test_a_broken_spaces_file_is_not_written_over(self):
        path, space = self.store.home / "spaces.json", self.space("s1", "a")
        for text in ("{", "[]", '{"s1": "/"}', '{"s1": {"folder": 1}}', '{"s1": {"folder": ["/"]}}', '{"s1": {"named": 1}}', '{"s0": {"name": null}}', '{"s0": {"made": 1}}'):
            path.write_text(text)
            self.assertEqual(self.code(bots.set_work_folder, self.store, [space], "s1", "/"), "spaces_error")
            self.assertEqual(path.read_text(), text)
            shown = bots.overview(self.store, [space])
            self.assertEqual((shown["spaces"][0]["work_folder"], bool(shown["spaces_error"])), ("", True))
        for odd in ({"folder": "work"}, {}, {"mine": 1}):
            path.write_text(json.dumps({"s1": odd}))
            self.assertEqual(self.where(space), "")

    def test_folders_hold_the_spaces_the_sidebar_shows(self):
        bot = bots.save(self.store, {"name": "봇"})
        spaces = [self.space("s1", "a"), self.space("s2", "b"), self.space("s3", "봇", str(self.store.bot_dir / bot)), self.space("s4", "d"), self.space("s5", "e")]
        self.assertEqual(bots.sidebar(self.store, spaces), [])
        text = json.dumps({
            "list": [{"id": "f1", "name": "블로그", "color": "ansi4", "folded": True, "path": "/", "match": "x"}, {"id": "f2"}],
            "of": {"s4": "f1", "s1": "f1", "closed": "f1", "s2": "gone", "s3": "f1", "s5": ""}, "at": 1})
        self.store.folder_file.write_text(text)
        shown = bots.overview(self.store, spaces)
        self.assertEqual(shown["folders"], [
            {"id": "f1", "name": "블로그", "color": "ansi4", "spaces": ["s1", "s4"]}, {"id": "f2", "name": "", "color": None, "spaces": []}])
        self.assertEqual([s["folder_id"] for s in shown["spaces"]], ["f1", None, None, "f1", None])
        self.assertEqual(shown["folders_error"], None)
        self.assertEqual(self.store.folder_file.read_text(), text)

    def test_the_same_spaces_as_the_sidebar(self):
        # The fixture of everything() in folders.test.js, without the other machine's space: herdr-core's list has none.
        spaces = [self.space(s, s, str(self.store.bot_dir / "one") if s == "bot" else f"/{s}") for s in ("w1", "s1", "bot", "w2", "s2", "s3", "s4", "s5")]
        self.store.folder_file.write_text(json.dumps({
            "list": [{"id": "a", "name": "A", "icon": "x"}, {"id": "b", "name": "B", "match": "~/b"}, {"id": "c", "name": "C"}],
            "of": {"s2": "b", "s1": "a", "w1": "a", "closed": "a", "bot": "a", "vps/s1": "a", "s3": "gone", "s5": ""}, "extra": 1}))
        self.assertEqual({f["id"]: f["spaces"] for f in bots.sidebar(self.store, spaces)}, {"a": ["w1", "s1"], "b": ["s2"], "c": []})
        for bot in ("one", "one/deeper"):  # The first is a bot's place, whether that bot is there or not.
            shown = bots.owner(self.store, self.space("s", "s", str(self.store.bot_dir / bot)))
            self.assertEqual(shown, "one" if bot == "one" else None)

    def test_a_broken_folder_file_is_said(self):
        for text in ("", "{", "[]", "null", "{}", '{"list": 1, "of": {}}', '{"list": []}', '{"of": {}}', '{"list": ["x"], "of": {}}',
                     '{"list": [{"id": ""}], "of": {}}', '{"list": [], "of": []}',
                     '{"list": [{"id": "a"}, {"id": "a"}], "of": {}}', '{"list": [], "of": {"s": 1}}'):
            with self.subTest(text):
                self.store.folder_file.write_text(text)
                self.assertEqual(self.code(bots.sidebar, self.store, []), "folders_error")
                self.assertTrue(bots.overview(self.store, [self.space("s", "a")])["folders_error"])
                self.assertEqual(self.store.folder_file.read_text(), text)

    def test_a_folder_file_too_large_for_the_sidebar(self):
        text = json.dumps({"list": [], "of": {}, "extra": ""})
        for size, problem in ((2 ** 20, None), (2 ** 20 + 1, "herdr-space-folders.json")):
            self.store.folder_file.write_text(text.replace('""', '"' + "a" * (size - len(text)) + '"'))
            self.assertEqual(bool(bots.overview(self.store, [])["folders_error"]), bool(problem))
        self.assertEqual(self.code(bots.sidebar, self.store, []), "folders_error")

    def test_a_bot_space_is_known_by_where_it_was_made(self):
        bot = bots.save(self.store, {"name": "a"})
        made = str(self.store.bot_dir / bot)
        moved, mine, twin = {**self.space("s0", "x"), "folder": made}, {**self.space("s1", "a", made), "folder": "/"}, self.space("s2", "a", made)
        self.assertEqual(bots.space(self.store, [moved, mine], bot)["id"], "s1")
        self.assertIsNone(bots.space(self.store, [moved], bot))
        self.assertEqual([bots.owner(self.store, s) for s in (moved, mine, self.space("s", "x", made + "/sub"))], [None, bot, None])
        for spaces in ([mine, twin], [twin, mine]):
            self.assertEqual(self.code(bots.space, self.store, spaces, bot), "ambiguous")


if __name__ == "__main__":
    unittest.main()
