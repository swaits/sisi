"""`sisi recall WORDS`: a search over what was said in past sessions. The hooks note where each session's transcript
is; the index (words only, no text) is built at query time. Black-box CLI tests and in-process tests in a temporary home and store."""
import json, os, sqlite3, stat, sys, threading, time, unittest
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

    def build(self, deadline=1e9):
        """Index every noted transcript now; returns (done, total)."""
        from sisi import recall
        def go():
            db = recall._open()
            try:
                return recall._index(db, recall._noted()[0], time.monotonic() + deadline)
            finally:
                db.close()
        return self.in_process(go)[0]

    def query(self, sql, *params):
        db = sqlite3.connect(os.path.join(self.data, "recall.db"))
        try:
            return db.execute(sql, params).fetchall()
        finally:
            db.close()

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

    def test_identical_copies_of_a_quoted_line_are_one_result_with_a_count_and_the_original_is_still_shown(self):
        rule = "- re: colours. It looks like vomit [owner 2026-11-27]"
        copies = [claude("user", "Task %d.\n\nRules:\n%s\n%s" % (i, "- keep it simple\n" * 8, rule), "2026-12-01T10:00:%02dZ" % i) for i in range(50)]
        t = self.transcript("dupes.jsonl", [claude("user", "the colours: it looks like vomit to me", "2026-11-27T10:00:00Z")] + copies)
        self.hook("tick", sid="s5", transcript_path=t)
        out = self.recall("--all", "looks like vomit")
        hits = [l for l in out.splitlines() if not l.startswith(" ")]
        self.assertEqual([l.split()[-2:] for l in hits], [["%s:51" % t, "user"], ["%s:1" % t, "user"]], out)
        self.assertIn("(50 copies, first 2026-12-01)", out)
        self.assertEqual(out.count("copies"), 1)
        self.assertEqual(len(self.recall("--all", "-n", "1", "looks like vomit").splitlines()), 2)  # -n counts results, not copies

    def test_a_long_turn_is_shown_as_a_short_piece_around_the_match(self):
        t = self.transcript("long.jsonl", [claude("user", "lorem " * 400 + "the marmot rule " + "ipsum " * 400, "2026-11-02T10:00:00Z")])
        self.hook("tick", sid="s5", transcript_path=t)
        piece = self.recall("marmot").splitlines()[1]
        self.assertIn("the marmot rule", piece)
        self.assertLessEqual(len(piece), 320)

    def test_only_what_was_added_is_read_on_the_next_search(self):
        self.two_projects()
        self.build()
        self.assertEqual(self.query("SELECT count(*) FROM turns"), [(4,)])                   # the four lines that are messages
        self.build()
        self.assertEqual(self.query("SELECT count(*) FROM turns"), [(4,)])
        with open(self.a, "a", encoding="utf-8") as f:
            f.write(claude("user", "Also run the linter before a merge", "2026-11-01T11:00:00.000Z") + "\n" + claude("user", "half a li", "")[:40])
        self.build()
        self.assertEqual(self.query("SELECT count(*) FROM turns"), [(5,)])                   # one new line; the unfinished one waits
        self.assertIn("%s:5 user" % self.a, self.recall("linter"))
        self.assertEqual(self.recall("build").count(self.a + ":"), 2)                        # the old lines are there once
        with open(self.a, "a", encoding="utf-8") as f:
            f.write("\n")                                                                    # the half line ends: read, and not JSON
        self.build()
        self.assertEqual(self.query("SELECT count(*) FROM turns"), [(5,)])
        self.write(self.a, claude("user", "A fresh record about otters", "2026-11-03T10:00:00Z") + "\n")  # replaced by a shorter file
        self.assertIn("%s:1 user" % self.a, self.recall("otters"))
        self.assertIn("--all", self.recall("linter"))                                        # what it held before is gone

    def test_a_busy_index_is_searched_as_it_is(self):
        from sisi import recall, store
        self.two_projects()
        self.build()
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

    def test_transcripts_beside_a_noted_one_are_found_with_their_project(self):
        gamma = self.project("gamma")
        def put(folder, name, *lines):
            path = os.path.join(self.tmp, "harness", "projects", folder, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            return self.write(path, "".join(l + "\n" for l in lines))
        said = lambda word: claude("user", "A note about %s" % word, "2026-10-01T10:00:00Z")
        noted = put("-a", "s1.jsonl", said("the noted okapi"))
        same = put("-a", "s2.jsonl", said("a flamingo in the same folder"))                  # no cwd anywhere: no project
        beside = put("-b", "s3.jsonl", json.dumps({"type": "summary"}), "{not json", json.dumps({"cwd": os.path.join(gamma, "sub")}), said("a heron in the next folder"))
        os.symlink(beside, os.path.join(os.path.dirname(noted), "link.jsonl"))
        put("-a", "notes.txt", said("a stoat in a text file"))
        put("-a", "deeper/d.jsonl", said("a lynx two folders down"))
        put("-b", "x.jsonl/y.jsonl", said("a civet in a folder named like a transcript"))
        put(".", "top.jsonl", said("a vole in the parent itself"))
        self.hook("tick", sid="s1", cwd=self.proj, transcript_path=noted)
        self.assertEqual(self.build(), (3, 3))
        self.assertEqual(self.query("SELECT path, project FROM files ORDER BY path"), [(noted, self.proj), (same, ""), (beside, gamma)])
        self.assertIn(same + ":1", self.recall("--all", "flamingo"))
        self.assertNotIn(same, self.recall("flamingo"))                                      # found only with --all
        self.assertIn(beside + ":4", self.recall("heron", cwd=gamma))
        self.assertNotIn(beside, self.recall("heron"))
        for word in ("stoat", "lynx", "civet", "vole"):                                      # not a .jsonl file, too deep, a folder, not beside
            self.assertIn("No past message", self.recall("--all", word))
        self.assertEqual(len(self.noted()), 1)                                               # what was found is not noted
        from sisi import recall
        with mock.patch.object(recall, "FTS", "CREATE VIRTUAL TABLE IF NOT EXISTS words USING no_such_module(text)"):   # a Python without FTS5 finds them too
            self.assertIn(beside + ":4", self.in_process(recall.run, ["heron"], gamma)[1])
            self.assertNotIn(beside, self.in_process(recall.run, ["heron"], self.proj)[1])

    def test_the_index_is_the_persons_alone(self):
        self.two_projects()
        self.recall("build")
        db = os.path.join(self.data, "recall.db")
        self.assertEqual(stat.S_IMODE(os.stat(db).st_mode), 0o600)
        for extra in ("-wal", "-shm"):
            os.path.exists(db + extra) and self.assertEqual(stat.S_IMODE(os.stat(db + extra).st_mode), 0o600)

    def test_without_fts5_it_scans_the_transcripts_and_builds_no_index(self):
        from sisi import recall
        self.two_projects()
        def search(*args, cwd=None):
            with mock.patch.object(recall, "FTS", "CREATE VIRTUAL TABLE IF NOT EXISTS words USING no_such_module(text)"):
                return self.in_process(recall.run, list(args), cwd)
        rc, out = search("--all", "FOLDER", "build")
        self.assertEqual(rc, 0)
        self.assertEqual([l.split()[-2] for l in out.splitlines() if not l.startswith(" ")],
                         ["%s:3" % self.b, "%s:2" % self.b, "%s:4" % self.a, "%s:1" % self.a])
        here = search("build", "outside the", cwd=self.proj)[1]
        self.assertIn(self.a + ":1 user", here)
        self.assertNotIn(self.b, search("build", cwd=self.proj)[1])                          # the project default holds here too
        self.assertNotIn(self.a, search("--all", "fold_r")[1])                               # a typed _ or % is not a wildcard
        self.assertNotIn("zebra", search("--all", "zebra")[1])
        self.assertFalse(os.path.exists(os.path.join(self.data, "recall.db")))               # nothing was indexed
        self.recall("build")                                                                 # a Python with FTS5 builds the index ...
        self.assertIn(self.a + ":1 user", search("--all", "outside")[1])                     # ... and one without still reads the transcripts
        self.assertEqual(len([l for l in search("--all", "-n", "1", "build")[1].splitlines() if not l.startswith(" ")]), 1)

    def test_a_scan_with_no_time_left_says_how_far_it_got(self):
        from sisi import recall
        self.two_projects()
        with mock.patch.object(recall, "FTS", "CREATE VIRTUAL TABLE IF NOT EXISTS words USING no_such_module(text)"), mock.patch.object(recall, "BUDGET", -1):
            out = self.in_process(recall.run, ["--all", "build"])[1]
        self.assertIn("searched 0 of 2 transcripts", out.splitlines()[-1])

    def test_the_index_holds_only_message_words_and_stays_small(self):
        big = "grep output line " * 3000                                                    # 51 KB of tool result
        lines = []
        for i in range(60):
            lines += [claude("user", "Question number %d about the quokka" % i, "2026-11-01T10:%02d:00Z" % i),
                      json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
                          {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "echo wombat " + big}}, {"type": "text", "text": "Answer %d from the agent" % i}]}}),
                      json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "ocelot " + big}]}}),
                      json.dumps({"type": "attachment", "attachment": {"type": "file", "content": "narwhal " + big}}),
                      json.dumps({"type": "system", "content": "meerkat " + big}),
                      json.dumps({"request": {"messages": [{"role": "user", "content": [{"type": "text", "text": "pangolin " + big}]}]}})]
        t = self.transcript("big.jsonl", lines)
        self.hook("tick", sid="s1", transcript_path=t)
        out = self.recall("--all", "-n", "100", "quokka")
        self.assertEqual(len([l for l in out.splitlines() if not l.startswith(" ")]), 60)
        for word in ("wombat", "ocelot", "narwhal", "meerkat", "pangolin", "grep"):          # tool calls and results, records, blobs: not searched
            self.assertIn("No past message", self.recall("--all", word))
        self.assertIn(" assistant", self.recall("--all", "agent", "Answer", "59"))          # the text block next to a tool call is
        size = sum(os.path.getsize(os.path.join(self.data, n)) for n in os.listdir(self.data) if n.startswith("recall.db"))
        ratio = size / os.path.getsize(t)
        self.assertLess(ratio, 0.1, "db %d bytes, transcript %d bytes" % (size, os.path.getsize(t)))
        with open(os.path.join(self.data, "recall.db"), "rb") as f:
            self.assertNotIn(b"Question number 7 about", f.read())                           # no message text is stored, only its words

    def test_a_hit_is_read_back_and_skipped_when_its_line_changed_or_the_file_is_gone(self):
        self.two_projects()
        self.recall("--all", "build")
        # the same line number now holds something else: the stale hit is not shown
        self.write(self.a, claude("user", "Something else entirely", "2026-11-01T10:00:00.000Z") + "\n" + claude("user", "x", "2026-11-01T10:00:01Z") + "\n")
        os.utime(self.a, (1, 1))
        out = self.recall("--all", "outside", "worktree")
        self.assertNotIn(self.a + ":1", out)
        os.remove(self.b)                                                                    # gone: not shown, and its rows are dropped
        self.assertNotIn(self.b, self.recall("--all", "build"))
        self.assertEqual(self.query("SELECT count(*) FROM files WHERE path = ?", self.b), [(0,)])
        self.assertEqual(self.query("SELECT count(*) FROM turns WHERE file NOT IN (SELECT id FROM files)"), [(0,)])

    def test_a_search_indexes_for_a_while_then_says_what_is_left(self):
        from sisi import recall
        self.two_projects()
        with mock.patch.object(recall, "BUDGET", -1):
            rc, out = self.in_process(recall.run, ["--all", "build"])
        self.assertEqual(out.splitlines()[-1], "indexed 0 of 2 transcripts; run again to finish")
        self.assertEqual(self.build(), (2, 2))
        self.assertNotIn("run again", self.recall("--all", "build"))
        # a long transcript stops mid-file when the time is up and goes on from there
        t = self.transcript("long2.jsonl", [claude("user", "Message %d about gerbils" % i, "2026-11-04T10:00:00Z") for i in range(300)])
        self.hook("tick", sid="s5", transcript_path=t)
        clock = iter([0] + [100] * 10)
        with mock.patch.object(recall.time, "monotonic", lambda: next(clock)):
            def part():
                db = recall._open()
                try:
                    return recall._index(db, {t: {"cwd": self.proj}}, 3)
                finally:
                    db.close()
            self.in_process(part)
        self.assertEqual(self.query("SELECT count(*) FROM turns WHERE file = (SELECT id FROM files WHERE path = ?)", t), [(256,)])
        self.assertEqual(self.build(), (3, 3))
        self.assertEqual(self.query("SELECT count(*) FROM turns WHERE file = (SELECT id FROM files WHERE path = ?)", t), [(300,)])

    def test_a_damaged_or_unusable_index_never_gives_a_traceback(self):
        self.two_projects()
        db = os.path.join(self.data, "recall.db")
        self.write(db, "this is not a database " * 500)                                      # damaged: deleted and built again
        self.assertIn(self.a + ":1", self.recall("--all", "outside"))
        self.assertEqual(stat.S_IMODE(os.stat(db).st_mode), 0o600)
        os.remove(db)
        os.symlink(os.path.join(self.tmp, "elsewhere.db"), db)                               # a link: one line, exit 1, nothing written through it
        rc, out, err = self.sisi("recall", "--all", "build")
        self.assertEqual((rc, err, len(out.splitlines())), (1, "", 1), out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "elsewhere.db")))
        os.remove(db)
        os.mkdir(db)                                                                         # not a file at all
        rc, out, err = self.sisi("recall", "--all", "build")
        self.assertEqual((rc, err, len(out.splitlines())), (1, "", 1), out)
        self.assertNotIn("Traceback", out)
        os.rmdir(db)
        self.assertEqual(self.sisi("recall", "--all", "build")[0], 0)                        # the link or folder gone: it works again

    def test_an_index_of_the_older_kind_is_replaced(self):
        self.two_projects()
        db = sqlite3.connect(os.path.join(self.data, "recall.db"))
        db.execute("CREATE TABLE turns(text, path)")
        db.execute("INSERT INTO turns VALUES('old stored text', 'x')")
        db.commit()
        db.close()
        self.assertIn(self.a, self.recall("--all", "build"))
        with open(os.path.join(self.data, "recall.db"), "rb") as f:
            self.assertNotIn(b"old stored text", f.read())

    def test_two_first_opens_at_once_make_one_schema(self):
        from sisi import recall
        def both():
            gate, errs = threading.Barrier(4), []
            def one():
                try:
                    gate.wait()
                    recall._open().close()
                except Exception as e:
                    errs.append(e)
            ts = [threading.Thread(target=one) for _ in range(4)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            return errs
        self.assertEqual(self.in_process(both)[0], [])
        self.assertEqual(sorted(n for (n,) in self.query("SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('turns', 'files', 'words')")), ["files", "turns", "words"])

    def test_the_newest_note_of_a_transcript_wins_and_the_notes_are_kept_one_per_path(self):
        self.two_projects()
        beta = self.beta
        self.hook("tick", sid="s9", cwd=beta, transcript_path=self.a)                       # the same transcript, noted again from beta
        self.assertEqual(len(self.noted()), 3)
        self.assertIn(self.a, self.recall("build", cwd=beta))                                # the newest note's project
        self.assertNotIn(self.a, self.recall("build"))
        lines = self.read(self.data, "recall", "sessions.jsonl").splitlines()
        self.assertEqual(len(lines), 2)                                                      # compacted: one per path, the newest kept
        self.assertEqual(sorted(json.loads(l)["session"] for l in lines), ["s2", "s9"])
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.data, "recall", "sessions.jsonl")).st_mode), 0o600)

    def test_the_notes_file_is_the_persons_alone(self):
        self.two_projects()
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.data, "recall", "sessions.jsonl")).st_mode), 0o600)

    def test_a_transcript_with_no_good_time_is_dated_now(self):
        t = self.transcript("notime.jsonl", [json.dumps({"type": "user", "message": {"role": "user", "content": "A quiet word about aardvarks"}})])
        os.utime(t, (0, 0))
        self.hook("tick", sid="s5", transcript_path=t)
        self.assertEqual(self.recall("aardvarks").split()[0], time.strftime("%Y-%m-%d"))

    def test_an_overlong_unfinished_line_is_not_read_from_its_start_again(self):
        from sisi import recall
        t = self.transcript("huge.jsonl", [claude("user", "First note about lemurs", "2026-11-05T10:00:00Z")])
        self.hook("tick", sid="s5", transcript_path=t)
        with mock.patch.object(recall, "CAP", 2000):
            self.build()
            with open(t, "a", encoding="utf-8") as f:
                f.write('{"type": "user", "message": {"role": "user", "content": "' + "x" * 5000)   # a huge line, not finished
            self.build()
            size = os.path.getsize(t)
            self.assertEqual(self.query("SELECT off, line, scan FROM files"), [(size - 5000 - len('{"type": "user", "message": {"role": "user", "content": "'), 1, size)])
            with open(t, "a", encoding="utf-8") as f:
                f.write('"}}\n' + claude("user", "Last note about tapirs", "2026-11-05T11:00:00Z") + "\n")
            self.build()
            self.assertEqual(self.query("SELECT line, scan FROM files"), [(3, 0)])           # the huge line was skipped and counted
            self.assertEqual(self.query("SELECT line FROM turns ORDER BY line"), [(1,), (3,)])
        self.assertIn(t + ":3 user", self.recall("tapirs"))

    def test_a_replaced_transcript_is_read_again_even_when_it_is_longer(self):
        self.two_projects()
        self.recall("--all", "build")
        new = self.a + ".new"
        self.write(new, "".join(claude("user", "Fresh talk %d about otters" % i, "2026-11-06T10:00:00Z") + "\n" for i in range(8)))
        os.replace(new, self.a)                                                              # another file now, bigger than the old offset
        out = self.recall("--all", "otters")
        self.assertEqual(out.count(self.a + ":"), 8)
        self.assertNotIn("outside the worktree", self.recall("--all", "worktree"))

    def test_what_is_printed_has_no_control_characters_and_never_trips_on_the_terminal(self):
        t = self.transcript("ctl.jsonl", [claude("user", "Paint it \x1b[31mred\x1b]0;evil title\x07 and \x9b2J then say caf\u00e9 \u2603 for marmots", "2026-11-07T10:00:00Z")])
        self.hook("tick", sid="s5", transcript_path=t)
        out = self.recall("marmots")
        self.assertFalse([c for c in out if ord(c) < 32 and c != "\n" or 0x7f <= ord(c) <= 0x9f], repr(out))
        self.assertIn("marmots", out)
        self.env["PYTHONIOENCODING"] = "ascii"                                               # a terminal that is not UTF-8
        rc, out, err = self.sisi("recall", "marmots")
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("caf? ? for marmots", out)

    def test_n_must_be_at_least_one(self):
        self.two_projects()
        for bad in ("0", "-1", "x", "", "\u00b2"):
            rc, out, _ = self.sisi("recall", "-n", bad, "build")
            self.assertEqual(rc, 1, bad)
            self.assertIn("usage:", out)
        self.assertEqual(self.sisi("recall", "-n", "1", "--all", "build")[0], 0)

    def test_rule_shows_the_turns_before_the_line_it_was_learned_at(self):
        t = self.transcript("learn.jsonl", [claude("user" if i % 2 == 0 else "assistant", "Turn %d of the talk" % i, "2026-11-08T10:%02d:00Z" % i) for i in range(12)])
        sources = os.path.join(self.data, "rules", "sources.jsonl")
        os.makedirs(os.path.dirname(sources))
        self.write(sources, "".join(json.dumps(r) + "\n" for r in (
            {"rule": "Check the row counts before every export", "scope": "user", "time": "2026-11-08T10:30:00", "session": "s1", "transcript": t, "line": 9},
            {"rule": "Keep the build folder outside", "scope": "project", "time": "2026-11-08T10:40:00", "session": "s1", "transcript": None, "line": None})))
        out = self.recall("--rule", "check the row")
        self.assertIn("Check the row counts before every export [user 2026-11-08T10:30:00]", out)
        shown = [l.split()[0] for l in out.splitlines()[1:]]
        self.assertEqual(shown, ["%s:%d" % (t, k) for k in range(4, 10)])                    # the last six messages up to line 9
        self.assertIn("Turn 8 of the talk", out)
        self.assertNotIn("Turn 9 of", out)                                                   # line 10 is after it
        self.assertIn("was not recorded", self.recall("--rule", "- Keep the build"))
        self.assertIn("No recorded source for a rule starting \"Nothing like it\"", self.recall("--rule", "Nothing like it"))
        self.assertEqual(self.sisi("recall", "--rule")[0], 1)

    def test_rule_finds_the_source_of_a_rule_just_learned(self):
        t = self.transcript("live.jsonl", [claude("user", "Always check the export row counts first", "2026-11-09T10:00:00Z"), claude("assistant", "Understood, I will", "2026-11-09T10:00:05Z")])
        self.hook("tick", sid="s1", transcript_path=t)
        rc, out, _ = self.sisi("learn", "--level", "user", "Check the export row counts before every export change", sid="s1")
        self.assertEqual(rc, 0, out)
        out = self.recall("--rule", "Check the export row counts")
        self.assertIn("%s:1 user: Always check the export row counts first" % t, out)
        self.assertIn("%s:2 assistant: Understood, I will" % t, out)


if __name__ == "__main__":
    unittest.main()
