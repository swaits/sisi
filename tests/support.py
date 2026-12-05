"""Shared test support: keep CLAUDE_ENV_FILE inside the test's temp folder and guard the real one.

A session-start hook appends `export SISI_SESSION_ID=...` to the file CLAUDE_ENV_FILE names, so a test that
inherits the developer's real file writes into it (fault #33). Every test class calls point_env_file() in setUp;
it records the real file's content and mtime and fails the test if either changed.
"""
import os


def _fingerprint(path):
    if not path or not os.path.exists(path):
        return None
    st = os.stat(path)
    with open(path, "rb") as f:
        return f.read(), st.st_mtime_ns, st.st_size


def point_env_file(case):
    """Guard the person's real CLAUDE_ENV_FILE, then point case.env at a scratch file in case.tmp."""
    real = os.environ.get("CLAUDE_ENV_FILE")
    real = os.path.abspath(real) if real else None
    before = _fingerprint(real)
    case.addCleanup(lambda: case.assertEqual(_fingerprint(real), before,
                                            "a test wrote the person's real CLAUDE_ENV_FILE"))
    path = os.path.join(case.tmp, "claude-env")
    case.env["CLAUDE_ENV_FILE"] = path
    return path
