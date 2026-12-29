import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LocaleTest(unittest.TestCase):
    check = staticmethod(load("check_locales").check)

    def packs(self, **packs):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for code, pack in packs.items():
            (Path(folder.name) / f"{code}.json").write_text(pack if isinstance(pack, str) else json.dumps(pack))
        return self.check(Path(folder.name))

    def test_shipped_packs_are_complete(self):
        errors, missing = self.check(ROOT / "mods/herdr-extender/locales")
        self.assertEqual(errors, [])
        # Others may be partial.
        self.assertEqual((missing["en"], missing["ko"]), ([], []))

    def test_partial_pack_is_fine_and_mistakes_are_not(self):
        en = {"_language": "English", "a": "at {time}", "b": "b", "time.am": "{h12}:{mm} AM"}
        self.assertEqual(self.packs(en=en, fr={"_language": "Français", "time.am": "{h24}h{mm}"}), ([], {"en": [], "fr": ["a", "b"]}))
        for bad in ({"a": "à {tmie}"}, {"a": "à"}, {"c": "c"}, {"b": ""}, {"time.am": "{hour}"}):
            with self.subTest(bad):
                self.assertEqual(len(self.packs(en=en, fr={"_language": "Français", **bad})[0]), 1)
        self.assertEqual(len(self.packs(en=en, fr="{")[0]), 1)
        self.assertEqual(len(self.packs(en=en, fr={})[0]), 1)

    def test_every_key_the_screens_name_exists(self):
        base = json.loads((ROOT / "mods/herdr-extender/locales/en.json").read_text())
        for path in (ROOT / "mods/herdr-extender").glob("*.js"):
            for key in re.findall(r'\b(?:t|say)\((?:[^)"]*\? )?"([a-z_]+\.[a-z0-9_.]+)"', path.read_text()):
                self.assertIn(key, base, path.name)

