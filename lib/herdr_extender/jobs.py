"""What a bot does by itself at set times: it looks around, and it tidies its memory."""

import hashlib
import json
import os
import shutil
from datetime import datetime

from . import bots, cron, notices
from .core import CoreError
from .runner import NO_SUGGESTIONS, PASSED
from .send import QUIET, WAITING, Sender
from .store import ACTIVE, BOT, OPEN, SENT, RoutineError, begun

# The text each starts with, and how often it may run in a day.
JOBS = {"look_around": ("LOOK_AROUND.md", 6), "memory": ("MEMORY_UPKEEP.md", 1)}
TIMEOUT_MINUTES = 20
# One that can't start for so long has missed its time.
LATE_SECONDS = 120
DAY_SECONDS = 24 * 3600


def times(bot, job):
    """When the bot does this, as a cron expression, or None when it doesn't."""
    plan = bot["schedules"]
    if not bot["active"] or not plan[job]:
        return None
    return f"0 */{plan['every_hours']} * * *" if job == "look_around" else "15 3 * * *"


def _of(runs, bot, job):
    """What really ran of a bot's job."""
    return [run for run in runs if (run["bot"], run["job"]) == (bot, job) and run["state"] not in PASSED]


def rests(runs, bot, job, now):
    """Whether it has run often enough today, or failed twice in a row."""
    ran, day = _of(runs, bot, job), lambda when: datetime.fromtimestamp(when).date()
    today = [run for run in ran if day(begun(run)) == now.date()]
    failed = len(ran) > 1 and all(run["state"] == "failed" for run in ran[:2]) and day(begun(ran[0])) == now.date()
    return failed or len(today) >= JOBS[job][1]


def about(store, found, now):
    """For each of these bots when its jobs run next, how they went last, and how many notices nobody has read."""
    runs, unread, now = store.runs(BOT), notices.unread(store), datetime.fromtimestamp(now)
    told = {}
    for bot in found:
        following, last = {}, {}
        for job in JOBS:
            when, ran = times(bot, job), next((run for run in runs if (run["bot"], run["job"]) == (bot["id"], job)), None)
            start = now.replace(hour=23, minute=59) if rests(runs, bot["id"], job, now) else now
            following[job] = cron.parse(when).next_after(start).timestamp() if when else None
            facts = ("state", "reason", "detail", "outcome", "started", "ended")
            last[job] = {"run": ran["id"], **{key: ran[key] for key in facts}} if ran else None
        told[bot["id"]] = {"next": following, "last": last, "unread": unread.get(bot["id"], 0)}
    return told


class Jobs(Sender):
    """A Sender that also starts the bots' own jobs. Their runs are those of BOT."""

    def _queue_jobs(self, now):
        runs, slot = self.store.runs(BOT), now.isoformat(timespec="minutes")
        for bot in bots.every(self.store):
            for job in () if bot.get("error") else JOBS:
                when = times(bot, job)
                if not when or not cron.parse(when).matches(now) or rests(runs, bot["id"], job, now):
                    continue
                if any((run["bot"], run["job"], run.get("slot")) == (bot["id"], job, slot) for run in runs):
                    continue  # The clock was put back.
                self._record(
                    {"id": BOT, "name": bot["name"]}, "schedule", "queued", kind="bot_job", bot=bot["id"], bot_name=bot["name"], job=job, slot=slot,
                    queued_at=self.clock(), started=None, agent=bot["agent"], timeout_minutes=TIMEOUT_MINUTES, owned=True, phase=None,
                    output_source=None, outcome=None, before=None, closing=False, folder=bot["folder"], real=os.path.realpath(bot["folder"]),
                )

    def start_jobs(self):
        """Follows the jobs and starts those whose time has come. Only the tick does."""
        with self.store.routine_lock(BOT, wait=False) as free:
            if not free:
                return
            self._follow_all(BOT)
            for run in reversed([run for run in self.store.runs(BOT) if run["state"] == "queued"]):
                try:
                    self._start_job(run)
                except CoreError:
                    self._change_queued(run, reason="core_unavailable")
                except (OSError, ValueError, KeyError, TypeError) as error:  # One must not hold up the rest.
                    self._change_queued(run, state="failed", reason="start_failed", detail=str(error), ended=self.clock())

    def _start_job(self, run):
        def passed(state, reason):
            self._change_queued(run, state=state, reason=reason, ended=self.clock())

        bot, problem = self._bot(run)
        if problem:
            return passed("skipped", problem)
        if self.clock() - run["queued_at"] >= LATE_SECONDS:
            return passed("missed", run["reason"])
        others, terminals = [r for r in self.store.runs(BOT) if r["bot"] == bot["id"] and r["id"] != run["id"]], self.core.terminals()
        if any(r["state"] in ACTIVE or any(self._goes_on(r, t) for t in terminals) for r in others):
            return passed("skipped", "still_running")
        tasks = self._tasks(bot["id"])
        last = next((r for r in _of(others, bot["id"], run["job"]) if r["state"] not in OPEN), None)
        if run["job"] == "look_around" and last and last["outcome"] == "quiet" and last.get("tasks") == tasks and self.clock() - last["ended"] < DAY_SECONDS:
            return passed("precheck_skipped", "no_change")
        self._claim(run, lambda run: self._prepare(run, tasks))

    def _bot(self, run):
        """The job's bot as it is now, or why it doesn't do that any more."""
        try:
            bot = bots.get(self.store, run["bot"])
        except RoutineError as error:
            return None, "bad_file" if error.code == "bad_file" else "bot_inactive"
        return bot, None if times(bot, run["job"]) else "bot_inactive"

    def _prepare(self, run, tasks):
        """The command of a job and what to note about it."""
        bot, problem = self._bot(run)
        if problem:
            return None, {"state": "skipped", "reason": problem, "ended": self.clock()}
        home = self.store.output_path(BOT, run["id"]).parent
        memory, before = self.store.bot_dir / bot["id"] / "MEMORY.md", None
        if run["job"] == "memory" and memory.exists():
            before = str(home / "MEMORY.before.md")
            shutil.copyfile(memory, before)  # The person can look up what it took out.
        report = self._report_file(run)
        report.parent.mkdir(exist_ok=True)
        prompt = bots.filled(
            bots.template(JOBS[run["job"]][0], bot["language"]), id=bot["id"], name=bot["name"], report=str(report), quiet=QUIET, waiting=WAITING,
        )
        trust = (bot["agent"], bot["permission"]) == ("claude", "full")
        used = {key: bot[key] for key in ("agent", "model", "effort")}
        calm = NO_SUGGESTIONS if bot["agent"] == "claude" else ()
        return [*bots.argv(bot), *calm, "--", prompt], {"trust": trust, "before": before, "tasks": tasks, **used}

    def _tasks(self, bot):
        """Stands for how the bot's sent tasks are now."""
        facts = sorted([run["id"], run["state"], run["reason"], run["ended"]] for run in self.store.runs(SENT) if run.get("bot") == bot)
        return hashlib.sha256(json.dumps(facts).encode()).hexdigest()
