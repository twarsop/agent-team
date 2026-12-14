"""Smoke tests for the agent-team installer. Run: python3 -m unittest discover tests"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parent.parent / "bin" / "agent-team"


def run(*args, ok=True):
    r = subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True)
    if ok and r.returncode != 0:
        raise AssertionError(f"exit {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        (self.repo / "AGENTS.md").write_text("# Project rules\n\nUse tabs.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_install_agents(self):
        run("install", str(self.repo))
        claude = self.repo / ".claude/agents"
        self.assertEqual(
            sorted(p.name for p in claude.iterdir()),
            ["final-reviewer.md", "governor.md", "implementer.md", "tester.md", "unit-reviewer.md"],
        )
        impl = (claude / "implementer.md").read_text()
        self.assertIn("model: sonnet", impl)
        self.assertIn("isolation: worktree", impl)
        self.assertNotIn("Agent", impl.split("---")[1])  # workers can't delegate
        self.assertIn("model: opus", (claude / "final-reviewer.md").read_text())
        self.assertNotIn("{{", (claude / "governor.md").read_text())
        # The repo's own AGENTS.md is left alone.
        self.assertEqual((self.repo / "AGENTS.md").read_text(), "# Project rules\n\nUse tabs.\n")

    def test_reinstall_is_idempotent_and_picks_up_overrides(self):
        run("install", str(self.repo))
        cfg = self.repo / ".agent-team/config.toml"
        cfg.write_text('[settings]\nmax_fix_rounds = 5\ntest_command = "pytest -q"\n')
        r = run("install", str(self.repo))
        self.assertIn("update", r.stdout)
        r = run("install", str(self.repo))
        self.assertNotIn("update", r.stdout.split("agent-team")[0])
        gov = (self.repo / ".claude/agents/governor.md").read_text()
        self.assertIn("up to 5 fix rounds", gov)
        self.assertIn("`pytest -q`", (self.repo / ".claude/agents/tester.md").read_text())

    def test_models_follow_groups(self):
        cfg = self.repo / ".agent-team/config.toml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text('[groups.crew]\nmodel = "haiku"\neffort = "low"\n')
        run("install", str(self.repo))
        agents = self.repo / ".claude/agents"
        for name in ("governor", "final-reviewer"):
            fm = (agents / f"{name}.md").read_text().split("---")[1]
            self.assertIn("model: opus", fm)
            self.assertIn("effort: high", fm)
        for name in ("implementer", "tester", "unit-reviewer"):
            fm = (agents / f"{name}.md").read_text().split("---")[1]
            self.assertIn("model: haiku", fm)
            self.assertIn("effort: low", fm)

    def test_old_tiers_config_still_works(self):
        cfg = self.repo / ".agent-team/config.toml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text('[tiers.high]\nclaude_model = "sonnet"\n')
        r = run("install", str(self.repo))
        self.assertIn("[groups.council]/[groups.crew]", r.stderr)
        fm = (self.repo / ".claude/agents/final-reviewer.md").read_text().split("---")[1]
        self.assertIn("model: sonnet", fm)

    def test_refuses_to_clobber_edits(self):
        run("install", str(self.repo))
        f = self.repo / ".claude/agents/tester.md"
        f.write_text(f.read_text() + "\nmy edit\n")
        r = run("install", str(self.repo), ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("edited", r.stdout)
        run("install", str(self.repo), "--force")

    def test_refuses_foreign_file(self):
        p = self.repo / ".claude/agents/governor.md"
        p.parent.mkdir(parents=True)
        p.write_text("---\nname: governor\n---\nmine\n")
        r = run("install", str(self.repo), ok=False)
        self.assertIn("wasn't created by agent-team", r.stdout)

    def test_removed_files_are_cleaned_up(self):
        run("install", str(self.repo))
        lock_path = self.repo / ".agent-team/lock.json"
        lock = json.loads(lock_path.read_text())
        stale = self.repo / ".claude/agents/old-role.md"
        stale.write_text("old")
        lock["files"][".claude/agents/old-role.md"] = "x"
        lock_path.write_text(json.dumps(lock))
        run("install", str(self.repo))
        self.assertFalse(stale.exists())

    def test_default_governor_and_uninstall(self):
        settings = self.repo / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"permissions": {"allow": []}}))
        run("install", str(self.repo), "--default-governor")
        self.assertEqual(json.loads(settings.read_text())["agent"], "governor")
        run("uninstall", str(self.repo))
        self.assertNotIn("agent", json.loads(settings.read_text()))
        self.assertFalse((self.repo / ".claude/agents/governor.md").exists())
        self.assertEqual((self.repo / "AGENTS.md").read_text(), "# Project rules\n\nUse tabs.\n")
        self.assertTrue((self.repo / ".agent-team/config.toml").exists())


if __name__ == "__main__":
    unittest.main()
