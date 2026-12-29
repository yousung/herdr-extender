import contextlib
import copy
import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from herdr_extender import bots

ROOT = Path(__file__).resolve().parent.parent
SPACES = {"mod": "herdr-extender", "props": {"role": "spaces"}}


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def block(name, mod, **props):
    return {"id": name, "type": "block", "content": {"mod": mod, **({"props": props} if props else {})}}


def blocks(node):
    """Every block of a layout by id."""
    found = {node["id"]: node} if node.get("type") == "block" else {}
    for child in node.get("children") or []:
        found.update(blocks(child))
    return found


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.layout = load("layout")
        self.switched = []
        self.layout.switch = lambda name: self.switched.append(name) or True
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.said = io.StringIO()
        quiet = contextlib.redirect_stdout(self.said)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        (self.home / "layouts").mkdir()
        self.target = self.home / "layouts/herdr-extender.json"

    def show(self, name, layout=None):
        if layout:
            (self.home / f"layouts/{name}.json").write_text(json.dumps(layout))
        (self.home / "shared.json").write_text(json.dumps({"layout": name}))

    def add(self):
        self.layout.add(self.home)
        return json.loads(self.target.read_text())

    def test_buttons_join_a_row_or_make_one(self):
        row = {"type": "row", "children": [{"id": "tabs"}, {"id": "x"}]}
        self.assertTrue(self.layout.add_buttons(row))
        self.assertEqual([c["id"] for c in row["children"]], ["tabs", "x", "bots-toggle", "routines-toggle"])
        column = {"type": "column", "children": [{"id": "tabs", "size": {"px": 30}}, {"id": "main"}]}
        self.assertTrue(self.layout.add_buttons({"type": "row", "children": [column]}))
        made = column["children"][0]
        self.assertEqual((made["type"], made["size"], len(made["children"])), ("row", {"px": 30}, 3))

    def test_add_then_remove(self):
        self.show("mine", {"type": "row", "children": [{"id": "tabs"}]})
        self.assertEqual(self.add()["herdr_extender_version"], 2)
        self.show("herdr-extender")
        self.layout.remove(self.home)
        self.assertEqual(self.switched, ["herdr-extender", "mine"])
        self.assertEqual([p.name for p in (self.home / "layouts").iterdir()], ["mine.json"])

    def test_only_the_spaces_block_changes(self):
        for spaces in (block("s", "spaces"), block("s", "sidebar-spaces"), block("s", "sheet-side", part="spaces")):
            with self.subTest(spaces["content"]):
                before = {"id": "root", "type": "row", "children": [
                    {**spaces, "size": {"weight": 1}, "min": 90}, block("a", "sheet-side", part="agents"), block("b", "sidebar-agents"), block("tabs", "tabs")]}
                self.show("mine", before)
                self.target.unlink(missing_ok=True)
                after = blocks(self.add())
                self.assertEqual(after.pop("s"), {"id": "s", "type": "block", "size": {"weight": 1}, "min": 90, "content": SPACES})
                for name in ("a", "b", "tabs"):
                    self.assertEqual(after[name], blocks(before)[name])

    def test_no_spaces_block_still_gets_the_buttons(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("tabs", "tabs"), block("files", "files")]})
        self.assertEqual(list(blocks(self.add())), ["tabs", "files", "bots-toggle", "routines-toggle"])

    def test_no_tabs_still_gets_the_spaces(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("s", "spaces")]})
        self.assertEqual(blocks(self.add()), {"s": {"id": "s", "type": "block", "content": SPACES}})
        self.assertIn("palette", self.said.getvalue())

    def test_nothing_to_change_or_to_read_no_layout(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("desk", "win98")]})
        self.layout.add(self.home)
        self.show("gone")
        self.layout.add(self.home)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.switched, [])

    def test_the_layout_it_copies_stays_as_it_was(self):
        before = {"id": "root", "type": "row", "mine": [1], "children": [block("s", "spaces"), {
            "id": "stack", "type": "stack", "active": "tabs", "hidden": True, "children": [block("tabs", "tabs"), block("h", "history", x=1)]}]}
        self.show("mine", before)
        after = self.add()
        self.assertEqual(json.loads((self.home / "layouts/mine.json").read_text()), before)
        self.assertEqual((after["mine"], blocks(after)["h"]), ([1], block("h", "history", x=1)))
        self.assertEqual({k: v for k, v in after["children"][1].items() if k != "children"}, {k: v for k, v in before["children"][1].items() if k != "children"})
        self.assertEqual([p.name for p in sorted((self.home / "layouts").iterdir())], ["herdr-extender.json", "mine.json"])

    def test_floating_blocks_are_looked_at_too(self):
        float_ = {**block("s", "spaces"), "edge": "left", "align": "center", "peek": 52}
        before = {"id": "root", "type": "row", "children": [{"id": "work", "type": "column", "floating": [float_], "children": [block("tabs", "tabs")]}]}
        self.show("mine", before)
        self.assertEqual(self.add()["children"][0]["floating"], [{**float_, "content": SPACES}])
        old = self.routines_version()
        old["floating"] = [{"id": "bar", "type": "row", "edge": "top", "children": old["children"].pop()["children"]}, {**float_, "id": "f"}]
        self.show("herdr-extender", old)
        new = self.add()
        self.assertEqual([c["id"] for c in new["floating"][0]["children"]], ["tabs", "bots-toggle", "routines-toggle", "mine"])
        self.assertEqual(new["floating"][1]["content"], SPACES)

    def test_a_copy_of_this_layout_does_not_get_the_buttons_twice(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("tabs", "tabs")]})
        self.show("copy", self.add())
        self.target.unlink()
        self.assertEqual(list(blocks(self.add())), ["tabs", "bots-toggle", "routines-toggle"])

    def test_a_block_with_the_same_id_stops_it(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("tabs", "tabs"), block("bots-toggle", "other")]})
        self.layout.add(self.home)
        self.assertFalse(self.target.exists())
        old = self.routines_version()
        old["children"].append(block("bots-toggle", "other"))
        self.show("herdr-extender", old)
        self.layout.add(self.home)
        self.assertEqual(json.loads(self.target.read_text()), old)

    def routines_version(self):
        old = {"id": "root", "type": "row", "title": "herdr-extender", "herdr_extender_from": "mine", "children": [
            block("s", "sidebar-spaces"),
            {"id": "tabs-row", "type": "row", "children": [block("tabs", "tabs"), copy.deepcopy(self.layout.ROUTINES), block("mine", "mine")]}]}
        self.show("herdr-extender", old)
        return old

    def test_upgrades_the_routines_version(self):
        old = self.routines_version()
        new = self.add()
        self.assertEqual([c["id"] for c in new["children"][1]["children"]], ["tabs", "bots-toggle", "routines-toggle", "mine"])
        self.assertEqual(new["children"][0], {**old["children"][0], "content": SPACES})
        self.assertEqual((new["herdr_extender_from"], new["herdr_extender_version"]), ("mine", 2))
        self.assertEqual(self.switched, [])

    def test_upgrades_only_once(self):
        self.routines_version()
        new = self.add()
        new["children"][0]["content"] = {"mod": "spaces"}  # The person wants Herdr's list back,
        del new["children"][1]["children"][1]  # and no bots button.
        text = json.dumps(new)
        self.target.write_text(text)
        self.add()
        self.assertEqual(self.target.read_text(), text)

    def test_one_it_did_not_make_is_left_alone(self):
        for text in (json.dumps({"id": "x", "type": "row"}), json.dumps({"id": "root", "type": "row", "children": [block("tabs", "tabs"), block("s", "spaces")]})):
            with self.subTest(text):
                self.target.write_text(text)
                self.show("mine", {"id": "root", "type": "row", "children": [block("tabs", "tabs")]})
                self.layout.add(self.home)
                self.layout.remove(self.home)
                self.assertEqual(self.target.read_text(), text)

    def refuses(self):
        """Uninstalling stops, and nothing was switched or changed."""
        before = {p.name: p.read_bytes() for p in (self.home / "layouts").iterdir()}
        self.switched.clear()
        with self.assertRaises(SystemExit) as stopped:
            self.layout.remove(self.home)
        self.assertIsInstance(stopped.exception.code, str)
        self.assertEqual(({p.name: p.read_bytes() for p in (self.home / "layouts").iterdir()}, self.switched), (before, []))

    def test_what_it_does_not_know_is_left_alone(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("tabs", "tabs")]})
        for version in (3, 77, "2", None):
            with self.subTest(version):
                self.target.write_text(json.dumps({**self.routines_version(), "herdr_extender_version": version}))
                text = self.target.read_text()
                self.layout.add(self.home)
                self.assertEqual(self.target.read_text(), text)
                self.refuses()
        for text in ("{", "[]"):
            with self.subTest(text):
                self.target.write_text(text)
                self.layout.add(self.home)
                self.assertEqual(self.target.read_text(), text)
                self.refuses()

    def test_without_knowing_which_layout_shows_nothing_changes(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("tabs", "tabs")]})
        for shared in ("{", "[]", '{"layout": 1}'):
            with self.subTest(shared):
                self.show("mine")
                self.target.unlink(missing_ok=True)
                self.add()
                (self.home / "shared.json").write_text(shared)
                self.refuses()
                self.target.unlink()
                self.layout.add(self.home)
                self.assertFalse(self.target.exists())
        # No file, or none chosen in it: Herdr shows its own.
        (self.home / "layouts/main.json").write_text(json.dumps({"id": "root", "type": "row", "children": [block("tabs", "tabs")]}))
        for write in (lambda file: file.write_text("{}"), lambda file: file.unlink()):
            write(self.home / "shared.json")
            self.assertEqual(self.add()["herdr_extender_from"], "main")
            self.layout.remove(self.home)
            self.assertFalse(self.target.exists())

    def test_a_save_that_fails_leaves_nothing_behind(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("tabs", "tabs")]})
        for old in (None, self.routines_version()):
            self.show("mine")
            self.target.unlink(missing_ok=True)
            if old:
                self.target.write_text(json.dumps(old))
            before = {p.name: p.read_bytes() for p in (self.home / "layouts").iterdir()}
            self.switched.clear()
            for step in ("write_text", "replace"):
                with self.subTest(step, upgrade=bool(old)):
                    real = Path.write_text

                    def half(path, text, **options):
                        real(path, text[:9], **options)
                        raise OSError("disk full")
                    broken = mock.patch.object(Path, "write_text", half) if step == "write_text" else mock.patch.object(self.layout.os, "replace", side_effect=OSError("no"))
                    with broken, self.assertRaises(SystemExit):
                        self.layout.add(self.home)
                    self.assertEqual(({p.name: p.read_bytes() for p in (self.home / "layouts").iterdir()}, self.switched), (before, []))

    def test_a_removal_that_fails_shows_the_layout_again(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("tabs", "tabs")]})
        self.add()
        self.show("herdr-extender")
        self.switched.clear()
        with mock.patch.object(Path, "unlink", side_effect=OSError("no")), self.assertRaises(SystemExit):
            self.layout.remove(self.home)
        self.assertEqual(self.switched, ["mine", "herdr-extender"])

    def test_removes_only_when_the_other_layout_can_show(self):
        self.show("mine", {"id": "root", "type": "row", "children": [block("tabs", "tabs")]})
        self.add()
        self.show("herdr-extender")
        self.layout.switch = lambda name: False
        with self.assertRaises(SystemExit):
            self.layout.remove(self.home)
        self.layout.switch = lambda name: self.switched.append(name) or True
        (self.home / "layouts/mine.json").unlink()
        with self.assertRaises(SystemExit):
            self.layout.remove(self.home)
        self.assertTrue(self.target.exists())
        self.show("other", {"id": "root"})
        self.switched.clear()
        for _ in range(2):  # Another layout shows: it stays shown.
            self.layout.remove(self.home)
        self.assertEqual(self.switched, [])
        self.assertFalse(self.target.exists())


class BotPathTest(unittest.TestCase):
    def test_a_bot_folder_is_the_one_the_sidebar_takes_it_for(self):
        store = SimpleNamespace(bot_dir=Path("/home/me/.config/herdr-extender/bots"))
        for made, bot in json.loads((ROOT / "tests/bot_paths.json").read_text()):  # folders.test.js has the sidebar's side.
            self.assertEqual(bots.owner(store, {"made": made}), bot, made)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class FolderTest(unittest.TestCase):
    """The mod's folders.js in Node, with a stand-in for the app."""

    def test_folders(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for name in ("folders.js", "api.js", "i18n.js"):
                shutil.copy(ROOT / "mods/herdr-extender" / name, home)
            for name in ("folders.test.js", "bot_paths.json"):
                shutil.copy(ROOT / "tests" / name, home)
            (home / "package.json").write_text('{"type": "module"}')
            app = home / "node_modules/herdr"
            app.mkdir(parents=True)
            (app / "package.json").write_text('{"type": "module", "main": "index.js"}')
            shutil.copy(ROOT / "tests/fake_herdr.js", app / "index.js")
            done = subprocess.run(["node", "--test", "folders.test.js"], cwd=home, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_sidebar(self):
        done = subprocess.run(["node", "--test", ROOT / "tests/sidebar.test.js"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
