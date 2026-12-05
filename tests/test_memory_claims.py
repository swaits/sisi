"""End of turn: a claim about how a tool behaves or how long something takes, with no tool call behind it, is sent back once."""
import json, os, sys, unittest
try:  # the module, not its class: its tests must not run twice
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)

CLAIM = "The build takes 12 minutes."
user = lambda text: {"type": "user", "message": {"role": "user", "content": text}}
said = lambda text: {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}
ran = lambda command: {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}
result = lambda text: {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": text}]}}


class MemoryClaims(unittest.TestCase):
    ENFORCE = True
    setUp, project, sisi, hook, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.read, test_core.Core.write,
        test_core.Core.in_process)

    def transcript(self, *entries):
        return self.write(os.path.join(self.tmp, "transcript.jsonl"), "".join(json.dumps(e) + "\n" for e in entries))

    def stop(self, path, **fields):
        rc, out, err = self.hook("gate", transcript_path=path, **fields)
        self.assertEqual((rc, err), (0, ""), (rc, out, err))
        return json.loads(out)["reason"] if out.strip() else ""

    def found(self, *entries, last=""):
        from sisi import faults
        return self.in_process(faults.claim, self.transcript(*entries), last)[0]

    def test_a_claim_with_no_tool_call_behind_it_is_sent_back_once_quoting_the_sentence(self):
        self.hook("prompt", prompt="how long is the build?")
        path = self.transcript(user("an earlier request"), ran("make build"), result("ok"), said("Built."),
                               user("how long is the build?"), said("Here is what to expect. " + CLAIM + " Then it is ready."))
        reason = self.stop(path)
        self.assertIn('"%s"' % CLAIM, reason)
        self.assertIn("(unverified)", reason)
        self.assertNotIn("Here is what to expect", reason)
        self.assertEqual(self.stop(path), "", "a second stop in the same turn passes")
        self.hook("prompt", prompt="and the tests?")
        self.assertIn(CLAIM, self.stop(path), "the next turn is checked again")

    def test_the_same_claim_after_running_that_command_passes(self):
        self.hook("prompt", prompt="how long is the build?")
        self.assertEqual(self.stop(self.transcript(user("how long is the build?"), ran("time make build"), result("real 12m1s"), said(CLAIM))), "")

    def test_the_host_given_final_message_is_checked_when_the_transcript_lacks_it(self):
        self.hook("prompt", prompt="how long is the build?")
        self.assertIn(CLAIM, self.stop(self.transcript(user("how long is the build?")), last_assistant_message=CLAIM))

    def test_a_delegated_worker_is_sent_back_too_and_a_subagent_stop_is_left_alone(self):
        self.hook("prompt", prompt="You are a worker. Do this task yourself.")
        path = self.transcript(user("You are a worker."), said(CLAIM))
        self.assertEqual(self.sisi("gate", "--subagent", stdin=json.dumps({"session_id": "s1", "cwd": self.proj, "transcript_path": path}))[1], "")
        self.assertIn(CLAIM, self.stop(path))

    def test_what_is_and_is_not_a_claim(self):
        for text in ("opencode retries automatically.", "The limit resets at midnight.", "Cargo locks the target folder by default.",
                     "The linker always rebuilds everything.", "The render will take about 2 hours."):
            self.assertIn('"%s"' % text, self.found(user("go"), said(text)), text)
        for text in ("The build takes 12 minutes (unverified).", "From memory, the build takes 12 minutes.", "Does the build take 12 minutes?",
                     "The build took 12 minutes.", "```\nthe build takes 12 minutes.\n```", "> the build takes 12 minutes.", "I fixed the bug.",
                     "I measured it: the build takes 12 minutes.", "It takes 5 minutes."):
            self.assertEqual(self.found(user("go"), said(text)), "", text)
        self.assertEqual(self.found(user("go"), ran("opencode run x"), said("opencode retries automatically.")), "")
        self.assertIn(CLAIM, self.found(user("go"), said("Done."), last=CLAIM))

    def test_anything_unreadable_passes(self):
        from sisi import faults
        big = self.write(os.path.join(self.tmp, "big.jsonl"), json.dumps(user("go")) + "\n" + json.dumps(said(CLAIM)) + "\n" + "x" * 5_000_000 + "\n")
        link = os.path.join(self.tmp, "link.jsonl")
        os.symlink(self.transcript(user("go"), said(CLAIM)), link)
        self.assertIn(CLAIM, self.in_process(faults.claim, link, "")[0], "a link to a transcript is only read")
        for path in ("", os.path.join(self.tmp, "absent.jsonl"), self.tmp, big,
                     self.write(os.path.join(self.tmp, "junk.jsonl"), 'not json\n[1, 2]\n{"type": "assistant", "message": 7}\n{"type": "assistant", "message": {"content": [3, {"type": "text", "text": 9}]}}\n\xff\n')):
            self.assertEqual(self.in_process(faults.claim, path, "")[0], "", path)
        self.hook("prompt", prompt="go")
        self.assertEqual(self.stop(""), "")
        self.assertEqual(self.sisi("gate", stdin=json.dumps({"session_id": "s1", "cwd": self.proj, "transcript_path": 7, "last_assistant_message": [CLAIM]}))[1], "")


if __name__ == "__main__":
    unittest.main()
