import json
import subprocess
import unittest
from unittest import mock

from herdr_extender import models

HELP = """Usage: claude [options]

Options:
  --effort <level>                      Effort level for the current session
                                        (low, medium, high,
                                        xhigh, max)
  --environment <environment_id>        Create a session (ccpool_...).
  --model <model>                       Model for the current session. Use an
                                        alias for the latest model (e.g.
                                        'fable', 'opus', or 'sonnet') or a
                                        model's full name.
  -n, --name <name>                     Set a 'display' name
"""


def model(slug, priority, efforts=("low", "high"), **facts):
    levels = [{"effort": effort, "description": "x"} for effort in efforts]
    return {"slug": slug, "display_name": slug.upper(), "visibility": "list", "priority": priority, "supported_reasoning_levels": levels,
            "default_reasoning_level": "low", "base_instructions": "secret", **facts}


class ModelsTest(unittest.TestCase):
    def ask(self, agent, out="", code=0, error=None, found="/bin/x"):
        done = mock.Mock(side_effect=error) if error else mock.Mock(return_value=subprocess.CompletedProcess([], code, out, b""))
        with mock.patch.object(models, "find", return_value=found), mock.patch.object(models.subprocess, "run", done):
            answer = models.listing(agent)
        self.called = done
        return answer

    def test_codex_lists_what_it_shows_in_its_order(self):
        rows = [
            model("b", 2), model("a", 2, ("low", "new-level")), model("first", 1, (), display_name="", default_reasoning_level=None), model("hidden", 0, visibility="hide"),
            model("a", 9), {"slug": 5}, "x", model("--bad", 1), model("odd", 3, supported_reasoning_levels="x"), model("half", 4, supported_reasoning_levels=[{"effort": "High!"}, 5, {"effort": "ok"}]),
        ]
        found = self.ask("codex", json.dumps({"models": rows}).encode())
        self.assertEqual({key: found[key] for key in ("agent", "source", "efforts", "problem")}, {"agent": "codex", "source": "bundled", "efforts": [], "problem": None})
        self.assertEqual(found["models"], [
            {"id": "first", "label": "first", "efforts": [], "default_effort": None}, {"id": "a", "label": "A", "efforts": ["low", "new-level"], "default_effort": "low"},
            {"id": "b", "label": "B", "efforts": ["low", "high"], "default_effort": "low"}, {"id": "odd", "label": "ODD", "efforts": [], "default_effort": "low"},
            {"id": "half", "label": "HALF", "efforts": ["ok"], "default_effort": "low"}])
        self.assertEqual(self.called.call_args.args[0], ["/bin/x", "debug", "models", "--bundled"])

    def test_claude_only_gives_examples(self):
        found = self.ask("claude", HELP.encode())
        row = lambda name: {"id": name, "label": name, "efforts": None, "default_effort": None}
        self.assertEqual(found, {
            "agent": "claude", "source": "help", "models": [row("fable"), row("opus"), row("sonnet")], "efforts": ["low", "medium", "high", "xhigh", "max"], "problem": None})
        found = self.ask("claude", b"  --effort <level>  Effort (low, high)\n  --model <model>  Any.\n")
        self.assertEqual((found["models"], found["efforts"], found["problem"]), ([], ["low", "high"], "catalog_empty"))

    def test_what_can_go_wrong(self):
        for problem, options in (
            ("cli_missing", {"found": None}), ("cli_missing", {"error": FileNotFoundError()}), ("catalog_timeout", {"error": subprocess.TimeoutExpired("x", 3)}),
            ("catalog_invalid", {"code": 1}), ("catalog_invalid", {"out": b"{"}), ("catalog_invalid", {"out": b"[]"}), ("catalog_invalid", {"out": b'{"models": 1}'}),
            ("catalog_invalid", {"out": b"\xff"}), ("catalog_invalid", {"out": b" " * (8 * 2 ** 20 + 1)}), ("catalog_empty", {"out": b'{"models": []}'}),
        ):
            with self.subTest(problem, **{key: str(value)[:20] for key, value in options.items()}):
                self.assertEqual(self.ask("codex", **options), {"agent": "codex", "source": "none", "models": [], "efforts": [], "problem": problem})
        self.assertEqual(self.ask("claude", b"nothing here")["problem"], "catalog_empty")

    def test_no_program_of_the_folder_it_runs_in(self):
        with mock.patch.dict(models.os.environ, {"PATH": ".:bin::/no/such"}), mock.patch.object(models.shutil, "which", return_value=None) as which:
            with mock.patch.object(models.Path, "exists", return_value=False):
                self.assertIsNone(models.find("codex"))
        self.assertEqual(which.call_args.kwargs["path"], "/no/such")


if __name__ == "__main__":
    unittest.main()
