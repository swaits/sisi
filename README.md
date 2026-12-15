# sisi

A self-improvement loop for AI coding agents. It is two loops and nothing else.

**Learning.** Hooks into the agent force a retro when work was done. The retro sets what happened against
the objective, names the gap and its cause, and states the instruction that would have prevented it. That
instruction becomes a rule at once, and the next session reads it. Now and then a cheap worker audits and
organizes the rules.

**Delegation.** The lead keeps quick checks local when a handoff would cost more. It groups work that shares
context and runs independent jobs in parallel when the time saved justifies setup, repeated context and review.
`sisi pick CLASS` chooses among eligible workers of the requested capability. It considers quota first, then
prefers workers with known costs. The remaining choices are weighted by table order, speed cubed, recent
verdicts and estimated plan use. Every judged delegation informs the next update to the models table.

**Weekly quota.** `sisi models` and `sisi pick` show how much of the Codex week has been used and how much
time has elapsed. If use is more than five percentage points ahead of time, or the allowance is exhausted,
`sisi pick` prefers a different provider in the same class. If none qualifies, it flags the fallback so the
lead can keep the job small. Exclusions, independent review and provider limits still apply.

The meter uses the latest weekly reading it finds from the past hour in the tails of up to four recent local
Codex session logs. It makes no network requests and saves no transcript data. Without a fresh reading, the
picker still uses known costs and the existing estimates from delegation counts. Those estimates cannot tell
you the exact quota consumed by a job.

**Limits.** Each pick covers one delegation. A worker that failed for a
limit is judged `out` with the provider's message: it is off the wheel until the reset the message states (`resets at
2026-12-07T00:00:00Z`, `Resets in 108h11m37s`, `try again in 45 minutes`, `resets Dec 2, 2pm (America/Denver)`), else for
6 hours, then the wheel tries again (at most 4 times a day), and the pick that hands it out says it is a retry. When the
message states a reset or names a shared quota (quota, usage window, usage limit, subscription), every worker on the same
provider in the table is off with it; a crash, a timeout, a lost connection or one model's own cap (`your Fable limit`,
`limit for this model`) takes off only the one worker.
A job already running that no delegation hook saw (a worker you sent a message) is attached to its plan node with
`sisi pick --node ID --started WORKER`. A host that names its models
shortly (Claude Code's `Agent` tool says `sonnet`) may give one whole segment of the picked model id, so name a worker
by its full model id (`claude-sonnet-5-5`); anywhere else the name must match whole.

**Parallel work in T3 Code.** The lead looks for ways to finish sooner without waiting for a request or
lowering quality. `sisi plan` recommends ready work as slots open, up to 128 subagents at once within host
limits. The lead starts them with `delegate_task`. When the provider and model advertise Persistent mode
in the `orchestrator_capabilities` JSON passed to `sisi models offered`, `sisi pick` shows the launch option
`target.options.reasoningEffort = "persistent"`. Explicit effort choices take precedence.

**Done.** Nothing starts before `sisi done` has recorded the goal, the checks that decide success and what the
person will need next: delegating or editing gets a note until then. Every check needs a verdict
(`sisi done --pass N` or `--fail N`) before the turn ends; a turn that changed things, or failed a check,
is sent to the retro, and any other closes itself, as does work that took under `retro_minutes`, passed every check and delegated nothing. A retro recorded while a check has no verdict or a plan node is running records its gap and rule but keeps the done, the plan and the running jobs: only a retro of finished work closes them. While a delegated job is open and not late, a stop is not held up for checks without a verdict. Each record in `retro.jsonl` carries `session_id`, `retro_seconds` (when demanded),
the numbers (minutes, messages, tool calls, delegations, checks), the `term` it fell short on (`value`, `evidence`, `time`, `cost`,
`attention` or `learning`: the terms of the objective), and (for gap retros) the `problem` name. `sisi retro` lays the facts out under those terms, lists known problems (most recently cited first), and shows their trend. Citing the same problem a third time (2nd miss) and after opens a fault requiring a hook or automatic check rather than another rule. Problems are shared across all projects in your store while the fault opens in the project where the problem was cited, and a reworded name opens a new problem (matching is by the same words, ignoring case and spacing), so cite by number.

**Faults.** Record any fault you see with `sisi fault "<what is wrong>"` (kept per project across sessions).
`sisi fault --started|--blocked|--fixed N` finds N from any folder (it names the project, or gives the `cd` when several hold N).
Where the tool has hooks, session start and every request show the faults still not fixed, and with the gate
on, the end-of-turn hook sends the lead back up to twice on an open fault until a fix is started (`--started N`),
a blocker is named (`--blocked N`), or evidence closes it (`--fixed N`). sisi also opens faults itself at
session start and each request when free disk space falls below `disk_free_percent`, the repository's linked worktrees
hold more than `disk_drop_percent` of the disk (their files are measured in the background; `sisi fault --measure`
measures now), or the repository has more than `checkouts` linked worktrees whose folders still exist. Each of these
three closes itself, with what it measured, once that is under its limit again. `sisi retro`
lists the faults still open.

## Install

```
git clone <this repository> && cd sisi
./bin/sisi release      # runs the tests, then puts a copy in ~/.local/lib/sisi
./bin/sisi install      # the rulebook (and hooks, where the tool has them) into every agent tool installed here
sisi doctor             # how each tool stands
```

Python 3 standard library only. `sisi rollback` goes back to the release before. `sisi uninstall` takes out exactly
what `install` put in. `sisi update` fetches the newest sisi from the repository the release in use was made from
(`sisi release` records that remote: `github`, else `origin`) and releases it, so a checkout is only needed once.
`sisi release` run through the installed command never copies that release onto itself: it releases the checkout the
release records it came from when that is a local checkout, and otherwise says to run it from a checkout.

After upgrading, run `sisi install` to fill in missing provider settings for new sessions. On Python 3.11 or
later, it sets Codex's `agents.max_concurrent_threads_per_session` to 128 and `model_reasoning_effort` to
`"persistent"` when the local catalog lists support for the configured or default model. For Claude Code it
sets `env.CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` to `"128"`. Existing choices, including Codex's `max_threads`
alias, stay in place. T3 Code can override provider defaults with its own thread settings. To undo both
changes, run `sisi uninstall` to remove unchanged defaults and hooks before `sisi rollback` restores the previous
release, then run `sisi install` again.

sisi keeps itself current: about once a day, at session start, it checks https://github.com/swaits/sisi in the background
(no network in the hook itself); when main there is newer than the release in use and its tests pass, it releases it and
says so once at the next session start (`sisi rollback` goes back). A local release that is not an ancestor of that main
(newer or diverged) is never replaced. Turn it off or point it elsewhere with `auto_update`, `update_hours` and `update_url`.

## Which agent tools

`sisi install` looks at the tools in `canon/harnesses.json` (plain data: add a tool by adding a line). A tool that is
not installed (its folder is absent) gets nothing created. For a tool that is installed:

- **The rulebook.** An absent instructions file becomes a link to the generated rulebook. A real file gets the
  rulebook in a block between `<!-- sisi:begin -->` and `<!-- sisi:end -->` at the top, every other byte left alone;
  the block is refreshed whenever the rulebook is rebuilt (Claude Code gets an `@import` of the rulebook in the same
  block). A link that points anywhere else is not sisi's: it is left alone and reported.
- **The four hooks** (`tick`, `prompt`, `watch`, `gate`), only for tools whose hook files have been confirmed to take
  the same shape as Claude Code's: sisi's entries (old or new) are removed from the file and the current ones added;
  everything else in the file is kept. A file sisi cannot edit safely (comments, a trailing comma, a symlink to
  nowhere, read-only, hooks of an unexpected shape) is left alone and reported.

| Tool | Rulebook (in its folder) | Hooks | Project rules |
|---|---|---|---|
| Claude Code | `~/.claude/CLAUDE.md` | `settings.json` | session-start print (reads `AGENTS.md` only without `CLAUDE.md`) |
| Codex | `~/.codex/AGENTS.md` | `hooks.json` (the person trusts them once in Codex's `/hooks`) | session-start print; `AGENTS.md` note is in the file it reads |
| Qwen Code | `~/.qwen/QWEN.md` | `settings.json` | session-start print; `AGENTS.md` note is in the file it reads |
| Grok | `~/.grok/AGENTS.md` | none: Grok runs the hooks in `~/.claude/settings.json` | `AGENTS.md` note is in the file it reads |
| OpenCode, Antigravity (`~/.gemini`), Pi, Kiro, Copilot, Amp | their global instructions file | none: not confirmed | `AGENTS.md` note is in the file the tool reads |
| Crush | `~/.config/crush/CRUSH.md` | none: not confirmed | `AGENTS.md` note is read only when started at project root |
| Cursor | none documented | not covered | `AGENTS.md` note is in the file Cursor CLI reads |
| Muse | none documented | not covered | unconfirmed |

Hooks read a tool's input under whichever field names it uses (`session_id`, `sessionId`, `conversationId`,
`toolCall.name`, …), and the class of each tool call (shell, read, edit, search, web, delegate) comes from
`canon/tools.json`: add a tool's own names there. `sisi doctor` prints one line per tool with what it has and what
its limits are.

## What the agent does with it

| Command | What it is for |
|---|---|
| `sisi done --goal … --check … [--check …] --next …` | Record what done means and what comes next; nothing starts before |
| `sisi done --pass N "…"` / `--fail N "…"` | Give a check its verdict and evidence; `sisi done` alone shows it |
| `sisi fault "<what is wrong>"` / `--started\|--blocked\|--fixed N "…"` | Record an open fault in this project, start a fix, name a blocker, or close it (`--started\|--blocked\|--fixed N` finds N from any folder: it names the project, or gives the `cd` when several hold N); `sisi fault` alone lists them |
| `sisi pick routine\|ordinary\|hard\|deep [--review-of WORKER] [--not WORKER] [--limit MINUTES] [--branch REF]` | The wheel gives one worker (a `deep` pick falls back to `hard` when the table has no `deep` row); a review goes to a different maker. `--limit` sets this delegation's lateness limit (default `worker_minutes`) and `--branch` names the branch whose last commit shows its progress; `sisi pick --node ID --started WORKER` records that a job already running does the node, without spinning the wheel; picks of one worker are matched to its delegations in order. A job past twice its limit becomes a late-worker fault in the session that started it (only that session is stopped by it; `sisi fault --fixed N "…"` from any other session clears it) |
| `sisi retro` | Print what happened in this piece of work and known problems, to set against the objective |
| `sisi retro --gap … --cause … --improve … --term T --problem N\|"…" --level core\|user\|project [--as drop\|check\|rule [--by "…"]]` | Record the gap, the term of the objective it fell short on, and the problem (`N` to cite an existing one or words to open a new one); a 2nd miss (3rd citation) opens a fault. `--as` sorts the improvement: `rule` (default) is a prose rule at once; `check --by "<tests/file.py::name \| hook name \| sisi command>"` records what enforces it and adds no rule (`--by` is required, build the check first); `drop` records that the code already does it, no rule. `--as` goes only with `--gap` |
| `sisi retro --no-gap … --term T --better …` | Nothing fell short, but work can always be done better: name the term and the one concrete thing that would have scored better (recorded with the retro; it becomes a rule only if it recurs, when the rules are organized) |
| `sisi retro --later …` | The work is not finished yet |
| `sisi learn --level core\|user\|project "…" [--means "…"]` | The person's own words become a rule at once, tagged `[owner]` only when they appear in the person's recent messages in this session. `--means` adds, in the same undoable step, one line saying how the agent will apply it |
| `sisi rules move "<start of a rule>" core\|user\|project\|canon [--project PATH]` | Move one rule line, verbatim, to another level, and print the command that moves it back: `sisi rules revert` does not undo a move (core is a queue for the product, in force as a user rule until it is added to canon/core.md, then `canon` takes it out of the queue); a level is always named, `project` needs a git repo, and organize also audits placement every `audit_after` (12) retros |
| `sisi rules` / `sisi rules organize [--record FILE]` / `sisi rules revert` | See the learned rules; have a worker organize them (using known problems, prior attempts, and past drop reasons; an optional `## drops` section can record a reason and matching problem number for any dropped or merged rule, with `none given` recorded when omitted); undo the last rule change made with `learn`, a retro or `organize` (including any drop reasons recorded by that `organize`), in the user list or a project's `.sisi/rules.md` (not the one-time move of old rules; after `sisi rules move`, or an `organize` that moved lines between levels, it changes nothing and prints the command(s) that move them back, which that command also printed; a second `revert` re-applies what the first undid; it declines, changing nothing, when the project file changed since or its folder moved or is gone) |
| `sisi plan brief` / `sisi plan --record FILE` / `sisi plan` / `sisi plan --done\|--fail ID "…"` | The dependency graph of a piece of work, recorded before any delegation: `\| node \| class \| needs \| branch \| files \| check \| why \|`, one join every node reaches; refused on a cycle, a missing need, a shared branch, or overlapping files between nodes that can still run at once (the refusal names the file and says to split the nodes or give the shared edit to one small owner node; two nodes may share a file each in its own worktree under one worker join that needs both). A need is only for a result the node uses: between two nodes that share a file it must say what, `id (what it uses from it)`, unless the node merges parallel work. Re-recording never resets a done node whose class, branch, files and check are unchanged. Every record, every `sisi plan` and every returning node prints the width (running or ready now, widest wave, longest path against nodes left, the class mix) and the nodes the most others build on; a chain (at most one node can run while four or more wait) is told to re-plan, once at the end of a turn too. Prints the waves to dispatch together. `sisi pick --node ID` gives the worker and a header for the brief; the hook denies a lead's delegation outside the plan, out of order, unpicked, or without its own worktree, and the end of a turn sends the lead back while ready nodes wait. `sisi judge` closes or reopens the node. A `sisi chore:` brief (models research, plan brief) needs no plan. `"enforce": false` turns denials into reminders |
| `sisi models` / `sisi models research [--record FILE]` | The workers table: at most one row per provider (the plan or account a call draws on) per class (`routine`, `ordinary`, `hard`, `deep`), the cheapest among those within one point of the class's best score (a tie never goes to the dearer one; the dearest tier is its own class, `deep`, never a default for `hard`, `ordinary` or `routine`), the one whose published allowance goes furthest, with its source and quota windows (`5h: N req; week: N req`); the wheel picks a plan less the more of its windows sisi's own delegations have used (never below 5%); research is redone every 3 days by a hard worker. (the shared baseline table ships with sisi in `canon/models.md`), and each worker that is out with when it is back on the wheel; have a worker rebuild it |
| `sisi models offered [--record FILE]` | Save the host's raw offered-model list from stdin and print the chore to match it against the table; `--record FILE` saves the harness's wheel so `sisi pick` only returns models this harness offers |
| `sisi judge WORKER good\|bad\|floor\|out "…" [--minutes N] [--newest] [--node ID \| --chore ID]` | How a delegation went (`floor`: passed the check with no measured reach, merges but counts as bad on the wheel; `out` with the provider's own message when it hit a limit: off the wheel until the stated reset, else for 6 hours, then tried again; its whole provider too when the message states a reset or names a shared quota); the minutes are measured from the pick's delegation (or `--minutes N`) and make the wheel favour faster workers. With several of one worker's jobs open that `--node`/`--chore` can name, a verdict without one is refused and lists them (sisi never guesses which job is meant); `--newest` judges the newest and names what stays open, `--node ID` closes or reopens the job running that plan node, and `--chore ID` closes that chore job |
| `sisi judge WORKER extend MINUTES "<reason>" [--newest] [--node ID \| --chore ID]` | Give a late job more time instead of judging it: the job that is past its limit (past twice it first, else past once, else the oldest, or the job for `--node ID` / `--chore ID`) gets MINUTES more from now, and its late fault clears |
| `sisi recall [--all] [-n N] WORDS...` | Search what was said in past sessions for messages holding every word, newest first (this project's; `--all`: every project) |
| `sisi recall [-n N] --rule START` | Where a rule starting so was learned: the last messages before it, from the transcript |
| `sisi direct "…"` | Allow more direct tool calls this turn, with the reason |

## Searching past sessions

Rules are one-line summaries; the conversation they were distilled from says more. Each agent tool's hooks tell sisi where
the session's transcript file is, and sisi notes it (`recall/sessions.jsonl` in your store: session, path, project folder,
time, whether it was a worker's). `sisi recall WORDS...` then finds the messages of those sessions (what the person and the
agent said, not tool output) that hold every word (a quoted argument is a phrase), newest first:

    sisi recall "build folder" worktree     # this project's sessions
    sisi recall --all -n 20 linter          # every project, up to 20 hits (default 8)
    sisi recall --rule "Never put a"        # where a rule starting so was learned

Each hit is the date, the project, `path:line` in the transcript, who spoke, and about 300 characters around the match, so
the agent can open the file at that line for the rest. `--rule START` finds the rule in `rules/sources.jsonl` (each new rule
records its session, transcript and line) and prints the last few messages before that line.

The index (`recall.db` in your store, readable by you alone) holds only the words of those messages and where each one is
(about 1% of the transcripts' size on real data); a hit is read back from the transcript, so no message text is stored
twice. It is brought up to date at each search for at most about three seconds (a first run over many transcripts says
`indexed N of M transcripts; run again to finish`); nothing is indexed in a hook. Where the Python here has no SQLite FTS5,
nothing is indexed and the noted transcripts are read directly, newest first, within the same time. Transcripts that are
links, gone or not files are skipped, and if another search is indexing, this one searches what is already there. The index
is disposable: a damaged one is deleted and rebuilt, and deleting `recall.db` only costs a rebuild.

## Where things live

Rules live at three levels:

- **The product** (this repository): the code in `sisi/`, and the rulebook in `canon/core.md` — rules useful to everyone
  using sisi, the same for all users. `SPEC.md` is what it aims at.
- **Your store** (`$SISI_DATA`, else `$XDG_DATA_HOME/sisi`, else `~/.local/share/sisi`; a git repository): `rules/user.md`
  (how you like to work, across all your projects), `rules/drops.jsonl` (rules dropped or merged away during `organize`,
  with date, matching problem number, and reason), `models.md` (your workers), `retro.jsonl` (each piece of work: session,
  `retro_seconds`, counts, goal, term, problem; problem tracking reads the last 64,000,000 bytes) and `outcomes.jsonl` (each judged delegation: session, `project_key`, `model`,
  `started`/`ended`, minutes, verdict, why). All plain text you can read and edit.
- **Each project** (`.sisi/rules.md` in the project's folder: in a git repository, the root of its main checkout, shared by
  all its worktrees; outside git, the folder sisi is run in): rules specific to one project. In a bare repository with
  worktrees or a repository made with `--separate-git-dir`, each worktree (or the main checkout and linked worktree)
  has its own list, and `GIT_DIR` in the environment is followed. A worktree's own checked-in
  copy of `.sisi/rules.md` is the committed version; new rules are written in the main checkout, for you to commit. You choose
  whether to check `.sisi/` into git or ignore it (sisi works either way, and never commits or stages it for you). When
  sisi adds to, organizes or moves old rules into `.sisi/rules.md`, it also puts a marked note (`<!-- sisi:begin -->` ... `<!-- sisi:end -->`) in the project
  root's `AGENTS.md` pointing to `.sisi/rules.md`, so the note is in the file those tools read; `revert` does not add or remove the note; after undoing a project's only rule, the empty `.sisi/` folder and the note remain. It is skipped with a
  one-line reason when `AGENTS.md` is read-only, a folder, not UTF-8, a link that is broken or points outside the project
  or into `.git` or `.sisi`, or if writing fails. Deleting the block removes it only until the next rule is written, when
  sisi puts it back. If `AGENTS.md` is checked in, git shows it as modified until you commit it (sisi never commits it),
  and if `.sisi/` is git-ignored, people who clone the project get a note pointing at a file they do not have. A
  hard-linked `AGENTS.md` is replaced by a separate file. Old project rules moved from your store are not undone by
  `revert`; the old list stays in your store's git history (`git -C ~/.local/share/sisi log -p -- rules/projects`).
- **The rulebook every session loads** (`generated/core.md`) is built from the product (`canon/core.md`) and your user
  rules (`rules/user.md`). Project rules are not in the generated rulebook; they are printed at session start by the `tick`
  hook (for tools whose session-start output reaches the agent), pointed to by the `AGENTS.md` note, and shown by `sisi rules`.
- **Scratch** (session state, bytecode): `$SISI_STATE`, else `$XDG_STATE_HOME/sisi`, else `~/.local/state/sisi`.
  Releases live in `$SISI_LIB`, else `~/.local/lib/sisi`.

Settings go under `"core"` in `config.json` in your store: `gate`, `meter`, `direct_calls` (8),
`direct_extension` (8), `rules_lines` (30), `rules_chars` (4000), `organize_after` (8), `research_days` (7), `offered_hours` (24: hours before a saved list of offered models is stale), `worker_minutes` (90: a delegation is late after this many minutes, or its own `--limit`),
`shell_workers` (false), `retro_minutes` (5: work that passed every check, delegated nothing and took less than this many minutes from `sisi done` closes without a retro),
`deny_shell` (a list of `[regex, message]` pairs: a shell command matching one is denied with its message, or only reminded when `enforce` is false; the default stops a broad `pkill -f`/`killall` and a `git push` piped into a filter; set your own list to replace it, e.g. `["^(?!prlimit --core=1:1 -- )(make|cargo)\\b", "prefix builds with prlimit"]` to require a prefix on build commands),
`disk_free_percent` (20), `disk_drop_percent` (5: of the disk, held by this repository's linked worktrees), `checkouts` (8; setting any of these three to 0 turns that tripwire off). Workers are started with the host's own delegation tool, so by default a shell command
that starts a worker (`opencode`, `muse`, `agy`: the first word of a command line in your models table) gets a
note. Set `"shell_workers": true` to allow it: it is then free on the meter, and needs a pick like any
delegation, and `sisi pick` prints the command line.
