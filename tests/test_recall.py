"""`sisi recall WORDS`: a search over the raw record of past sessions. The hooks note where each session's transcript
is; the index is built at query time. Black-box CLI tests and in-process tests in a temporary home and store."""
import json, os, stat, sys, unittest
from unittest import mock
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)


def claude(role, text, when):
    """One line as Claude Code writes it: a user turn is a string, an assistant turn a list of parts."""
    content = text if role == "user" else [{"type": "thinking", "thinking": "private zebra"}, {"type": "text", "text": text}]
    return json.dumps({"type": role, "timestamp": when, "message": {"role": role, "content": content}})


def codex(role, text, when):
    """One line as Codex writes it."""
    return json.dumps({"type": "response_item", "timestamp": when,
                       "payload": {"role": role, "content": [{"type": "input_text" if role == "user" else "output_text", "text": text}]}})


class Recall(unittest.TestCase):
    ENFORCE = False
    setUp, project, sisi, hook, state, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.state,
        test_core.Core.read, test_core.Core.write, test_core.Core.in_process)

    def transcript(self, name, lines):
        path = os.path.join(self.tmp, "logs", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return self.write(path, "".join(l + "\n" for l in lines))

    def two_projects(self):
        """A Claude-style session in alpha (older) and a Codex-style one in beta (newer), each noted by its hooks."""
        self.beta = self.project("beta")
        self.a = self.transcript("a.jsonl", [
            claude("user", "Please keep the build folder outside the worktree", "2026-11-01T10:00:00.000Z"),
            "{this line is not json",
            json.dumps({"type": "summary", "leafUuid": "x"}),
            claude("assistant", "Done: the build folder now lives outside the worktree", "2026-11-01T10:05:00.000Z")])
        self.b = self.transcript("b.jsonl", [
            json.dumps({"type": "session_meta", "payload": {"id": "s2"}}),
            codex("user", "Never share one build folder between workers", "2026-12-01T12:00:00.000Z"),
            codex("assistant", "Each worker gets a build folder of its own", "2026-12-01T12:01:00.000Z")])
        self.assertEqual(self.hook("tick", sid="s1", transcript_path=self.a)[0], 0)
        self.assertEqual(self.hook("prompt", sid="s2", cwd=self.beta, transcriptPath=self.b, prompt="build it")[0], 0)

    def noted(self):
        return [json.loads(l) for l in self.read(self.data, "recall", "sessions.jsonl").splitlines()]

    def recall(self, *args, cwd=None):
        rc, out, err = self.sisi("recall", *args, cwd=cwd)
        self.assertEqual((rc, err), (0, ""), out)
        return out

    def test_the_hooks_note_each_transcript_once_with_its_project(self):
        self.two_projects()
        sub = os.path.join(self.proj, "src")
        os.mkdir(sub)
        self.hook("prompt", sid="s1", cwd=sub, transcript_path=self.a, prompt="carry on")   # the same path again: no second line
        self.hook("prompt", sid="s3", transcript_path=self.a + "2", prompt="You are a worker. Do this task yourself.")
        self.assertEqual(self.state("s1")["transcript"], self.a)
        self.assertEqual(self.state("s2")["transcript"], self.b)
        got = [(r["session"], r["path"], r["cwd"], r["worker"]) for r in self.noted()]
        self.assertEqual(got, [("s1", self.a, self.proj, False), ("s2", self.b, self.beta, False), ("s3", self.a + "2", self.proj, True)])
        self.assertTrue(all(isinstance(r["time"], int) for r in self.noted()))
        self.hook("tick", sid="s4")                                                          # no transcript path: nothing noted
        self.assertNotIn("transcript", self.state("s4"))
        self.assertEqual(len(self.noted()), 3)

    def test_recall_prints_the_matching_turns_newest_first_with_path_and_line(self):
        self.two_projects()
        out = self.recall("--all", "build", "folder")
        hits = [l for l in out.splitlines() if not l.startswith(" ")]
        self.assertEqual([l.split()[-2:] for l in hits], [["%s:3" % self.b, "assistant"], ["%s:2" % self.b, "user"],
                                                          ["%s:4" % self.a, "assistant"], ["%s:1" % self.a, "user"]])
        self.assertTrue(hits[0].startswith("2026-12-01 "), hits[0])
        self.assertEqual(hits[0].split()[2], "beta")
        self.assertEqual(hits[3].split()[2], "alpha")
        self.assertIn("    Never share one build folder between workers", out)             # the person's exact words
        self.assertNotIn("zebra", self.recall("--all", "zebra"))                             # thinking is not a turn's text
        self.assertEqual(len([l for l in self.recall("--all", "-n", "1", "build").splitlines() if not l.startswith(" ")]), 1)
        self.assertIn("%s:1 user" % self.a, self.recall("--all", "outside the worktree", "KEEP"))  # a quoted phrase, any case
        self.assertNotIn(self.a, self.recall("--all", "worktree the outside"))               # ... is a phrase, not three words

    def test_the_default_is_this_project_and_all_searches_every_project(self):
        self.two_projects()
        sub = os.path.join(self.proj, "src")
        os.mkdir(sub)
        here = self.recall("build", cwd=sub)                                                 # any folder of the project
        self.assertIn(self.a, here)
        self.assertNotIn(self.b, here)
        self.assertIn(self.b, self.recall("build", cwd=self.beta))
        none = self.recall("share")
        self.assertEqual(len(none.splitlines()), 1, none)
        self.assertIn("--all", none)
        self.assertIn(self.b, self.recall("--all", "share"))
        rc, out, _ = self.sisi("recall", "--all")
        self.assertEqual(rc, 1)
        self.assertIn("usage:", out)

    def test_a_long_turn_is_shown_as_a_short_piece_around_the_match(self):
        t = self.transcript("long.jsonl", [claude("user", "lorem " * 400 + "the marmot rule " + "ipsum " * 400, "2026-11-02T10:00:00Z")])
        self.hook("tick", sid="s5", transcript_path=t)
        piece = self.recall("marmot").splitlines()[1]
        self.assertIn("the marmot rule", piece)
        self.assertLessEqual(len(piece), 320)

    def test_only_what_was_added_is_read_on_the_next_search(self):
        from sisi import recall
        self.two_projects()
        self.assertEqual(self.in_process(recall.index)[0], 4)                                # the four lines that are turns
        self.assertEqual(self.in_process(recall.index)[0], 0)
        with open(self.a, "a", encoding="utf-8") as f:
            f.write(claude("user", "Also run the linter before a merge", "2026-11-01T11:00:00.000Z") + "\n" + claude("user", "half a li", "")[:40])
        self.assertEqual(self.in_process(recall.index)[0], 1)                                # one new line; the unfinished one waits
        self.assertIn("%s:5 user" % self.a, self.recall("linter"))
        self.assertEqual(self.recall("build").count(self.a + ":"), 2)                        # the old lines are there once
        with open(self.a, "a", encoding="utf-8") as f:
            f.write("\n")                                                                    # the half line ends: read, and not JSON
        self.assertEqual(self.in_process(recall.index)[0], 0)
        self.write(self.a, claude("user", "A fresh record about otters", "2026-11-03T10:00:00Z") + "\n")  # replaced by a shorter file
        self.assertIn("%s:1 user" % self.a, self.recall("otters"))
        self.assertIn("--all", self.recall("linter"))                                        # what it held before is gone

    def test_a_busy_index_is_searched_as_it_is(self):
        from sisi import recall, store
        self.two_projects()
        self.in_process(recall.index)
        with open(self.b, "a", encoding="utf-8") as f:
            f.write(codex("user", "A late word about badgers", "2026-12-02T09:00:00Z") + "\n")
        def held():
            with store.lock("recall"):
                return self.sisi("recall", "--all", "build")[1], self.sisi("recall", "--all", "badgers")[1]
        (old, new), _ = self.in_process(held)
        self.assertIn(self.b + ":2", old)                                                    # it did not wait for the lock
        self.assertNotIn(self.b, new)                                                        # and shows what is there
        self.assertIn(self.b + ":4", self.recall("--all", "badgers"))

    def test_a_linked_transcript_and_anything_not_a_file_are_skipped(self):
        self.two_projects()
        link = os.path.join(self.tmp, "logs", "link.jsonl")
        os.symlink(self.b, link)
        self.hook("tick", sid="s6", transcript_path=link)
        self.hook("tick", sid="s7", transcript_path=os.path.join(self.tmp, "logs"))
        self.hook("tick", sid="s8", transcript_path=os.path.join(self.tmp, "gone.jsonl"))
        self.assertNotIn(self.b, self.recall("share"))                                       # alpha never reads beta's record through the link
        self.assertNotIn("link.jsonl", self.recall("--all", "build"))

    def test_the_index_is_the_persons_alone(self):
        self.two_projects()
        self.recall("build")
        db = os.path.join(self.data, "recall.db")
        self.assertEqual(stat.S_IMODE(os.stat(db).st_mode), 0o600)
        for extra in ("-wal", "-shm"):
            os.path.exists(db + extra) and self.assertEqual(stat.S_IMODE(os.stat(db + extra).st_mode), 0o600)

    def test_without_fts5_it_still_finds_every_word(self):
        from sisi import recall
        self.two_projects()
        def search(*args, cwd=None):
            with mock.patch.object(recall, "FTS", "CREATE VIRTUAL TABLE IF NOT EXISTS turns USING no_such_module(text)"):
                return self.in_process(recall.run, list(args), cwd)
        rc, out = search("--all", "FOLDER", "build")
        self.assertEqual(rc, 0)
        self.assertEqual([l.split()[-2] for l in out.splitlines() if not l.startswith(" ")],
                         ["%s:3" % self.b, "%s:2" % self.b, "%s:4" % self.a, "%s:1" % self.a])
        here = search("build", "outside the", cwd=self.proj)[1]
        self.assertIn(self.a + ":1 user", here)
        self.assertNotIn(self.b, search("build", cwd=self.proj)[1])                          # the project default holds here too
        self.assertNotIn(self.a, search("--all", "fold_r")[1])                               # a typed _ or % is not a wildcard
        import sqlite3
        made = sqlite3.connect(os.path.join(self.data, "recall.db")).execute("SELECT sql FROM sqlite_master WHERE name='turns'").fetchone()[0]
        self.assertNotIn("VIRTUAL", made)
        self.assertIn(self.a + ":1 user", self.recall("build"))                              # and a later sisi with FTS5 reads the plain table

if __name__ == "__main__":
    unittest.main()
