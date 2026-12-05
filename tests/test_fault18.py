"""Tests for fault18: organize --record revert and drops.jsonl failure handling."""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

try:  # the module, not its class: its tests must not run twice
    from tests import support
except ImportError:
    import support

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = os.path.expanduser("~")


def tree():
    out = hashlib.sha1()
    for p in sorted(glob.glob(os.path.join(REPO, "sisi", "*")) + glob.glob(os.path.join(REPO, "canon", "*"))):
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out.update(p.encode() + f.read())
    return out.hexdigest()


class Fault18(unittest.TestCase):
    def setUp(self):
        before = tree()
        self.addCleanup(lambda: self.assertEqual(tree(), before, "a test wrote into the product tree"))
        book = os.path.join(REAL_HOME, ".claude", "CLAUDE.md")
        mine = self.read(book) if os.path.exists(book) else None
        self.addCleanup(lambda: self.assertEqual(self.read(book) if os.path.exists(book) else None, mine, "a test wrote the person's own rules file"))
        self.tmp = tempfile.mkdtemp(prefix="sisi-f18-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        self.env = dict(
            os.environ,
            HOME=self.tmp,
            SISI_DATA=self.data,
            SISI_STATE=os.path.join(self.tmp, "state"),
            SISI_LIB=os.path.join(self.tmp, "lib"),
            CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "claude"),
        )
        for name in ("SISI_SESSION_ID", "CLAUDE_ENV_FILE", "XDG_DATA_HOME", "XDG_STATE_HOME", "CODEX_HOME", "CLAUDE_CODE_ENTRYPOINT"):
            self.env.pop(name, None)
        support.point_env_file(self)  # scratch file in the temp folder; the real one is guarded
        self.proj = os.path.join(self.tmp, "alpha")
        os.makedirs(self.proj)
        for args in (["init", "-q"], ["config", "gc.auto", "0"], ["config", "maintenance.auto", "false"],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "start"]):
            subprocess.run(["git"] + args, cwd=self.proj, check=True, stdin=subprocess.DEVNULL, capture_output=True)
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"enforce": False}}))

    def sisi(self, *args, cwd=None, sid=None, stdin="", timeout=30):
        env = dict(self.env, SISI_SESSION_ID=sid) if sid else self.env
        out_f = os.path.join(self.tmp, "stdout.tmp")
        err_f = os.path.join(self.tmp, "stderr.tmp")
        with open(out_f, "w+", encoding="utf-8") as fo, open(err_f, "w+", encoding="utf-8") as fe:
            r = subprocess.run(
                [sys.executable, os.path.join(REPO, "bin", "sisi")] + list(args),
                cwd=cwd or self.proj,
                env=env,
                input=stdin,
                stdout=fo,
                stderr=fe,
                text=True,
                timeout=timeout,
            )
            fo.seek(0)
            fe.seek(0)
            return r.returncode, fo.read(), fe.read()

    def write(self, *parts):
        path = os.path.join(*parts[:-1])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(parts[-1])
        return path

    def read(self, *parts):
        with open(os.path.join(*parts), encoding="utf-8") as f:
            return f.read()

    def _seed_rules(self, user_text, proj_text):
        up = self.write(self.data, "rules", "user.md", user_text)
        pp = self.write(self.proj, ".sisi", "rules.md", proj_text)
        return up, pp

    def _organize(self, name, user_text, proj_text, extra="", timeout=30):
        ans = self.write(self.tmp, name, "## user\n" + user_text + "## project\n" + proj_text + extra)
        rc_b, out_b, err_b = self.sisi("rules", "organize")
        self.assertEqual((rc_b, err_b), (0, ""), out_b)
        return self.sisi("rules", "organize", "--record", ans, timeout=timeout)

    # (1) Second organize --record leaving .sisi/rules.md unchanged, then revert
    def test_revert_after_second_organize_leaving_project_unchanged(self):
        up, pp = self._seed_rules(
            "- User rule one [retro 2026-11-20]\n- User rule two [retro 2026-11-20]\n",
            "- Keep project rule [owner 2026-11-20]\n",
        )
        rc, out, err = self._organize("a1.md", "- User rule first [retro 2026-11-20]\n", "- Keep project rule [owner 2026-11-20]\n")
        self.assertEqual((rc, err), (0, ""), out)
        rc, out, err = self._organize("a2.md", "- User rule second [retro 2026-11-20]\n", "- Keep project rule [owner 2026-11-20]\n")
        self.assertEqual((rc, err), (0, ""), out)

        rc, out, err = self.sisi("rules", "revert")
        self.assertEqual((rc, err), (0, ""), out)
        self.assertNotIn("missing", out)
        self.assertIn("undone:", out)
        self.assertEqual(self.read(up), "- User rule first [retro 2026-11-20]\n")
        self.assertEqual(self.read(pp), "- Keep project rule [owner 2026-11-20]\n")

        # Second revert re-applies the second organize
        rc, out, err = self.sisi("rules", "revert")
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(self.read(up), "- User rule second [retro 2026-11-20]\n")
        self.assertEqual(self.read(pp), "- Keep project rule [owner 2026-11-20]\n")

    def test_revert_after_second_organize_with_only_metadata_change(self):
        up, pp = self._seed_rules(
            "- User rule one [retro 2026-11-20]\n",
            "- Keep project rule [owner 2026-11-20]\n",
        )
        rc, out, err = self._organize("a1.md", "- User rule kept [retro 2026-11-20]\n", "- Keep project rule [owner 2026-11-20]\n")
        self.assertEqual((rc, err), (0, ""), out)
        # Add a retro record so organized.json changes on the second organize while both rule files stay identical
        self.write(self.data, "retro.jsonl", json.dumps({"ts": "2026-11-21T10:00:00", "no_gap": "ok", "term": "time", "better": "earlier"}) + "\n")
        rc, out, err = self._organize("a2.md", "- User rule kept [retro 2026-11-20]\n", "- Keep project rule [owner 2026-11-20]\n")
        self.assertEqual((rc, err), (0, ""), out)

        rc, out, err = self.sisi("rules", "revert")
        self.assertEqual((rc, err), (0, ""), out)
        self.assertNotIn("missing", out)
        self.assertIn("undone:", out)
        self.assertEqual(self.read(up), "- User rule kept [retro 2026-11-20]\n")
        self.assertEqual(self.read(pp), "- Keep project rule [owner 2026-11-20]\n")

    # (2) Failed drops.jsonl append during organize --record
    def test_organize_drops_symlink_refused_before_changes(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        ext = self.write(self.tmp, "outside.jsonl", '{"outside": 1}\n')
        dp = os.path.join(self.data, "rules", "drops.jsonl")
        os.symlink(ext, dp)

        rc, out, err = self._organize("a.md", "- User rule kept [owner 2026-11-20]\n", p_before)
        self.assertEqual((rc, err), (1, ""), out)
        self.assertNotIn("Traceback", out + err)
        self.assertIn("symlink", out)
        self.assertTrue(os.path.islink(dp))
        self.assertEqual(self.read(ext), '{"outside": 1}\n')
        self.assertEqual(self.read(up), u_before)
        self.assertEqual(self.read(pp), p_before)

    def test_organize_drops_dangling_symlink_refused_before_changes(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        dp = os.path.join(self.data, "rules", "drops.jsonl")
        os.symlink(os.path.join(self.tmp, "missing.jsonl"), dp)

        rc, out, err = self._organize("a.md", "- User rule kept [owner 2026-11-20]\n", p_before)
        self.assertEqual((rc, err), (1, ""), out)
        self.assertNotIn("Traceback", out + err)
        self.assertIn("symlink", out)
        self.assertTrue(os.path.islink(dp))
        self.assertEqual(self.read(up), u_before)
        self.assertEqual(self.read(pp), p_before)

    def test_organize_drops_readonly_refused_before_changes(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        dp = self.write(self.data, "rules", "drops.jsonl", '{"prior": 1}\n')
        os.chmod(dp, 0o444)
        self.addCleanup(lambda: os.path.exists(dp) and os.chmod(dp, 0o644))

        rc, out, err = self._organize("a.md", "- User rule kept [owner 2026-11-20]\n", p_before)
        self.assertEqual((rc, err), (1, ""), out)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(self.read(dp), '{"prior": 1}\n')
        self.assertEqual(self.read(up), u_before)
        self.assertEqual(self.read(pp), p_before)

    def test_organize_drops_unreadable_refused_without_wiping_history(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        dp = self.write(self.data, "rules", "drops.jsonl", '{"prior": 1}\n')
        os.chmod(dp, 0o000)
        self.addCleanup(lambda: os.path.exists(dp) and os.chmod(dp, 0o644))

        rc, out, err = self._organize("a.md", "- User rule kept [owner 2026-11-20]\n", p_before)
        os.chmod(dp, 0o644)
        self.assertEqual((rc, err), (1, ""), out)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(self.read(dp), '{"prior": 1}\n')
        self.assertEqual(self.read(up), u_before)
        self.assertEqual(self.read(pp), p_before)

    def test_organize_drops_directory_refused_before_changes(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        dp = os.path.join(self.data, "rules", "drops.jsonl")
        os.mkdir(dp)

        rc, out, err = self._organize("a.md", "- User rule kept [owner 2026-11-20]\n", p_before)
        self.assertEqual((rc, err), (1, ""), out)
        self.assertNotIn("Traceback", out + err)
        self.assertTrue(os.path.isdir(dp))
        self.assertEqual(self.read(up), u_before)
        self.assertEqual(self.read(pp), p_before)

    def test_organize_drops_readonly_rules_dir_no_half_written_state(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule to drop [retro 2026-11-20]\n- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        rules_dir = os.path.join(self.data, "rules")
        os.chmod(rules_dir, 0o555)
        self.addCleanup(lambda: os.path.exists(rules_dir) and os.chmod(rules_dir, 0o755))

        rc, out, err = self._organize("a.md", "- User rule kept [owner 2026-11-20]\n", "- Project rule kept [owner 2026-11-20]\n")
        os.chmod(rules_dir, 0o755)
        self.assertEqual((rc, err), (1, ""), out)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(self.read(up), u_before)
        self.assertEqual(self.read(pp), p_before)
        self.assertFalse(os.path.exists(os.path.join(rules_dir, "drops.jsonl")))

    def test_organize_drops_writeonly_refused_without_wiping_history(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        dp = self.write(self.data, "rules", "drops.jsonl", '{"prior": 1}\n')
        os.chmod(dp, 0o200)
        self.addCleanup(lambda: os.path.exists(dp) and os.chmod(dp, 0o644))

        rc, out, err = self._organize("a.md", "- User rule kept [owner 2026-11-20]\n", p_before)
        os.chmod(dp, 0o644)
        self.assertEqual((rc, err), (1, ""), out)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(self.read(dp), '{"prior": 1}\n')
        self.assertEqual(self.read(up), u_before)
        self.assertEqual(self.read(pp), p_before)

    def test_organize_drops_fifo_refused_without_hanging(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        ans = self.write(self.tmp, "a.md", "## user\n- User rule kept [owner 2026-11-20]\n## project\n" + p_before)
        self.assertEqual(self.sisi("rules", "organize")[0], 0)
        dp = os.path.join(self.data, "rules", "drops.jsonl")
        os.mkfifo(dp)

        rc, out, err = self.sisi("rules", "organize", "--record", ans, timeout=2)
        self.assertEqual((rc, err), (1, ""), out)
        self.assertNotIn("Traceback", out + err)
        self.assertIn("not a regular file", out)
        self.assertEqual(self.read(up), u_before)
        self.assertEqual(self.read(pp), p_before)

    def test_organize_drops_over_64kb_still_succeeds(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        big_line = json.dumps({"ts": "2026-11-01T00:00:00", "rule": "x" * 200, "problem": None, "reason": "old"}) + "\n"
        dp = self.write(self.data, "rules", "drops.jsonl", big_line * 300)  # > 64,000 bytes
        self.assertGreater(os.path.getsize(dp), 64000)

        rc, out, err = self._organize("a.md", "- User rule kept [owner 2026-11-20]\n", p_before)
        self.assertEqual((rc, err), (0, ""), out)
        lines = self.read(dp).splitlines()
        self.assertEqual(len(lines), 301)
        self.assertEqual(json.loads(lines[-1])["rule"], "- User rule to drop [retro 2026-11-20]")

    def test_organize_drops_over_limit_refused_before_changes(self):
        u_before = "- User rule to drop [retro 2026-11-20]\n- User rule kept [owner 2026-11-20]\n"
        p_before = "- Project rule kept [owner 2026-11-20]\n"
        up, pp = self._seed_rules(u_before, p_before)
        dp = self.write(self.data, "rules", "drops.jsonl", "x\n" * 1000005)  # > 2,000,000 bytes

        rc, out, err = self._organize("a.md", "- User rule kept [owner 2026-11-20]\n", p_before)
        self.assertEqual((rc, err), (1, ""), out)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(self.read(up), u_before)
        self.assertEqual(self.read(pp), p_before)


if __name__ == "__main__":
    unittest.main()
