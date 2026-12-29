import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CRONTAB = """#!/bin/sh
f="$HOME/crontab.txt"
[ -f "$HOME/broken" ] && { echo "crontab: not allowed" >&2; exit 1; }
case "$1" in
  -l) [ -f "$f" ] && cat "$f" || { echo "crontab: no crontab for me" >&2; exit 1; } ;;
  -r) rm "$f" ;;
  -) cat > "$f" ;;
esac
"""
LAYOUT = {"title": "mine", "type": "column", "children": [{"id": "tabs", "type": "block", "size": {"px": 42}}]}


class InstallTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.app = self.home / ".config/herdr-app"
        (self.app / "layouts").mkdir(parents=True)
        (self.app / "layouts/mine.json").write_text(json.dumps(LAYOUT))
        self.show("mine")
        (self.home / "bin").mkdir()
        for name, text in {"crontab": CRONTAB, "herdr-app": '#!/bin/sh\n[ -f "$HOME/closed" ] && exit 1\necho "$@" >> "$HOME/app.log"\n'}.items():
            (self.home / "bin" / name).write_text(text)
            (self.home / "bin" / name).chmod(0o755)
        self.env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.home}/bin:{os.environ['PATH']}"}
        for name in ("XDG_CONFIG_HOME", "HERDR_APP_HOME", "HERDR_EXTENDER_HOME"):
            self.env.pop(name, None)

    def show(self, layout):
        (self.app / "shared.json").write_text(json.dumps({"layout": layout}))

    def install(self, *args):
        return subprocess.run(["sh", ROOT / "install.sh", *args], capture_output=True, text=True, env=self.env)

    def test_uninstall_leaves_only_the_routines(self):
        crontab = self.home / "crontab.txt"
        crontab.write_text("1 2 * * * mine\n")
        for _ in range(2):  # The second is an update.
            done = self.install()
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(crontab.read_text().count("# herdr-extender"), 1)
        self.assertIn(f"* * * * * {self.home}/.local/bin/herdr-extender tick", crontab.read_text())
        self.assertTrue((self.app / "mods/herdr-extender/main.js").exists())
        self.assertIn("routines-toggle", (self.app / "layouts/herdr-extender.json").read_text())
        routine = self.home / ".config/herdr-extender/routines/r-1.md"
        routine.parent.mkdir(parents=True, exist_ok=True)
        routine.write_text("kept")

        self.show("herdr-extender")
        done = self.install("--uninstall")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(crontab.read_text(), "1 2 * * * mine\n")
        self.assertEqual(json.loads((self.app / "layouts/mine.json").read_text()), LAYOUT)
        self.assertIn('{"name": "mine"}', (self.home / "app.log").read_text().splitlines()[-1])
        self.assertEqual(routine.read_text(), "kept")
        left = [p for p in self.home.rglob("*herdr-extender*") if p != self.home / ".config/herdr-extender"]
        self.assertEqual(left, [])
        self.assertEqual(self.install("--uninstall").returncode, 0)

    def test_uninstall_waits_until_the_layout_can_be_switched(self):
        self.install()
        self.show("herdr-extender")
        (self.home / "closed").touch()
        done = self.install("--uninstall")
        self.assertEqual(done.returncode, 1)
        self.assertIn("Open Herdr", done.stderr)
        self.assertTrue((self.app / "layouts/herdr-extender.json").exists())
        self.assertTrue((self.app / "mods/herdr-extender/main.js").exists())
        (self.home / "closed").unlink()
        # Even without the command, its crontab line goes.
        (self.home / ".local/bin/herdr-extender").unlink()
        self.assertEqual(self.install("--uninstall").returncode, 0)
        self.assertFalse((self.home / "crontab.txt").exists())

    def tree(self):
        """Every file but the ones that only log."""
        return {str(p.relative_to(self.home)): p.read_bytes() for p in self.home.rglob("*") if p.is_file() and p.name not in ("app.log", "broken", "closed", ".lock")}

    def test_a_failed_first_install_leaves_nothing(self):
        before = self.tree()
        (self.home / "broken").touch()
        self.assertEqual(self.install().returncode, 1)
        self.assertEqual(self.tree(), before)

    def test_a_failed_update_leaves_what_was_there(self):
        self.install()
        old = self.app / "mods/herdr-extender/main.js"
        old.write_text("old")
        (self.home / ".local/share/herdr-extender/lib/old").write_text("old")
        before = self.tree()
        (self.home / "broken").touch()
        self.assertEqual(self.install().returncode, 1)
        self.assertEqual(self.tree(), before)
        (self.home / "broken").unlink()
        self.assertEqual(self.install().returncode, 0)
        self.assertNotEqual(old.read_text(), "old")
        self.assertFalse((self.home / ".local/share/herdr-extender/lib/old").exists())
        self.assertEqual([p for p in self.home.rglob("*") if p.name.endswith((".new", ".old", "-new", "-old"))], [])

    def test_a_layout_that_fails_takes_the_new_crontab_line_back(self):
        before = self.tree()
        (self.app / "layouts").chmod(0o500)
        self.addCleanup((self.app / "layouts").chmod, 0o700)
        self.assertEqual(self.install().returncode, 1)
        (self.app / "layouts").chmod(0o700)
        self.assertEqual(self.tree(), before)

    def test_an_update_keeps_a_line_that_was_turned_off(self):
        self.install()
        crontab = self.home / "crontab.txt"
        crontab.write_text("# " + crontab.read_text())
        off = crontab.read_text()
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(crontab.read_text(), off)

    def test_uninstall_waits_for_runs_and_a_broken_crontab(self):
        self.install()
        self.show("herdr-extender")
        run = self.home / ".config/herdr-extender/runs/r-1/20261226-090000-abcd/run.json"
        run.parent.mkdir(parents=True)
        facts = {"id": run.parent.name, "routine": "r-1", "name": "x", "trigger": "manual", "state": "running", "reason": None, "detail": "",
                 "terminal": "t1", "started": 1.0, "ended": None, "seen": 1.0, "worked": 0, "turn": 0}
        run.write_text(json.dumps(facts))
        before = self.tree()
        done = self.install("--uninstall")
        self.assertEqual((done.returncode, self.tree()), (1, before))
        self.assertIn("Still running or waiting: 1", done.stderr)
        run.write_text(json.dumps({**facts, "state": "done", "ended": 2.0}))
        before = self.tree()
        (self.home / "broken").touch()
        self.assertEqual((self.install("--uninstall").returncode, self.tree()), (1, before))

    def failing(self, name, when):
        """A command that fails when its arguments match, and works otherwise."""
        real = shutil.which(name)
        path = self.home / "bin" / name
        path.write_text(f'#!/bin/sh\ncase "$*" in {when}) exit 77 ;; esac\nexec {real} "$@"\n')
        path.chmod(0o755)
        self.addCleanup(path.unlink, missing_ok=True)
        return path

    def test_a_move_that_fails_leaves_what_was_there(self):
        self.install()
        (self.app / "mods/herdr-extender/main.js").write_text("old")
        self.show("herdr-extender")
        before = self.tree()
        places = (".local/share/herdr-extender", ".local/bin/herdr-extender", "mods/herdr-extender")
        for place in places:
            for args in ((), ("--uninstall",)):
                for when in (f'*"{place} "*', f'*"{place}"'):  # Away from its place, and into it.
                    if args and not when.endswith('*'):
                        continue
                    if not args and when.endswith('*') and place == ".local/bin/herdr-extender":
                        continue  # An update never takes the command away.
                    with self.subTest(place=place, args=args, when=when):
                        fake = self.failing("mv", when)
                        done = self.install(*args)
                        fake.unlink()
                        self.assertNotEqual(done.returncode, 0)
                        after = self.tree()
                        if not when.endswith('*'):
                            # Putting it back fails, too, so the script has to say where it is.
                            self.assertIn("Not everything could be put back", done.stderr)
                            kept = [p for p in self.home.rglob("old") if ".herdr-extender." in str(p)]
                            self.assertEqual(len(kept), 1)
                            shutil.move(kept[0], self.home / place if place.startswith(".local") else self.app / place)
                            for left in [p for p in self.home.rglob(".herdr-extender.*")]:
                                shutil.rmtree(left)
                            after = self.tree()
                        self.assertEqual(after, before)

    def test_a_backup_that_cannot_be_written_leaves_the_command(self):
        self.install()
        before = self.tree()
        fake = self.home / "bin/cp"
        fake.write_text(f'#!/bin/sh\n[ "$1" = -pP ] && ulimit -f 0\nexec {shutil.which("cp")} "$@"\n')
        fake.chmod(0o755)
        self.assertNotEqual(self.install().returncode, 0)
        fake.unlink()
        self.assertEqual(self.tree(), before)

    def test_a_command_from_before_the_removal_is_told_after_a_new_install(self):
        self.install()
        marks = lambda: {p.name: p.read_bytes() for p in (self.home / ".config/herdr-extender").glob("*") if p.is_file() and p.name != ".lock"}
        before = marks()
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(marks(), before)  # An update is no removal.
        self.assertEqual(self.install("--uninstall").returncode, 0)
        once = marks()
        self.assertNotEqual(once, before)
        self.install()
        self.assertEqual(marks(), once)

    def test_the_command_is_there_all_through_an_update(self):
        self.install()
        real, command = shutil.which("mv"), self.home / ".local/bin/herdr-extender"
        fake = self.home / "bin/mv"
        fake.write_text(f'#!/bin/sh\n{real} "$@" || exit\n[ -x "{command}" ] || echo "$*" >> "$HOME/missing"\n')
        fake.chmod(0o755)
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse((self.home / "missing").exists())

    def test_files_that_look_like_backups_are_not_ours(self):
        self.install()
        mine = [self.home / ".local/share/herdr-extender.old", self.home / ".local/bin/herdr-extender.old", self.app / "mods/.herdr-extender-old"]
        for path in mine:
            path.write_text("mine")
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.install("--uninstall").returncode, 0)
        self.assertEqual([path.read_text() for path in mine], ["mine"] * 3)

    def test_a_failure_leaves_the_crontab_as_it_was(self):
        crontab = self.home / "crontab.txt"
        other = "* * * * * /elsewhere/herdr-extender tick >/dev/null 2>&1 # herdr-extender\n"
        self.install()
        crontab.write_text("# " + crontab.read_text() + other)
        self.show("herdr-extender")
        (self.home / "closed").touch()
        before = self.tree()
        self.assertEqual((self.install("--uninstall").returncode, self.tree()), (1, before))
        (self.home / "closed").unlink()
        self.assertEqual(self.install("--uninstall").returncode, 0)

        self.show("mine")
        crontab.write_text(other)
        (self.app / "layouts").chmod(0o500)
        self.addCleanup((self.app / "layouts").chmod, 0o700)
        self.assertEqual((self.install().returncode, crontab.read_text()), (1, other))

    def test_uninstall_keeps_the_layout_when_herdr_cannot_be_found(self):
        self.install()
        self.show("herdr-extender")
        (self.home / "bin/herdr-app").unlink()
        # Only what the scripts need, so that a real herdr-app isn't found.
        for tool in ("sh", "python3", "dirname", "mkdir", "mktemp", "mv", "cp", "rm", "find", "chmod", "cat"):
            (self.home / "bin" / tool).symlink_to(shutil.which(tool))
        self.env["PATH"] = str(self.home / "bin")
        before = self.tree()
        done = self.install("--uninstall")
        self.assertEqual((done.returncode, self.tree()), (1, before))
        self.assertIn("Open Herdr", done.stderr)

    def test_nothing_starts_while_it_is_being_removed(self):
        self.install()
        command = self.home / ".local/bin/herdr-extender"
        (self.home / "bin/crontab").write_text(CRONTAB.replace('case "$1" in', f'[ -x "{command}" ] && "{command}" send --folder none hello > "$HOME/sent" 2>&1\ncase "$1" in', 1))
        self.assertEqual(self.install("--uninstall").returncode, 0)
        self.assertIn("removing", (self.home / "sent").read_text())
        self.assertFalse((self.home / ".config/herdr-extender/removing").exists())

    def test_a_run_nobody_can_read_stops_the_removal(self):
        self.install()
        run = self.home / ".config/herdr-extender/runs/r-1/20261226-090000-abcd/run.json"
        run.parent.mkdir(parents=True)
        run.write_text('{"state": "running", "worked": "x"}')
        before = self.tree()
        done = self.install("--uninstall")
        self.assertEqual((done.returncode, self.tree()), (1, before))
        self.assertIn(str(run.parent.name), done.stderr)

    def test_says_why_the_crontab_did_not_change(self):
        (self.home / "broken").touch()
        done = self.install()
        self.assertEqual(done.returncode, 1)
        self.assertIn("not allowed", done.stderr)


if __name__ == "__main__":
    unittest.main()
