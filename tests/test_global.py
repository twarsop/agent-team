"""Tests for the global (user-wide) install. Run: python3 -m unittest discover tests

Each test works on a throwaway copy of this checkout and a fake HOME, so nothing
touches your real home folder or this repo's git hooks.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "init.defaultBranch=main"]


def sh(*cmd, cwd=None, env=None, ok=True):
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if ok and r.returncode != 0:
        raise AssertionError(f"{cmd} exited {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


class GlobalInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home))
        # A bare "origin" plus a checkout of it, like a real clone of agent-team.
        src = self.tmp / "src"
        shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        sh(*GIT, "init", "-q", cwd=src)
        sh(*GIT, "add", "-A", cwd=src)
        sh(*GIT, "commit", "-qm", "init", cwd=src)
        self.origin = self.tmp / "origin.git"
        sh(*GIT, "clone", "-q", "--bare", str(src), str(self.origin))
        self.src = src
        self.checkout = self.tmp / "agent-team"
        sh(*GIT, "clone", "-q", str(self.origin), str(self.checkout))
        self.cli = [sys.executable, str(self.checkout / "bin/agent-team")]

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_cli(self, *args, ok=True):
        return sh(*self.cli, *args, env=self.env, ok=ok)

    def test_global_install_layout(self):
        self.run_cli("install", "--global")
        h = self.home
        self.assertTrue((h / ".claude/agents/governor.md").exists())
        self.assertTrue((h / ".claude/skills/plan-verify/SKILL.md").exists())
        self.assertTrue((h / ".agents/skills/agent-team-plan/SKILL.md").exists())
        for p in (h / ".codex/agents").iterdir():
            tomllib.loads(p.read_text())
        # Support files are referenced by absolute path so they work from any repo.
        support = str(h / ".agent-team")
        gov = (h / ".claude/agents/governor.md").read_text()
        self.assertIn(f"python3 {support}/validate_plan.py", gov)
        self.assertIn("Repository settings", gov)
        self.assertIn(f"{support}/validate_plan.py", (h / ".claude/skills/plan-assemble/SKILL.md").read_text())
        self.assertIn(f"{support}/governor.codex.md", (h / ".codex/AGENTS.md").read_text())
        self.assertNotIn("{{", (h / ".agents/skills/agent-team-plan/SKILL.md").read_text())
        hook = self.checkout / ".git/hooks/post-merge"
        self.assertTrue(os.access(hook, os.X_OK))
        lock = json.loads((h / ".agent-team/lock.json").read_text())
        self.assertEqual(lock["mode"], "global")

    def test_git_pull_rebuilds_global_install(self):
        self.run_cli("install", "--global")
        tester = self.home / ".claude/agents/tester.md"
        self.assertNotIn("NEW RULE", tester.read_text())
        # Publish a change to the role prompt upstream, then pull it.
        role = self.src / "roles/tester.md"
        role.write_text(role.read_text() + "\n- NEW RULE: always run the linter too.\n")
        sh(*GIT, "commit", "-qam", "change tester", cwd=self.src)
        sh(*GIT, "push", "-q", str(self.origin), "main", cwd=self.src)
        sh(*GIT, "pull", "-q", "--ff-only", cwd=self.checkout, env=self.env)
        self.assertIn("NEW RULE", tester.read_text())

    def test_update_command_and_status(self):
        self.run_cli("install", "--global")
        (self.src / "VERSION").write_text("9.9.9\n")
        sh(*GIT, "commit", "-qam", "bump", cwd=self.src)
        sh(*GIT, "push", "-q", str(self.origin), "main", cwd=self.src)
        self.run_cli("update")
        lock = json.loads((self.home / ".agent-team/lock.json").read_text())
        self.assertEqual(lock["version"], "9.9.9")
        self.assertIn("global install: 9.9.9", self.run_cli("status", "--global").stdout)

    def test_existing_codex_agents_md_is_preserved(self):
        agents_md = self.home / ".codex/AGENTS.md"
        agents_md.parent.mkdir(parents=True)
        agents_md.write_text("# My global rules\n")
        self.run_cli("install", "--global")
        self.assertTrue(agents_md.read_text().startswith("# My global rules"))
        self.run_cli("uninstall", "--global")
        self.assertEqual(agents_md.read_text(), "# My global rules\n")
        self.assertFalse((self.home / ".claude/agents/governor.md").exists())
        self.assertFalse((self.home / ".claude/skills/plan-verify").exists())
        self.assertFalse((self.checkout / ".git/hooks/post-merge").exists())

    def test_requires_global_or_target(self):
        r = self.run_cli("install", ok=False)
        self.assertIn("--global", r.stderr)
        r = self.run_cli("install", str(self.home), ok=False)
        self.assertIn("use --global", r.stderr)

    def test_repo_install_still_works_alongside(self):
        self.run_cli("install", "--global")
        repo = self.tmp / "proj"
        repo.mkdir()
        r = self.run_cli("install", str(repo), "--providers", "claude")
        self.assertIn("also a global install", r.stdout)
        gov = (repo / ".claude/agents/governor.md").read_text()
        self.assertIn("python3 .agent-team/validate_plan.py", gov)


if __name__ == "__main__":
    unittest.main()
