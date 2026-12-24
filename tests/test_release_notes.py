import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "developer" / "developer-release" / "scripts" / "release-notes.mjs"


class ReleaseNotesTest(unittest.TestCase):
    def test_groups_conventional_commits_and_warns_nonconventional(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "a").write_text("1")
            subprocess.run(["git", "add", "a"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "feat(api): add health endpoint"], cwd=repo, check=True)
            subprocess.run(["git", "tag", "v1.0.0"], cwd=repo, check=True)
            (repo / "a").write_text("2")
            subprocess.run(["git", "add", "a"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "fix: correct port"], cwd=repo, check=True)
            (repo / "a").write_text("3")
            subprocess.run(["git", "add", "a"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "update readme"], cwd=repo, check=True)
            subprocess.run(["git", "tag", "v1.1.0"], cwd=repo, check=True)
            r = subprocess.run(
                ["node", str(SCRIPT), "--from", "v1.0.0", "--to", "v1.1.0", "--repo", str(repo)],
                text=True, capture_output=True, check=True,
            )
            out = r.stdout
            self.assertIn("# Release v1.1.0", out)
            self.assertIn("## Исправления", out)
            self.assertIn("correct port", out)
            self.assertIn("## Прочее", out)
            self.assertIn("update readme", out)
            self.assertIn("Предупреждение", out)
            self.assertNotIn("add health endpoint", out)

    def test_missing_from_is_error(self):
        r = subprocess.run(
            ["node", str(SCRIPT), "--to", "HEAD"],
            text=True, capture_output=True,
        )
        self.assertEqual(r.returncode, 2)
        self.assertIn("--from", r.stderr)

    def test_merge_commits_are_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "a").write_text("1")
            subprocess.run(["git", "add", "a"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "feat: base"], cwd=repo, check=True)
            subprocess.run(["git", "tag", "v1.0.0"], cwd=repo, check=True)
            subprocess.run(["git", "checkout", "-q", "-b", "feature"], cwd=repo, check=True)
            (repo / "b").write_text("2")
            subprocess.run(["git", "add", "b"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "fix(ui): button"], cwd=repo, check=True)
            subprocess.run(["git", "checkout", "-q", "master"], cwd=repo, check=True)
            (repo / "c").write_text("3")
            subprocess.run(["git", "add", "c"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "docs: note"], cwd=repo, check=True)
            subprocess.run(["git", "merge", "--no-ff", "-q", "-m", "Merge feature", "feature"], cwd=repo, check=True)
            subprocess.run(["git", "tag", "v1.1.0"], cwd=repo, check=True)
            r = subprocess.run(
                ["node", str(SCRIPT), "--from", "v1.0.0", "--to", "v1.1.0", "--repo", str(repo)],
                text=True, capture_output=True, check=True,
            )
            out = r.stdout
            self.assertIn("## Исправления", out)
            self.assertIn("**ui:** button", out)
            self.assertIn("## Документация", out)
            self.assertNotIn("Merge feature", out)
            self.assertNotIn("Предупреждение", out)


if __name__ == "__main__":
    unittest.main()
