"""What the person is told about a bot's runs. Herdr itself tells about every agent it shows a pane of."""

from . import bots
from .runner import PASSED
from .store import BOT, KINDS, OPEN, RUN, SENT, RoutineError

# The person did it, or the task may be running all the same.
UNTOLD = ("cancelled", "start_unknown", "delivery_unknown")


def kind(run):
    """What there is to tell about it, or None."""
    if run["routine"] == BOT:
        return {"waiting": "permission", "failed": "failed", "done": "done" if run["outcome"] == "finding" else None}.get(run["state"])
    if run["routine"] == SENT and run.get("bot") and run["state"] == "failed" and not run["terminal"] and run["reason"] not in UNTOLD:
        return "failed"
    return None


def note(store, run, now):
    """Keeps the run's notice up to date with its state. Before the run is written."""
    what, old = kind(run), run.get("notice")
    asks = what == "permission"
    about = {"turn": run.get("waits") if asks else None, "text": run["detail"] if asks else None}
    # Older versions didn't write all of that; such a notice is taken for the same.
    same = lambda notice: notice["type"] == what and all(notice.get(key) in (None, value) for key, value in about.items())
    if what and old and same(old):
        run["notice"] = {**old, **about}
        return
    told = run.get("told") or []
    told = [notice for notice in (told if isinstance(told, list) else [told]) if isinstance(notice, dict) and "type" in notice and "created_at" in notice]
    if old:
        run["told"] = told = [*(notice for notice in told if notice["created_at"] != old["created_at"]), old]
        del run["notice"]
    if what:  # Another question is another notice, but not one that comes back.
        before = next((notice for notice in told if same(notice)), None)
        run["notice"] = {**(before or {"type": what, "created_at": now, "suppressed": _suppressed(store, run, what)}), **about}


def _suppressed(store, run, what):
    if run["routine"] == BOT and run.get("shown"):
        return True  # The person gave it a pane, so Herdr tells about it.
    try:
        if not bots.wants(bots.get(store, run["bot"]), what):
            return True
    except RoutineError:
        return True
    if run["routine"] != BOT or what != "failed":
        return False
    others = (r for r in store.runs(BOT) if (r["bot"], r["job"]) == (run["bot"], run["job"]) and r["id"] != run["id"] and r["state"] not in (*OPEN, *PASSED))
    last = next(others, None)
    return bool(last) and (last["state"], last["reason"], last["detail"]) == ("failed", run["reason"], run["detail"])  # The same again is no news.


def _told(store):
    """Every run there is something to tell about, newest first, with its notice."""
    return [(run, notice) for run in store.runs() if run.get("bot") for notice in [store.notice(run)] if notice]


def claim(store, now):
    """What hasn't been told yet, one item for each bot. Whoever gets it tells it: nobody gets it again."""
    items = []
    with store.lock():
        told = [(run, n) for run, n in _told(store) if not n["suppressed"] and n["claimed_at"] is None and n["read_at"] is None]
        for bot in bots.every(store) if told else ():
            mine = [(run, n["type"]) for run, n in told if run["bot"] == bot["id"] and not bot.get("error") and bots.wants(bot, n["type"])]
            if not mine:
                continue
            run, what = min(mine, key=lambda one: KINDS.index(one[1]))
            for each, _ in mine:
                store.mark(each, "claimed_at", now)
            items.append({
                "bot": bot["id"], "name": bot["name"], "counts": {k: sum(w == k for _, w in mine) for k in KINDS},
                "latest": {"run": run["id"], "routine": run["routine"], "job": run.get("job"), "type": what},
            })
    return items


def seen(store, bot, run, now):
    """The person has opened it."""
    with store.lock():
        bots.folder(store, bot)
        found = next((r for routine in (BOT, SENT) for r in [store.run(routine, run)] if r and r.get("bot") == bot), None) if RUN.match(run) else None
        if not found:
            raise RoutineError("not_found", run)
        store.mark(found, "read_at", now)
    return run


def unread(store):
    """How many notices of each bot nobody has opened, those it was silent about too."""
    counts = {}
    for run, notice in _told(store):
        counts[run["bot"]] = counts.get(run["bot"], 0) + (notice["read_at"] is None)
    return counts
