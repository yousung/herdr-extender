"""Adds a layout with this mod's buttons and spaces, copied from the one in use; or removes it.

Only a layout this script made is changed or removed: one with "herdr_extender_from".

usage: layout.py add|remove <herdr-app home>
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "herdr-extender"
# 2 has the bots button and the spaces in folders.
VERSION = 2
BOTS = {
    "id": "bots-toggle", "type": "block", "size": {"px": 64},
    "content": {"mod": NAME, "props": {"role": "bots-toggle"}},
}
ROUTINES = {
    "id": "routines-toggle", "type": "block", "size": {"px": 84},
    "content": {"mod": NAME, "props": {"role": "toggle"}},
}


def blocks(node):
    """A node and all in it, the floating ones too."""
    yield node
    for child in [*(node.get("children") or []), *(node.get("floating") or [])]:
        yield from blocks(child)


def add_buttons(layout):
    """Puts the buttons at the end of the row that holds the tabs. False: no tabs here."""
    for node in blocks(layout):
        children = node.get("children") or []
        for index, child in enumerate(children):
            if child.get("id") != "tabs":
                continue
            if node.get("type") == "row":
                children.extend([BOTS, ROUTINES])
            else:
                size = child.pop("size", {"px": 42})
                children[index] = {
                    "id": "tabs-row", "type": "row", "size": size, "resizable": False,
                    "children": [{**child, "size": {"weight": 1}}, BOTS, ROUTINES],
                }
            return True
    return False


def add_bots(layout):
    """Puts the bots button before the routines button, if that is still there."""
    for node in blocks(layout):
        ids = [child.get("id") for child in node.get("children") or []]
        if ROUTINES["id"] in ids:
            node["children"].insert(ids.index(ROUTINES["id"]), BOTS)
            return


def show_spaces(layout):
    """Shows this mod's spaces where the layout shows Herdr's. False: no spaces here."""
    found = False
    for node in blocks(layout):
        content = node.get("content") or {}
        mod, part = content.get("mod"), (content.get("props") or {}).get("part")
        if mod in ("spaces", "sidebar-spaces") or (mod == "sheet-side" and part == "spaces"):
            node["content"] = {"mod": NAME, "props": {"role": "spaces"}}
            found = True
    return found


def shows(layout, role):
    """Whether a layout has this mod in that role."""
    wanted = {"mod": NAME, "props": {"role": role}}
    return any(node.get("content") == wanted for node in blocks(layout))


def clash(layout):
    """An id the layout has twice, or None. Herdr needs them unique."""
    ids = [node["id"] for node in blocks(layout) if node.get("id")]
    return next((name for name in ids if ids.count(name) > 1), None)


def load(path):
    """The layout in a file, or None when it can't be read as one."""
    try:
        layout = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return layout if isinstance(layout, dict) else None


def ours(layout):
    return layout is not None and isinstance(layout.get("herdr_extender_from"), str)


def save(target, layout):
    """Whole or not at all: Herdr reads the file as soon as it changes. False: an id would be there twice."""
    twice = clash(layout)
    if twice:
        print(f"The layout would have two blocks called {twice}, so it was left as it is.")
        return False
    layout["herdr_extender_version"] = VERSION
    new = target.with_name(f".{target.name}.new")
    try:
        new.write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(new, target)
    except OSError as error:
        with contextlib.suppress(OSError):
            new.unlink()
        sys.exit(f"Couldn't write the {NAME} layout: {error}")
    return True


def upgrade(target):
    """Once: what the person changes afterwards stays."""
    layout = load(target)
    if not ours(layout):
        print(f"{target} wasn't made by herdr-extender, so it was left as it is. Rename it to get the buttons.")
        return
    if layout.get("herdr_extender_version", 1) != 1:
        return
    if not shows(layout, "bots-toggle"):
        add_bots(layout)
    show_spaces(layout)
    save(target, layout)


def shown(home):
    """The name of the layout Herdr shows, or None when nobody can tell."""
    try:
        shared = json.loads((home / "shared.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "main"
    except (OSError, ValueError):
        return None
    name = shared.get("layout", "main") if isinstance(shared, dict) else None
    return name if isinstance(name, str) and name else None


def switch(name):
    """False: Herdr is closed or can't be found, so it still shows the other one."""
    app = shutil.which("herdr-app") or str(Path.home() / ".local/bin/herdr-app")
    try:
        done = subprocess.run([app, "do", "layout.switch", json.dumps({"name": name})], capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def add(home):
    target = home / "layouts" / f"{NAME}.json"
    if target.exists():
        upgrade(target)
        return
    before = shown(home)
    if before is None:
        print("Nobody can tell which layout Herdr shows, so no layout was added. Use the command palette.")
        return
    layout = load(home / "layouts" / f"{before}.json")
    if layout is None:
        print(f"The {before} layout can't be read, so no layout was added. Use the command palette.")
        return
    # A layout copied from this one has the buttons already.
    buttons = shows(layout, "toggle") or add_buttons(layout)
    if shows(layout, "toggle") and not shows(layout, "bots-toggle"):
        add_bots(layout)
    spaces = show_spaces(layout)
    if not buttons:
        print(f"The {before} layout has no tab bar, so no button was added. Use the command palette.")
        if not spaces:
            return
    layout.pop("cloned_from", None)
    layout["title"] = NAME
    layout["herdr_extender_from"] = before
    if save(target, layout) and not switch(NAME):
        print(f"Open Herdr and pick the {NAME} layout to see it.")


def remove(home):
    target = home / "layouts" / f"{NAME}.json"
    if not target.exists():
        return
    # Everything that can stop this comes before the first change.
    layout = load(target)
    if layout is None:
        sys.exit(f"{target} can't be read, so nobody can tell whose it is. Repair or delete it, then uninstall again.")
    if not ours(layout):
        print(f"{target} wasn't made by herdr-extender, so it was left.")
        return
    if layout.get("herdr_extender_version", 1) not in (1, VERSION):
        sys.exit(f"{target} is from another version of herdr-extender. Uninstall with that one.")
    now, before = shown(home), layout["herdr_extender_from"]
    if now is None:
        sys.exit(f"Nobody can tell which layout Herdr shows: {home / 'shared.json'} can't be read. Open Herdr, pick another layout, then uninstall again.")
    if now == NAME:
        if load(home / "layouts" / f"{before}.json") is None:
            sys.exit(f"Herdr shows the layout that would be removed, and {before}, the one before it, is gone. Pick another layout in Herdr, then uninstall again.")
        if not switch(before):
            sys.exit(f"Herdr shows the layout that would be removed. Open Herdr, then uninstall again. If you no longer have Herdr, delete {target} first.")
    try:
        target.unlink()
    except OSError as error:
        if now == NAME:
            switch(NAME)
        sys.exit(f"Couldn't remove the {NAME} layout: {error}")


if __name__ == "__main__":
    {"add": add, "remove": remove}[sys.argv[1]](Path(sys.argv[2]))
