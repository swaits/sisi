"""A test's temp folder is removed even when the run is interrupted, where unittest runs no cleanup (fault #22)."""
import os, signal, subprocess, sys, time, unittest

try:  # the module, not its class: its tests must not run twice
    from tests import support
except ImportError:
    import support

HERE = os.path.dirname(os.path.abspath(__file__))
CHILD = """import os, sys, time, unittest
sys.path.insert(0, %r)
import support
class T(unittest.TestCase):
    def test(self):
        path = support.scratch(self)
        os.mkdir(os.path.join(path, "locked"))
        os.mkdir(os.path.join(path, "locked", "inside"))
        os.chmod(os.path.join(path, "locked"), 0o500)
        print(path, flush=True)
        time.sleep(60)
unittest.main()
""" % HERE


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp, self.env = support.scratch(self), dict(os.environ)
        support.point_env_file(self)

    def test_an_interrupted_run_leaves_no_temp_folder(self):
        stops = [signal.SIGTERM, signal.SIGINT] + ([signal.SIGHUP] if hasattr(signal, "SIGHUP") else [])
        for signum in stops:
            with self.subTest(signal=signum.name):
                box = os.path.join(self.tmp, signum.name)
                os.mkdir(box)
                said = os.path.join(self.tmp, signum.name + ".out")
                with open(said, "wb") as out:
                    child = subprocess.Popen([sys.executable, "-B", "-c", CHILD], env=dict(self.env, TMPDIR=box), stdin=subprocess.DEVNULL,
                                             stdout=out, stderr=subprocess.DEVNULL, preexec_fn=lambda: [signal.signal(s, signal.SIG_DFL) for s in stops])
                try:
                    end = time.time() + 30
                    while not os.path.getsize(said) and child.poll() is None and time.time() < end:
                        time.sleep(0.02)
                    self.assertEqual(len(os.listdir(box)), 1, "the child made its folder")
                    child.send_signal(signum)
                    self.assertNotEqual(child.wait(timeout=30), 0)
                finally:
                    child.poll() is None and child.kill()
                    child.wait()
                self.assertEqual(os.listdir(box), [])


if __name__ == "__main__":
    unittest.main()
