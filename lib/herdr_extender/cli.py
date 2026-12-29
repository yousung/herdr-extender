"""The herdr-extender command. Prints JSON; screens turn its codes into words."""

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime

from . import bots, cron, models, notices
from .core import Core, CoreError
from .jobs import Jobs, about
from .store import ACTIVE, BOT, CHOICES, OPEN, SENT, RoutineError, Store

MARK = "# herdr-extender"


def crontab_lines():
    try:
        done = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    except OSError as error:
        raise RoutineError("cron_failed", str(error)) from error
    if done.returncode and "no crontab" not in done.stderr:
        raise RoutineError("cron_failed", done.stderr.strip())
    # Not splitlines(), which also splits at characters a crontab line may hold.
    return done.stdout.removesuffix("\n").split("\n") if done.returncode == 0 and done.stdout else []


def write_crontab(lines):
    if lines:
        done = subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", capture_output=True, text=True)
    else:
        done = subprocess.run(["crontab", "-r"], capture_output=True, text=True)
    if done.returncode:
        raise RoutineError("cron_failed", done.stderr.strip())


def tick_line(program):
    """Our line. Any other, even one with our mark, is the person's."""
    # An unescaped % ends the command in a crontab.
    return f"* * * * * {shlex.quote(program)} tick >/dev/null 2>&1 {MARK}".replace("%", "\\%")


def cron_installed(program):
    try:
        return tick_line(program) in crontab_lines()
    except RoutineError:
        return False


def set_cron(on, program, keep_off=False):
    ours = tick_line(program)
    for _ in range(3):
        before = crontab_lines()
        off = any(line.lstrip().startswith("#") and line.lstrip("# \t") == ours for line in before)
        if not on:
            lines = [line for line in before if line != ours]
        else:
            lines = before if ours in before or (keep_off and off) else [*before, ours]
        if lines == before:
            return
        if crontab_lines() == before:  # Else someone is editing it: look again.
            return write_crontab(lines)
    raise RoutineError("cron_failed", "the crontab keeps changing")


def view(routine, last_run, now):
    if routine.get("error"):
        return {**routine, "last_run": last_run}
    following = cron.parse(routine["schedule"]).next_after(now) if routine["enabled"] else None
    return {
        **routine,
        "schedule_view": cron.describe(routine["schedule"]),
        "next_run": following.timestamp() if following else None,
        "last_run": last_run,
    }


def look(core, runner):
    """The open spaces, and what went wrong. Runs are followed, but nothing starts."""
    try:
        spaces = core.spaces()
    except CoreError as error:
        return [], str(error)
    runner.reconcile()
    return spaces, None


def listing(store, core, runner, program):
    spaces, problem = look(core, runner)
    last = {}
    # What is on now matters most, and "still running" says nothing about how it went.
    for run in sorted(store.runs(), key=lambda run: (run["state"] not in ACTIVE, run["reason"] == "still_running")):
        last.setdefault(run["routine"], run)
    now = datetime.now()
    return {
        "routines": [view(r, last.get(r["id"]), now) for r in store.routines()],
        "spaces": bots.overview(store, spaces)["spaces"],
        "cron": cron_installed(program),
        "core_error": problem,
        "home": str(store.home),
    }


def bot_listing(store, core, runner, program):
    spaces, problem = look(core, runner)
    found = bots.every(store)
    more = about(store, [bot for bot in found if not bot.get("error")], time.time())
    for bot in found:
        if bot.get("error"):
            continue
        bot.update(space=None, space_error=None, **more[bot["id"]])
        try:
            bot["space"] = (bots.space(store, spaces, bot["id"]) or {}).get("id")
        except RoutineError as error:
            bot["space_error"] = error.code
    return {"bots": found, **bots.overview(store, spaces), "home": str(store.home), "cron": cron_installed(program), "core_error": problem}


def run_listing(store, args):
    # What a bot sent, unless its own jobs are asked for.
    found = [run for run in store.runs(args.id) if args.bot is None or run.get("bot") == args.bot and (args.id or run["routine"] != BOT)]
    if args.open:
        found = [run for run in found if run["state"] in OPEN or run.get("closing")]
    limit = args.limit if args.limit is not None or args.open else 100
    broken = store.broken_runs
    return {"runs": [{**run, "notice": store.notice(run)} if "notice" in run else run for run in found[:limit]], "broken": broken}


def parse_object(text):
    data = json.loads(text)
    if not isinstance(data, dict):
        raise RoutineError("bad_json")
    return data


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise RoutineError("bad_field", message)


def build_parser():
    parser = Parser(prog="herdr-extender", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="routines, spaces and whether cron is set up")
    runs = commands.add_parser("runs", help="run history, newest first")
    runs.add_argument("--id")
    runs.add_argument("--limit", type=int, help="100, or all with --open")
    runs.add_argument("--open", action="store_true", help="only those that aren't over")
    runs.add_argument("--bot", help="only those this bot sent")
    unfinished = commands.add_parser("unfinished", help="how many runs aren't over, for install.sh")
    either = unfinished.add_mutually_exclusive_group()
    either.add_argument("--hold", action="store_true", help="when all are over, let nothing start until --release, for ten minutes at most")
    either.add_argument("--release", action="store_true")
    unfinished.add_argument("--removed", action="store_true", help="with --release: commands from before stay refused, also after a new install")
    output = commands.add_parser("output", help="what a finished run left")
    output.add_argument("id")
    output.add_argument("run")
    save = commands.add_parser("save", help="save a routine given as JSON")
    save.add_argument("data")
    save.add_argument("--id")
    create = commands.add_parser("create", help="for agents: a new routine, paused until the person turns it on")
    create.add_argument("data")
    for name in ("enable", "disable", "delete", "run"):
        commands.add_parser(name).add_argument("id")
    commands.add_parser("bots", help="bots, the spaces they can send tasks to, and the sidebar's folders")
    save = commands.add_parser("bot-save", help="save a bot given as JSON")
    save.add_argument("data")
    save.add_argument("--id")
    save.add_argument("--language", help="of a new bot's SOUL.md and MEMORY.md, and of what it does by itself")
    commands.add_parser("bot-delete").add_argument("id")
    commands.add_parser("bot-models", help="the models and efforts the installed agent knows").add_argument("agent", choices=CHOICES["agent"])
    claimed = commands.add_parser("bot-notices", help="what to tell the person about the bots' runs")
    claimed.add_argument("--claim", action="store_true", required=True, help="nobody gets it again")
    seen = commands.add_parser("bot-seen", help="the person has opened this run of the bot")
    seen.add_argument("id")
    seen.add_argument("run")
    commands.add_parser("bot-trust", help="answer whether Claude may work in the bot's own folder, in its new chat").add_argument("terminal")
    work = commands.add_parser("space-folder", help="set the folder tasks for a space run in; an empty path clears it")
    work.add_argument("space")
    work.add_argument("path")
    send = commands.add_parser(
        "send", help="have a new agent do a task in a space, and wait for its result",
        usage="herdr-extender send [options] SPACE TASK\n       herdr-extender send [options] --folder FOLDER TASK",
    )
    send.add_argument("space", nargs="?", help="id or exact name")
    send.add_argument("task")
    send.add_argument("--folder", help="every space in this sidebar folder instead: id or exact name")
    send.add_argument("--agent", choices=CHOICES["agent"], help="claude unless you say so")
    send.add_argument("--timeout-minutes", type=int, default=60)
    send.add_argument("--bot", help="id of the bot that sends it")
    send.add_argument("--session", action="store_true", help="type it into the one agent already open there, in the middle of its conversation")
    wait = commands.add_parser("wait", help="wait again for tasks that were sent")
    wait.add_argument("runs", nargs="+", metavar="RUN")
    for waits in (send, wait):
        waits.add_argument("--wait", type=int, default=540, metavar="SECONDS", help="then come back with things as they are (540)")
    commands.add_parser("cancel", help="call off a task that hasn't started").add_argument("run")
    scheduled = commands.add_parser("run-scheduled")
    scheduled.add_argument("id")
    commands.add_parser("tick", help="called by cron every minute")
    schedule = commands.add_parser("cron")
    schedule.add_argument("action", choices=("install", "remove", "status"))
    schedule.add_argument("--keep-off", action="store_true", help="for updates: leave it off when the person turned the line into a comment")
    return parser


def dispatch(args, store, core, runner, program):
    if args.command == "list":
        return listing(store, core, runner, program)
    if args.command == "runs":
        return run_listing(store, args)
    if args.command == "unfinished":
        if args.removed and not args.release:
            raise RoutineError("bad_field", "removed")
        if args.release:
            store.release(args.removed)
        return store.hold() if args.hold else store.unfinished()
    if args.command == "output":
        return {"output": store.output(args.id, args.run)}
    if args.command in ("save", "create"):
        data = parse_object(args.data)
        with store.lock():
            if args.command == "create":
                return {"id": store.save({**data, "enabled": False})}
            return {"id": store.save(data, args.id)}
    if args.command in ("enable", "disable"):
        with store.lock():
            store.set_enabled(args.id, args.command == "enable")
        return {"id": args.id}
    if args.command == "delete":
        runner.delete(args.id)
        return {"id": args.id}
    if args.command == "bots":
        return bot_listing(store, core, runner, program)
    if args.command == "bot-save":
        data = parse_object(args.data)
        with store.lock():
            return {"id": bots.save(store, data, args.id, args.language)}
    if args.command == "bot-delete":
        with store.lock():
            bots.delete(store, args.id)
        return {"id": args.id}
    if args.command == "bot-models":
        return models.listing(args.agent)
    if args.command == "bot-notices":
        items, unread = notices.claim(store, time.time()), notices.unread(store)
        return {"items": items, "unread": sum(unread.get(bot["id"], 0) for bot in bots.every(store))}
    if args.command == "bot-seen":
        return {"id": notices.seen(store, args.id, args.run, time.time())}
    if args.command == "bot-trust":
        return {"answered": runner.trust_chat(args.terminal)}
    if args.command == "space-folder":
        spaces = core.spaces()
        with store.lock():
            space = bots.set_work_folder(store, spaces, args.space, args.path)
        runner.drop_unset()
        return {"id": space}
    if args.command == "send":
        began = runner.ticks()
        runner.limit(args.wait, began)
        sent = runner.send(args.task, args.space, args.folder, args.agent, args.timeout_minutes, args.bot, args.session)
        return {"results": runner.wait(sent, args.wait, began)}
    if args.command == "wait":
        store.check_removing()
        return {"results": runner.wait(args.runs, args.wait)}
    if args.command == "cancel":
        return {"results": [runner.cancel(args.run)]}
    if args.command in ("run", "run-scheduled"):
        return {"run": runner.start(args.id, "manual" if args.command == "run" else "schedule")}
    if args.command == "tick":
        try:
            due = runner.due()
            for routine in due:
                # Apart, so a slow precheck holds up neither this tick nor the others.
                subprocess.Popen(
                    [program, "run-scheduled", routine], start_new_session=True,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
        finally:  # Trouble with the schedule doesn't hold up what is on already.
            runner.reconcile()
            runner.advance()
            runner.start_jobs()
            runner.answer(SENT, BOT)
        return {"started": due}
    if args.action == "status":
        return {"on": tick_line(program) in crontab_lines()}
    set_cron(args.action == "install", program, args.keep_off)
    return {"cron": cron_installed(program)}


def main(argv=None, program=None):
    store, core = Store(), Core()
    try:
        args = build_parser().parse_args(argv)
        result = dispatch(args, store, core, Jobs(store, core, os.environ.get("HC_TERMINAL_ID")), program or sys.argv[0])
    except RoutineError as error:
        result = {"error": error.code, "detail": error.detail}
    except json.JSONDecodeError as error:
        result = {"error": "bad_json", "detail": str(error)}
    except CoreError as error:
        result = {"error": "core_failed", "detail": str(error)}
    print(json.dumps(result, ensure_ascii=False))
    return 1 if "error" in result else 0
