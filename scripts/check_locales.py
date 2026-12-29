"""Checks the language packs. Errors fail; missing translations are only listed.

usage: python3 scripts/check_locales.py [folder]
"""

import json
import re
import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "mods/herdr-extender/locales"
CODE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]+)*$")
# A clock is written with whichever of these the language needs.
FREE = {"time.am": {"h12", "h24", "mm"}, "time.pm": {"h12", "h24", "mm"}}


def names(text):
    return set(re.findall(r"\{(\w+)\}", text))


def check(folder):
    """(errors, missing): messages, and the untranslated keys of each language."""
    errors, missing = [], {}
    base = json.loads((folder / "en.json").read_text(encoding="utf-8"))
    for path in sorted(folder.glob("*.json")):
        try:
            pack = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as error:
            errors.append(f"{path.name}: not valid JSON: {error}")
            continue
        if not isinstance(pack, dict):
            errors.append(f"{path.name}: expected an object")
            continue
        if not CODE.match(path.stem):
            errors.append(f"{path.name}: name the file after a language code, such as pt-BR.json")
        if not isinstance(pack.get("_language"), str) or not pack["_language"].strip():
            errors.append(f"{path.name}: _language is missing")
        if not isinstance(pack.get("_translators", []), list):
            errors.append(f"{path.name}: _translators must be a list")
        for key, text in pack.items():
            if key.startswith("_"):
                continue
            if key not in base:
                errors.append(f"{path.name}: unknown key {key}")
            elif not isinstance(text, str) or not text.strip():
                errors.append(f"{path.name}: {key} is empty")
            elif key in FREE:
                if names(text) - FREE[key]:
                    errors.append(f"{path.name}: {key} may only use {sorted(FREE[key])}")
            elif names(text) != names(base[key]):
                errors.append(f"{path.name}: {key} needs exactly {sorted(names(base[key])) or 'no placeholders'}")
        missing[path.stem] = [key for key in base if key not in pack and not key.startswith("_")]
    return errors, missing


def main(folder):
    errors, missing = check(folder)
    for code, keys in missing.items():
        print(f"{code}: " + (f"{len(keys)} not translated yet: {', '.join(keys)}" if keys else "complete"))
    for error in errors:
        print(f"error: {error}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else FOLDER))
