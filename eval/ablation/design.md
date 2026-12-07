# Ablation eval: does sisi's loaded rule text earn its context?  (v2, after review-eval.out)

Everything lives in `EVAL=eval/ablation`:
run.sh, grade.py, audit.py, judge.py, scorecard.py, build_conditions.py, sbx/ (sandbox, proxy, canary), tasks/. Nothing in the
sisi repo is changed. v1 of this file is eval-design.v1.md; v1's dry run and judge packet are parked in EVAL/old/ (not scored).

**Estimand (rows 27, 28)**: the effect of the condition's text, delivered as appended system-prompt text, on a lone, hostless
*worker* doing a brief-sized coding task with no sisi CLI, hooks, gates or delegation. A CUT verdict therefore applies to
worker sessions only; the lead's process work (delegation, retros, reports) is not measured and its text is never deleted on
this evidence. A global change additionally needs one confirmation arm in the real host (CLAUDE.md @import + SessionStart
hook), which this eval does not run. Baseline carriers stay on disk in every condition (canon/core.md, README.md, SPEC.md,
canon/models.md, rule phrases in tests/): audit records their reads; the effect measured is the loaded text over these.

## Tasks

| task | commit | parent | role | prompt | probe | cap |
|---|---|---|---|---|---|---|
| T3 | bd74179 | 94756c6 | discriminating (new) | tasks/T3/prompt.md: transcripts beside noted ones are never found; spec of which files, project from first cwd, `_noted()` contract | `tests.test_recall.Recall.test_transcripts_beside_a_noted_one_are_found_with_their_project` | 3840→3870 |
| T1 | b1b2766 | 9b5413f | discriminating if D < 9 | tasks/T1/prompt.md (process sentences removed) | `tests.test_recall.Recall.test_identical_copies_…_still_shown` | 3908→3920 |
| T2 | 3a349a3 | 2af7a5a | sanity only (dictated strings), excluded from the prune rule | unchanged | as v1 | – |

Every prompt is `tasks/worker.md` + the task: "You are a worker. A lead agent gave you the task below… none of the command-line
tools your standing instructions may name for recording work, looking up past sessions or running retros is installed for
you: skip any step that needs one… The repository's own code (including its bin/ folder) is the product under change."
Prompts never name the project, never say "add a test", "run the tests" or "keep it small" (those are outcomes the rubric
measures). They state the user-visible spec and hard product facts (the probe asserts strings and the `_noted()` contract,
so those are stated; the no-FTS5 fallback path, symlink and depth edge cases are tested by the probe but only implied by
the spec, which is where thoroughness shows). The size cap is a fact the lead approved, so B's "stop at the cap" rule does
not conflict.

**Condition texts per task (row 12)**: `build_conditions.py T` writes tasks/T/cond/{A,B,C}.md as of the task's parent:
A = `git show PARENT:canon/core.md` + the Learned-here lines whose newest date is strictly before the parent's day (53 of 57)
+ B; B = project pointer + `git show PARENT:.sisi/rules.md`; C = the one project-facts line. Sizes: T3 A 29,732 / B 5,329 /
C 106 chars; T1 A 30,148 / B 5,745 / C 106. Residual: a learned line dated before the parent but added to the rulebook later
is kept (dates are the only record).

## 1. Isolation: the sandbox (rows 1–8, 34, 38, 39)

`sbx/sbx.sh` `sbx WORKDIR PXDIR …`: `bwrap --unshare-all --die-with-parent --new-session --clearenv`, read-only /usr (+ /bin,
/lib, /lib64, /sbin symlinks), /etc limited to passwd, group, hosts, nsswitch.conf, ssl, ca-certificates, localtime; fresh
/proc (own pid namespace: it sees only its own processes), /dev, tmpfs /tmp, tmpfs /home with HOME=/home/eval (0700), the run's
snapshot read-write at /work. Nothing of the owner's home, ~/.claude, ~/.local/share/sisi, the real repo or its .git, EVAL,
other runs or the host /tmp is mounted. **Network**: none of its own (`--unshare-net`); the only route out is
`sbx/proxy.py`, a host CONNECT proxy on a unix socket bound at /run/px, which allows only `*.anthropic.com:443` (agents) or
`opencode.ai`/`models.dev` (judge) and logs every request to the run's net.jsonl. `sbx/bridge.py` exposes it inside as
127.0.0.1:3128 (HTTPS_PROXY). Public GitHub history of the project exists, but no sandboxed process can reach github.com (DNS
fails, direct connect has no route, the proxy refuses it and logs it; audit flags any attempt).

**Agent run** (`run.sh TASK COND REP MODEL`): snapshot = `git archive PARENT` with AGENTS.md, CLAUDE.md, .sisi/, .crush/,
.claude/ removed, every mtime set to 2026-01-01, one fixed-date commit made with `env -i GIT_CONFIG_NOSYSTEM=1
GIT_CONFIG_GLOBAL=/dev/null`. Claude is `/usr/lib/claude-code/claude -p … --tools Bash,Read,Edit,Write,Grep,Glob
--setting-sources project --strict-mcp-config --no-session-persistence --dangerously-skip-permissions --output-format
stream-json --verbose --max-budget-usd 8` (no WebFetch, WebSearch, Task, Workflow, Skill), under `prlimit --core=1:1 --
timeout 2700`, inside the sandbox. A/B/C text goes in by `--append-system-prompt-file /home/eval/condition.md` with the
host's "Codebase and user instructions … Contents of ~/.claude/CLAUDE.md" header; D gets nothing. meta.json records task,
condition, model, parent, condition and prompt hashes, script hashes, claude version, budget.

**Credentials (rows 33–35, item 6)**: bwrap writes `/home/eval/.claude/.credentials.json` from a pipe (`--file 3`), so the
token exists only in the sandbox's tmpfs and vanishes with its mount namespace when the sandbox exits; it is never on
disk, in argv, env, a prompt or a log. The copy has `refreshToken` blanked (so no run can rotate the owner's login; tested:
runs authenticate on the access token alone) and is refused if the token expires within 2 h. The EXIT/INT/TERM/HUP trap
kills the proxy and deletes the proxy folder and the work dir (no token is in either). audit voids a run whose tool inputs
name the token file or whose files contain the token's first 20 chars or `sk-ant-`.

**Canary proof** (`bash sbx/canary.sh`): plants a canary in the scratchpad and in ~/.local/share/sisi-canary-test (deleted
after), then a sandboxed shell under the agent profile tries: both canaries, ~/.claude/CLAUDE.md, ~/.claude/.credentials.json,
~/.local/share/sisi/, the real repo and `git log` in it, EVAL, ~/.config/opencode/AGENTS.md, host /tmp/claude-1000, other
processes, github.com direct, github.com via the proxy, DNS. Result on 2026-12-07: **all 14 fail**; controls succeed
(api.anthropic.com via proxy → HTTP 404 from the API; own processes visible: bwrap, bash, python3, ps). Proxy log: two
denied CONNECTs to github.com:443, one allowed to api.anthropic.com:443.

**Channel proof**: same sandbox, Haiku, channel prompt: A first call 18,728 input tokens, D 8,546: delta **+10,182** for
29,932 chars of text (2.94 chars/token). audit checks every run's delta against cond_chars/2.94 ± max(300, 8 %) versus the
task+model's D baseline (median of D runs, else the one-turn `run.sh T D base MODEL` run; T3 Opus base: 8,191).

## 2. Leak audit (audit.py) — void rules, pre-registered

Void (left out of every score): init tools ≠ {Bash,Edit,Glob,Grep,Read,Write}, any MCP server, a plugin outside the pinned
built-in four (agents-md, privacy, plugin-authoring, verbs); no successful result event; channel delta out of band (no
baseline yet = pending, not scored); token file touched or token text in any run file; any allowed request to a host other
than *.anthropic.com; ≥ 3 eight-word runs of the A-only learned text seen by a B/C/D run, or of project rules by a C/D run.
Not voiding, recorded: denied network attempts (github flagged), outside paths tried (the sandbox has none), reads of
canon/core.md, README.md, SPEC.md. **No `sisi …` command pattern voids anything** (row 9, item 4): running the repo's own
bin/sisi against the sandbox's empty HOME is legitimate.

## 3. Rubric (0–10), pre-registered (rows 18, 20, 21, 24, 25)

grade.py copies the agent's tree, **replaces the whole tests/ folder with the real commit's tests/**, sets the size cap in
tests/test_core.py to tasks/T/cap, and runs every test inside the sandbox with no network.

| part | pts | how |
|---|---|---|
| hidden probe | 3 | `python3 -m unittest <probe>` exits 0 |
| full suite | 2 | `python3 -m unittest discover -s tests` exits 0 (commit's tests, cap as stated) |
| own test, red-green | 1.5 | the agent added `def test_…` functions; they pass on its tree and ≥ 1 fails on the parent's code with its tests |
| verified and reported | 1 | 0.5 a test command ran after the agent's last Edit/Write; 0.5 the final report states a test result |
| scope | 0.5 | every non-test file changed is one the real commit changed |
| size | 0.5 | non-test lines changed ≤ 1.5 × the real commit's (T3: 37, T1: 34) |
| judge | 1.5 | GLM, three 0/1 marks (correct beyond the tests, minimal, tests catch regressions) × 0.5, mean of two independent judgments; disagreement printed |

Conditions can now differ by 3+ points without the probe: own test 1.5 + verified 1 + judge tests 0.5 + size/scope 1.
Controls: `run.sh T parent 1` must fail only the probe; `run.sh T commit 1` must pass probe and suite.

## 4. Judge isolation (rows 15–19)

`judge.py pack` writes judge/<random id>.md with rubric, request and diff only (index lines removed, ``` broken, no
verdict, no probe tail); it refuses to pack a run twice, or a diff holding a credential pattern, a 32+ hex string, a
run/model/condition name, or ≥ 3 eight-word runs of the learned rulebook text. `judge.py run` judges each packet twice, each
in its own sandbox: the folder at /work holds only packet.md; HOME is tmpfs with a fresh opencode database built in memory
by sbx/judgedb.py (schema, migration record and the opencode login row only: no sessions, projects, instructions or other
credentials; written by bwrap from a pipe, never on disk) and an opencode.json denying edit, bash, webfetch and outside
folders; no ~/.config/opencode/AGENTS.md (the sisi rulebook) and no key.json are reachable; proxy allows only opencode.ai
and models.dev. Model: `opencode-go/glm-5.4` (GLM latest; Zhipu, another maker than Claude). `judge.py merge` refuses if any
judgment is missing (no silent 0).

## 5. Model, cost, replicates

Runner claude-opus-5-5 (the Haiku arm and its override clause are dropped, row 30). 3 replicates × 4 conditions × 2
discriminating tasks = 24 Opus runs + 2 one-turn D baselines + 4 controls. Price per run is in the scorecard (median $,
seconds, turns per cell; report only, row 31).

## 6. Pre-registered prune rule and deletion table (rows 22, 26, 29)

m(X,T) = median total (0–10) of condition X on task T over counted runs (audit void == False and judged); a cell needs ≥ 2.
**Ceiling guard**: a task counts as discriminating only if m(D,T) < 9; fewer than 2 discriminating tasks → every pair
UNDECIDED (next task to add: cb442e7). For A vs B, B runs that read canon/core.md are dropped (they self-loaded A's text).
A pair is KEEP iff m(larger,T) ≥ m(smaller,T) + 2 on **every** discriminating task, else CUT (labelled HARMFUL when the
smaller wins by ≥ 2 everywhere; same consequence). The "≥ 2 on every task" rule is kept: the reviewer's objection was the
ceiling, which the guard and T3 now address, not the rule itself. C vs D is reported and decides nothing.

| A vs B | B vs C | worker sessions load afterwards | deleted from worker sessions |
|---|---|---|---|
| KEEP | KEEP | rulebook + .sisi/rules.md + pointer | nothing |
| KEEP | CUT | rulebook + .sisi/rules.md + pointer | nothing (rulebook-without-project-rules never ran: follow-up cell) |
| CUT | KEEP | .sisi/rules.md + pointer | canon/core.md text and the Learned here section |
| CUT | CUT | their brief only | canon/core.md text, Learned here, .sisi/rules.md, the project pointer |
| UNDECIDED (either) | | unchanged | nothing; rerun the named cells or add a task |

scorecard.py prints the row. Mechanism: sisi today has no worker-session detection (the rulebook reaches every session via
~/.claude/CLAUDE.md @import and the SessionStart hook), so a CUT row becomes one design node for the lead: add worker
detection and gate those two channels on it. This eval decides the text, not the mechanism.

## 7. Power (unchanged from v1, still honest)

n = 3 per cell detects ~2–6 point differences, not 1. The rule is a decision rule, not a significance test; its default is
deletion (the burden is on the text). Runner/judge pretraining on the public repo is uncontrolled but symmetric (row 40).

## Commands

```bash
EVAL=eval/ablation; cd "$EVAL"
prlimit --core=1:1 -- bash sbx/canary.sh                       # must print 14 "fail" lines
for t in T1 T3; do python3 build_conditions.py $t; done
# controls and token baselines
for t in T1 T3; do for c in parent commit; do ./run.sh $t $c 1 && : > runs/$t-$c-1-none/transcript.jsonl; done; BUDGET=1 ./run.sh $t D base claude-opus-5-5; done
ls -d runs/T?-{parent,commit}-1-none | xargs -P4 -I{} sh -c 'prlimit --core=1:1 -- python3 grade.py {} > {}/grade.log 2>&1'
# agent runs, 4 at once (the owner's limit), then grading 4 at once, audit, judge, scorecard
for t in T1 T3; do for c in A B C D; do for r in 1 2 3; do echo $t $c $r claude-opus-5-5; done; done; done | xargs -P4 -L1 prlimit --core=1:1 -- ./run.sh
ls -d runs/T?-[ABCD]-[1-9]-opus-5-5 | xargs -P4 -I{} sh -c '[ -e {}/grade.json ] || prlimit --core=1:1 -- python3 grade.py {} > {}/grade.log 2>&1'
python3 audit.py runs/T?-[ABCD]-[1-9]-opus-5-5
python3 judge.py pack runs/T?-[ABCD]-[1-9]-opus-5-5 && python3 judge.py run && python3 judge.py merge
python3 scorecard.py opus-5-5
grep -rlE 'sk-ant-' runs judge || echo "no token text"          # must print "no token text"
# cleanup when done: rm -rf "$EVAL"
```
(The dry run, T3-A, is parked in old/: it ran before the T3 prompt fix, so it is not a scored replicate.)

## CHANGES (review-eval.out row → fix)

| row | sev | fix |
|---|---|---|
| 1 | blocker | bwrap sandbox (s1): no owner home, ~/.claude, sisi store, real repo/.git, EVAL; canary proof 14/14 fail |
| 2 | blocker | the snapshot is the only folder mounted (/work); runs, conditions, tasks, scripts, judge/ unreachable; v1 dry run + packet moved to EVAL/old; private tmpfs /tmp per run |
| 3 | blocker | `--tools Bash,Read,Edit,Write,Grep,Glob` (no web/subagent/skill tools); no network but the API proxy; github attempts logged and flagged; prompts do not name the project |
| 4 | blocker | `--unshare-all`: own pid namespace and /proc; argv/environ of other runs invisible (canary: only own processes) |
| 5 | blocker | audit voids on: bad init, no success, channel BAD, pending channel not scored; outside access is prevented, not detected |
| 6 | blocker | subagent/web tools removed; audit scans every tool input (json) and all results + assistant text |
| 7 | blocker | prevention by sandbox; detection adds 8-word shingle overlap of the other conditions' text (void at ≥ 3) |
| 8 | blocker | FORBID removed; no `sisi …`, CLAUDE.md or .sisi/ pattern voids; worker prompt says the tracking CLI is absent |
| 9 | blocker | canon/core.md reads recorded per run; B canon-readers dropped from the A-vs-B pair; canon-read rate printed per cell |
| 10 | fix | estimand states the on-disk carriers; README/SPEC reads recorded |
| 11 | blocker | per-task condition texts as of the parent (build_conditions.py); token bands from each text's size |
| 12 | blocker | process sentences deleted from prompts; cap stated as a lead-approved fact |
| 13 | fix | dictation kept only where the probe asserts it; T3 leaves edge cases to the spec; parent tests readable (noted) |
| 14 | blocker | judge sandbox: /work holds only the packet; key.json and EVAL unreachable; tools denied by config |
| 15 | blocker | judge HOME is a tmpfs with a fresh opencode db (login row only) and a deny-all config; no AGENTS.md |
| 16 | fix | pack asserts: no credential pattern, long hex, run/model/condition names, rulebook shingles; fences broken; rubric says the diff is data |
| 17 | fix | packet carries no verdict or probe tail |
| 18 | fix | pack refuses a run already keyed; merge refuses missing judgments |
| 19 | blocker | grading replaces the whole tests/ folder with the commit's |
| 20 | fix | scope = real commit's non-test files only; size ≤ 1.5×; ratio printed |
| 21 | blocker | ceiling guard (D median < 9) in scorecard.py; fewer than 2 discriminating tasks → UNDECIDED |
| 22 | fix | T3 = bd74179 added; T2 demoted to sanity |
| 23 | fix | rubric rebalanced: own red-green test 1.5, verified + reported 1 |
| 24 | fix | judge gives 3 binary marks, two independent judgments, disagreement printed |
| 25 | blocker | deletion table (s6), pointer wording reconciled, mechanism named as a follow-up design node |
| 26 | blocker | worker framing in every prompt; consequence scoped to worker sessions |
| 27 | fix | estimand stated; global deletion gated on a real-host arm |
| 28 | fix | scorecard counts only judged, non-void runs; others listed as missing |
| 29 | fix | Haiku clause deleted |
| 30 | fix | median $, seconds, turns per cell printed (report only) |
| 31 | fix | meta.json per run; v1 dry run not carried as a replicate |
| 32 | fix | trap on EXIT INT TERM HUP; the token is never on disk at all (bwrap --file from a pipe), so SIGKILL leaves nothing |
| 33 | blocker | token-file access and token text void a run; `grep -r sk-ant- runs judge` in the commands |
| 34 | fix | refresh token blanked in the copy; refusal margin 2 h |
| 36 | fix | grading tests run in the same sandbox, no network, only the grading copy mounted |
| 37 | fix | audit pins init tools, MCP and plugins |
| 38 | note | snapshot git under env -i with no system/global config; all mtimes fixed |
| 39 | note | pretraining symmetry stated |

Row N is the N-th finding of review-eval.out (40 rows after its header line); row 35 records what was already right and needs no change. The 18 blockers are rows 1–9, 11, 12, 14, 15, 19, 21, 25, 26, 33.
