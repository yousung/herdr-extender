"""The models and reasoning efforts the installed agents know, for choosing one."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

SECONDS = 3
MOST_BYTES = 8 * 2 ** 20
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+\[\]-]{0,127}")
EFFORT = re.compile(r"[a-z][a-z0-9_-]{0,31}")
# Neither asks anyone else: Codex tells what came with it, Claude only has its help.
ASK = {"codex": ["debug", "models", "--bundled"], "claude": ["--help"]}


def find(name):
    """The installed program. Never one of the folder this runs in."""
    path = os.pathsep.join(part for part in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(part))
    # The app's PATH may have neither ~/.local/bin nor Homebrew.
    places = (Path.home() / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"))
    return shutil.which(name, path=path) or next((str(place / name) for place in places if (place / name).exists()), None)


def text_of(value, pattern):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def codex(text):
    rows, found = json.loads(text)["models"], {}
    if not isinstance(rows, list):
        raise TypeError("no list")
    shown = [row for row in rows if isinstance(row, dict) and row.get("visibility") == "list" and text_of(row.get("slug"), MODEL)]
    order = lambda row: (row["priority"] if type(row.get("priority")) in (int, float) else float("inf"), row["slug"])
    for row in sorted(shown, key=order):
        levels, label = row.get("supported_reasoning_levels"), row.get("display_name")
        efforts = [level.get("effort") for level in levels if isinstance(level, dict)] if isinstance(levels, list) else []
        found.setdefault(row["slug"], {
            "id": row["slug"], "label": label if isinstance(label, str) and label else row["slug"],
            "efforts": [effort for effort in efforts if text_of(effort, EFFORT)], "default_effort": text_of(row.get("default_reasoning_level"), EFFORT),
        })
    return {"source": "bundled", "models": list(found.values()), "efforts": []}


def claude(text):
    def option(name):
        """What the help says about it, up to the next option."""
        found = re.search(rf"^ +(?:-\w, )?--{name} .*?(?=^ +(?:-\w, )?--\w|\Z)", text, re.M | re.S)
        return found.group() if found else ""

    names = re.findall(r"'([^'\s]+)'", option("model"))  # Examples; it lists no models.
    efforts = [word for group in re.findall(r"\(([a-z0-9_,\s-]+)\)", option("effort")) for word in re.split(r"[\s,]+", group)]
    rows = [{"id": name, "label": name, "efforts": None, "default_effort": None} for name in dict.fromkeys(names) if text_of(name, MODEL)]
    return {"source": "help", "models": rows, "efforts": [effort for effort in efforts if text_of(effort, EFFORT)]}


def listing(agent):
    """What there is to choose from, or why nobody knows. Free text and the agent's own default work all the same."""
    def nothing(problem):
        return {"agent": agent, "source": "none", "models": [], "efforts": [], "problem": problem}

    program = find(agent)
    if not program:
        return nothing("cli_missing")
    try:
        done = subprocess.run([program, *ASK[agent]], stdin=subprocess.DEVNULL, capture_output=True, timeout=SECONDS, cwd="/")
    except subprocess.TimeoutExpired:
        return nothing("catalog_timeout")
    except OSError:
        return nothing("cli_missing")
    if done.returncode or len(done.stdout) > MOST_BYTES:
        return nothing("catalog_invalid")
    try:
        found = {"codex": codex, "claude": claude}[agent](done.stdout.decode("utf-8"))
    except (ValueError, KeyError, TypeError):
        return nothing("catalog_invalid")
    if not found["models"] and not found["efforts"]:
        return nothing("catalog_empty")
    return {"agent": agent, **found, "problem": None if found["models"] else "catalog_empty"}
