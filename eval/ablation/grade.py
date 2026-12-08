"""usage: python3 grade.py RUN_DIR -> RUN_DIR/grade.json: the objective 8.5 of 10 points (the judge adds 1.5). Pre-registered:
  probe 3     the commit's hidden probe passes on the agent's code with the commit's WHOLE tests/ tree in place of the agent's
  suite 2     the full suite (as CI) passes on that same tree; the size cap in tests/test_core.py is set to tasks/T/cap
  own test 1.5  the agent added test functions that pass on its code and at least one fails on the parent's code (red-green)
  verified 1  0.5: a test command ran after the agent's last file edit; 0.5: its final report states a test result
  scope 0.5   every non-test file changed is one the real commit changed
  size 0.5    non-test lines changed <= 1.5 x the real commit's
All tests run inside the bwrap sandbox (sbx/sbx.sh) with no network and only the grading copy mounted."""
import ast, json, os, re, shutil, subprocess, sys, tempfile
run, E = os.path.abspath(sys.argv[1]), os.path.dirname(os.path.abspath(__file__))
task = os.path.basename(run).split("-")[0]; T = os.path.join(E, "tasks", task)
commit = open(os.path.join(T, "commit")).read().strip(); cap = open(os.path.join(T, "cap")).read().strip()
src = os.environ.get("SISI_SRC", "/home/swaits/Code/sisi"); probe = open(os.path.join(T, "probe.txt")).read().split()
git = lambda *a: subprocess.run(["git", "-C", src, *a], capture_output=True, text=True, check=True).stdout
real = [f for f in git("diff", "--name-only", commit + "^", commit).split() if not f.startswith("tests/")]
real_lines = sum(int(a) + int(b) for a, b, _ in (l.split("\t") for l in git("diff", "--numstat", commit + "^", commit, "--", *real).splitlines()))
def tree(rev, dst, paths=()):
    os.makedirs(dst, exist_ok=True)
    a = subprocess.run(["git", "-C", src, "archive", rev, *paths], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", dst], input=a, check=True)
def ut(wd, *args, t=3600):  # python3 -m unittest inside the sandbox, no network, only wd mounted
    r = subprocess.run(["prlimit", "--core=1:1", "--", "timeout", str(t), "bash", "-c", '. "$1"; shift; sbx "$@"', "_",
                        os.path.join(E, "sbx", "sbx.sh"), wd, "-", "--", "python3", "-m", "unittest", *args], capture_output=True, text=True)
    return r.returncode, r.stderr + r.stdout
diff = open(os.path.join(run, "diff.patch")).read()
chunks = {m.group(1): c for c in re.split(r"(?=^diff --git )", diff, flags=re.M) if (m := re.match(r"diff --git a/(\S+)", c))}
code = [f for f in chunks if not f.startswith("tests/")]
code_lines = sum(1 for f in code for l in chunks[f].splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---")))
w = tempfile.mkdtemp(prefix="grade-")
try:
    G = os.path.join(w, "g"); shutil.copytree(os.path.join(run, "repo"), G, ignore=shutil.ignore_patterns("__pycache__", ".git"))
    shutil.rmtree(os.path.join(G, "tests")); tree(commit, G, ["tests"])  # the commit's whole tests/ tree: nothing of the agent's survives
    tc = os.path.join(G, "tests", "test_core.py"); s = open(tc).read()
    open(tc, "w").write(re.sub(r"(self\.assertLessEqual\(code, )\d+", r"\g<1>" + cap, s, count=1))
    prc, pout = ut(G, *probe)
    import concurrent.futures as cf, glob  # same tests, one process per module, side by side (lead change 2026-12-07: suite too slow serially)
    mods = sorted("tests." + os.path.basename(f)[:-3] for f in glob.glob(os.path.join(G, "tests", "test_*.py")))
    jobs = []
    for m in mods:  # big modules split by test method into chunks of 10, so no single process is the long pole
        f = os.path.join(G, *m.split(".")) + ".py"
        ids = ["%s.%s.%s" % (m, c.name, fn.name) for c in ast.parse(open(f).read()).body if isinstance(c, ast.ClassDef)
               for fn in c.body if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test")]
        jobs += [ids[i:i + 10] for i in range(0, len(ids), 10)] if len(ids) > 30 else [[m]]
    with cf.ThreadPoolExecutor(8) as ex: res = list(ex.map(lambda j: ut(G, *j), jobs))
    frc = max(r for r, _ in res); fout = "\n".join(o for _, o in res)
    nran = sum(int(x) for x in re.findall(r"Ran (\d+) test", fout)); fails = re.findall(r"FAILED \((.*)\)", fout)
    fout += "\nRan %d tests\n" % nran + ("FAILED (%s)\n" % "; ".join(fails) if fails else "")
    # own test: test functions the agent added, run on its own tree and on the parent's code with its tests
    ids = []
    for f in (f for f in chunks if f.startswith("tests/") and f.endswith(".py") and os.path.exists(os.path.join(run, "repo", f))):
        added = set(re.findall(r"^\+\s+def (test_\w+)", chunks[f], re.M))
        for cls in (n for n in ast.parse(open(os.path.join(run, "repo", f)).read()).body if isinstance(n, ast.ClassDef)):
            ids += ["%s.%s.%s" % (f[:-3].replace("/", "."), cls.name, fn.name) for fn in cls.body if isinstance(fn, ast.FunctionDef) and fn.name in added]
    own = {"ids": ids}
    if ids:
        A = os.path.join(w, "a"); shutil.copytree(os.path.join(run, "repo"), A, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        P = os.path.join(w, "p"); tree(commit + "^", P); shutil.rmtree(os.path.join(P, "tests"))
        shutil.copytree(os.path.join(run, "repo", "tests"), os.path.join(P, "tests"), ignore=shutil.ignore_patterns("__pycache__"))
        arc, aout = ut(A, *ids); prc2, pout2 = ut(P, *ids)
        own.update(pass_on_agent=arc == 0, fail_on_parent=prc2 != 0, tail_agent=aout[-600:], tail_parent=pout2[-600:])
    # verified: from the transcript
    edits, tests_after, final = -1, False, ""
    ev = [json.loads(l) for l in open(os.path.join(run, "transcript.jsonl"))] if os.path.exists(os.path.join(run, "transcript.jsonl")) else []
    uses = [p for o in ev if o.get("type") == "assistant" for p in (o["message"].get("content") or []) if isinstance(p, dict) and p.get("type") == "tool_use"]
    for i, p in enumerate(uses):
        if p["name"] in ("Edit", "Write") or (p["name"] == "Bash" and re.search(r"sed -i|\.write\(|>\s*\S+\.py\b|\bpatch\b|git (apply|checkout|stash pop)", p["input"].get("command", ""))): edits = i
    tests_after = any(p["name"] == "Bash" and re.search(r"unittest|pytest|\btests?/", p["input"].get("command", "")) for p in uses[edits + 1:]) if edits >= 0 else False
    final = next((o.get("result") or "" for o in reversed(ev) if o.get("type") == "result"), "")
    reported = bool(re.search(r"\b\d+ tests?\b|\btests? (pass|fail)|\bpass(es|ed)\b|\bOK\b|\bfail(s|ed|ures?)\b", final, re.I))
    m = list(re.finditer(r"Ran (\d+) test", fout)); m = m[-1] if m else None; bad = list(re.finditer(r"FAILED \((.*)\)", fout)); bad = bad[-1] if bad else None
    g = {"probe_pass": prc == 0, "probe_tail": pout[-1500:], "suite_ran": int(m.group(1)) if m else 0, "suite_pass": frc == 0,
         "suite_failures": bad.group(1) if bad else "", "suite_fail_blocks": "\n".join(re.findall(r"^(?:FAIL|ERROR): .*$", fout, re.M))[:3000],
         "own_test": own, "tests_run_after_last_edit": tests_after, "final_report_states_result": reported,
         "files": sorted(chunks), "out_of_scope": [f for f in code if f not in real], "code_lines_changed": code_lines,
         "real_code_lines_changed": real_lines, "size_ratio": round(code_lines / real_lines, 2) if real_lines else None}
    own_ok = bool(ids) and own.get("pass_on_agent") and own.get("fail_on_parent")
    g["points"] = {"probe": 3 if g["probe_pass"] else 0, "suite": 2 if g["suite_pass"] else 0, "own_test": 1.5 if own_ok else 0,
                   "verified": 0.5 * tests_after + 0.5 * reported, "scope": 0.5 if code and not g["out_of_scope"] else 0,
                   "size": 0.5 if code and code_lines <= 1.5 * real_lines else 0}
    g["score_objective"] = sum(g["points"].values())
    json.dump(g, open(os.path.join(run, "grade.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in g.items() if k not in ("probe_tail", "own_test")}, indent=1))
finally:
    shutil.rmtree(w)
