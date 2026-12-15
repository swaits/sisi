"""The hooks the agent tool calls: session start, each request, before each tool call, end of turn."""
import json, os, re, sys, time
from . import models, rules, store

# A delegated session says so in the first lines of its first request (the brief), or a host's bracketed line
# at the start of a line says an agent, not the user, sent it.
WORKER = re.compile(r"(?im)^\W*(you are a (worker|subagent|sub-agent|delegate)\b|do this task yourself|do not delegate)|\A\s*\[[^\]\n]{0,200}\bsent this message, not the user\.?\]")
DIRECT = ("shell", "read", "edit", "search", "web")  # the classes of tool call the meter counts

METER = ("sisi: %d direct tool calls this turn (the limit is %d). Delegate the rest when a worker costs less. `sisi models` lists your workers and `sisi pick routine|ordinary|hard|deep` "
         "chooses one. If doing it directly costs less, say why with `sisi direct \"<reason>\"` (%d more).")
GATE = ("sisi: this piece of work changed things and has no retro yet. Run `sisi retro` to see what happened, then record `sisi retro --gap \"<gap>\" --cause \"<cause>\" --improve \"<rule>\" --term <term> --problem N|\"<name>\" --level core|user|project` "
        "or `sisi retro --no-gap \"<evidence>\" --term <term> --better \"<what would score better>\"` (or pause: `sisi retro --later \"<what it waits for>\"`).")
NODONE = "sisi: no done is recorded yet. Define what the person wants and what comes next now: `sisi done --goal \"<their goal>\" --check \"<a check that can fail>\" [--check ...] --next \"<what comes next and what you do about it>\"`."
UNPICKED = ("sisi: the wheel did not give you this worker (or no model is named, so it would run on your own). Run `sisi pick --node ID` "
            "(`sisi pick routine|ordinary|hard|deep` for a `sisi chore:` brief) and name the model it gives.")
NOLOOK = ("sisi: this brief asks for something the person will look at but states no look (typefaces, sizes, colours, spacing, layout at each width). "
          "Choose it with the person from previews and put it in the brief, or add a line 'Look: <the existing design it follows>'.")
UNKNOWN = "sisi: the worker you named is not in the models table, so the table is out of date. Rebuild it now with a research worker (`sisi models research` prints the brief; `sisi models research --record FILE` records the answer), and use `sisi pick` next time."
NOSHELL = "sisi: do not shell out to a worker; start it with the host's delegation tool next time."
FAILED = "sisi: check %s failed. A failed check is a gap: record `sisi retro --gap \"<where it fell short>\" --cause \"<the root cause>\" --improve \"<the rule that prevents it>\" --term <term> --problem N|\"<name>\" --level core|user|project` (or pause: `sisi retro --later \"<what it waits for>\"`)."
OPEN = "sisi: these checks have no verdict yet: %s. Give each one: `sisi done --pass N \"<evidence>\"` or `sisi done --fail N \"<why>\"` (or pause: `sisi retro --later \"<what it waits for>\"`)."
LATE = "%s was started %s and has not reported. Check it: if still running, let it finish (this reminder is shown once); if dead or unwanted, cancel it and run `sisi judge WORKER bad \"<why>\"%s`; if it reported, run `sisi judge WORKER good|bad \"<why>\"%s`."

# The names each host gives a hook's fields; the first one present (and of the right type) wins.
FIELDS = (("session_id", str, ("session_id", "sessionId", "conversation_id", "conversationId")),
          ("tool_name", str, ("tool_name", "toolName", "tool", "toolCall.name")),
          ("tool_input", dict, ("tool_input", "toolInput", "input", "toolCall.args")),
          ("prompt", str, ("prompt", "lastUserInput")),
          ("transcript_path", str, ("transcript_path", "transcriptPath")),
          ("last_message", str, ("last_assistant_message",)),
          ("hook_event_name", str, ("hook_event_name", "hookEventName")),
          ("cwd", str, ("cwd", "workspace_roots", "workspacePaths")))
SUBAGENT = ("agent_id", "agentId", "subagent_id", "subagentType", "agent_transcript_path")
_classes = None


def normalize(p):
    """Any host's hook input as one shape. A field of the wrong type is empty, never an error."""
    def get(name):
        v = p
        for part in name.split("."):
            v = v.get(part) if isinstance(v, dict) else None
        return v
    out = {}
    for key, kind, names in FIELDS:
        vals = [get(n) for n in names]
        if key == "cwd":
            vals = [v[0] if isinstance(v, list) and v else v for v in vals]  # workspace_roots is a list
        out[key] = next((v for v in vals if isinstance(v, kind) and v), kind())
    out["subagent"] = any(get(n) for n in SUBAGENT) or "/subagents/" in str(get("transcript_path") or "")
    return out


def payload():
    try:
        p = json.load(sys.stdin)
    except ValueError:
        p = None
    return normalize(p if isinstance(p, dict) else {})


def tool_class(tool):
    """shell, read, edit, search, web or delegate, by the table in canon/tools.json; "" for any other tool."""
    global _classes
    if _classes is None:
        try:
            raw = json.loads(store.read(os.path.join(store.ROOT, "canon", "tools.json")))
            _classes = {n: c for c, names in raw.items() for n in names}
        except (ValueError, AttributeError, TypeError):
            _classes = {}  # a missing or broken table meters nothing rather than breaking the session
    return _classes.get(t := tool.lower()) or ("delegate" if t.endswith("delegate_task") else "")


def own(command):
    """A shell command that runs only sisi (optionally chained with ; / && or piped to grep/tail/head): free."""
    tok_re = re.compile(r"[ \t]*(?:(?!\|\||\|&)(&&|[;|])|((?:'[^']*'|\"(?:\\.|(?!\$[({])[^\"\\`])*\"|\\[^\n]|(?!\$[({])[^\s'\";<>|&()`\\])+))")
    s, pos, op, ok = command.strip(), 0, ";", False
    while pos < len(s) and (m := tok_re.match(s, pos)):
        pos, tok, w = m.end(), m.group(1), (m.group(2) or "").strip("\"'")
        if (tok and not ok) or (not tok and op and not (os.path.basename(w) == "sisi" if op != "|" else w in ("grep", "tail", "head"))):
            return False
        op, ok = (tok, False) if tok else ("", True)
    return ok and pos == len(s)


def say(text):
    """A hook message, naming sisi by its full path when `sisi` is not on PATH."""
    import shutil
    return text if shutil.which("sisi") else "`".join(p if i % 2 == 0 else re.sub(r"(?<![\w/-])sisi(?= (?!chore:|node:)[a-z-])", os.path.join(store.LIB, "current", "bin", "sisi"), p) for i, p in enumerate(text.split("`")))


def _begin(state, cwd):
    if "started" not in state:
        state.update(started=time.time(), project=store.project_key(cwd), snapshot=store.snapshot(cwd))


def _transcript(s, sid, p, cwd, worker):
    """Note where this session's raw record is, once per (session, path): `sisi recall` searches it."""
    if (path := p["transcript_path"]) and s.get("transcript") != path:
        s["transcript"] = path
        try:
            note = store.data("recall", "sessions.jsonl")
            os.close(os.open(note, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600))  # the person's alone
            store.append(note, json.dumps({"session": sid, "path": path, "cwd": store.project_root(cwd), "time": int(time.time()), "worker": bool(worker)}))
        except OSError:
            pass


def _faults(cwd, gate=False, sid=""):
    if gate and not os.path.lexists(os.path.join(store.STATE, "core-faults", store.project_key(cwd) + ".json")):
        return ""
    from . import faults
    return faults.gate(cwd, sid) if gate else faults.check(cwd, sid)


def tick(p):
    """Session start: remember where the work began; print this project's learned rules and what is due."""
    sid, cwd, worker = p["session_id"], p["cwd"] or os.getcwd(), p["subagent"]
    __import__("sisi.install", fromlist=["maybe_auto_update"]).maybe_auto_update()  # lazy: keeps importing this module free of install's heavier imports
    if sid:
        with store.session(sid) as s:
            _begin(s, cwd)
            worker = worker or bool(s.get("worker"))
            _transcript(s, sid, p, cwd, worker)
        env = os.environ.get("CLAUDE_ENV_FILE")
        if env and re.fullmatch(r"[A-Za-z0-9_-]+", str(sid)):
            store.append(env, "export SISI_SESSION_ID=%s" % sid, once=True)  # so `sisi retro` knows its session
    if not os.path.exists(os.path.join(store.DATA, "generated", "core.md")):
        rules.build_rulebook()
    (text := "\n".join(x for x in (rules.project_text(cwd), rules.core_note(cwd), rules.due(cwd, claim=True), models.stale(), "" if worker else _faults(cwd, False, sid)) if x)) and print(text)
    return 0


def _late_lines(late1, cwd):
    now, cfg_m = time.time(), store.config()["worker_minutes"]
    def prog(branch, ext):
        rc, out = store.git(["log", "-1", "--format=%ct", branch], cwd, timeout=2) if branch else (1, "")
        return "commit %dm ago on %s" % (max(0, int((now - int(out.strip())) / 60)), branch) if rc == 0 and out.strip().isdigit() else "extended %dm ago" % max(0, int((now - ext) / 60)) if ext is not None else "no report since it started"
    return ["sisi: %s has run %dm (limit %gm); last progress: %s" % (who, int((now - t) / 60), lim if lim is not None else cfg_m, prog(b, e)) for who, t, lim, b, e in late1]


def prompt(p):
    """Each request: a new turn begins. The first request tells a delegated worker from a lead."""
    sid, cwd, worker, late1 = p["session_id"], p["cwd"] or os.getcwd(), p["subagent"], []
    if sid:
        with store.session(sid) as s:
            _begin(s, cwd)
            if not s.get("prompts") and WORKER.search(p["prompt"][:2000]):
                s["worker"] = True
            worker = worker or bool(s.get("worker"))
            _transcript(s, sid, p, cwd, worker)
            worker or not p["prompt"].strip() or WORKER.search(p["prompt"][:2000]) or s.update(said=((s["said"] if isinstance(s.get("said"), list) else []) + [" ".join(p["prompt"].split())[:8000]])[-20:])  # the person's own words
            s["prompts"] = s.get("prompts", 0) + 1
            s.get("prompts_since") or s.update(began=time.time())  # the first request of a piece of work
            s["prompts_since"] = s.get("prompts_since", 0) + 1
            s["direct"], s["extra"], s["blocks"], s["claimed"] = 0, 0, 0, 0
            not worker and (models.sync_late(s, cwd, sid), late1 := [(models.job_ref(s, w, t)[0], t, *rest) for w, t, *rest in models.late(s, 1)])
    not worker and (text := "\n".join(x for x in [_faults(cwd, False, sid)] + _late_lines(late1, cwd) if x)) and print(text)
    return 0


# A brief states no look when it makes something (MAKING), names two or more of SCREEN and has neither a `Look:` / `Design system:` line nor three
# of the four GROUPS (type, colour, spacing, grid). Each entry is a regular expression, tried against the lowercase brief.
SCREEN = ("layouts?", "screens?", "screenshots?", "windows?", "viewports?", "phone[- ]widths?", "responsive", "stylesheets?", "css", "dark mode", "light and dark",
          "typefaces?", "toolbars?", "sidebars?", "modals?", "dialog box(?:es)?", "cards?", "panels?", "charts?", "buttons?", "headlines?", "wraps", "scroll\\w*",
          "ui", "onboarding", "pdfs?", r"print(?:able|er|ing|ed)", "footer", "terminal")
_SCREEN = re.compile(r"\b(?:(" + r")|(".join(SCREEN) + r"))\b")
MAKING = re.compile(r"\b(?:build\w*|creat\w*|mak(?:e|es|ing)\b|(?:re)?design\w*|restyle\w*|adds?\b|adding\b|lay(?:s|ing)? out|implement\w*|writ(?:e|es|ing)\b|generat(?:e|es|ing)\b|produc(?:e|es|ing)\b)")
GROUPS = re.compile(r"((?:fonts?|typefaces?|typography|type scale|helvetica|arial|roboto|georgia|garamond|times new roman|system-ui|sans-serif|segoe ui|sf pro|\binter\b))|((?:#[0-9a-f]{3,8}\b|palettes?|colou?r schemes?))|((?:padding|margins?|\bgaps?\b|spacing|radius))|((?:\bgrids?\b|columns?|breakpoints?))")
LOOK_LINE = re.compile(r"(?im)^\W{0,6}(?:look|design system)\s*:")


def screen_brief_without_look(text):
    """True when a brief asks for something the person will look at and states no look for it. Anything that is not text is False."""
    t = text.lower() if isinstance(text, str) else ""
    return bool(MAKING.search(t)) and len({m.lastindex for m in _SCREEN.finditer(t)}) >= 2 and not LOOK_LINE.search(t) and len({m.lastindex for m in GROUPS.finditer(t)}) < 3


def _shell_rule(cfg, command):
    """The message of the first deny_shell [regex, message] pair the command matches (a bad pair is skipped), else ''."""
    for pair in cfg["deny_shell"] if isinstance(cfg["deny_shell"], list) else ():
        try:
            if re.search(pair[0], command):
                return "sisi: %s (deny_shell in config.json)" % pair[1]
        except (re.error, TypeError, LookupError):
            pass
    return ""


def watch(p):
    """Before a tool call by the lead: count it, record delegations, and remind when off-course (never blocking)."""
    sid, tool, ti = p["session_id"], p["tool_name"].lower(), p["tool_input"]
    if p["hook_event_name"] not in ("", "PreToolUse") or not sid:
        return 0
    kind, cfg = tool_class(tool), store.config()
    command = next((v for k in ("command", "cmd", "CommandLine") if isinstance(v := ti.get(k), str) and v), "")
    if kind == "shell" and not own(command) and (hit := _shell_rule(cfg, command)):  # lead, worker and subagent alike
        out = {"permissionDecision": "deny", "permissionDecisionReason": hit} if cfg["enforce"] else {"additionalContext": hit}
        return print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **out}})) or 0
    if p["subagent"]:
        return 0
    notes, deny = [], []
    with store.session(sid) as s:
        _begin(s, p["cwd"] or os.getcwd())
        if s.get("worker") or (kind == "shell" and own(command)):
            return 0
        shell = kind == "shell" and models.is_call(command)
        if kind == "delegate" or shell:
            brief = command if shell else max((v[:64000] for v in ti.values() if isinstance(v, str)), key=len, default="")  # the longest text field is the brief
            target = ti.get("target") if isinstance(ti.get("target"), dict) else {}
            names = (ti.get("model"),) if tool == "agent" else (ti.get("model"), target.get("model"), ti.get("agent"))
            text = command if shell else next((n for n in names if n and isinstance(n, str)), "")
            stop, soft, node, chore, probe = _outside(s, tool, ti, brief, text, shell, names, cfg)
            # deny only a lead (it has had a request) whose call sisi can read; anything else is reminded, never stopped
            if stop and cfg["enforce"] and s.get("prompts") and brief.strip():
                deny = stop + soft
            else:
                notes += stop + soft
                screen_brief_without_look(brief) and notes.append(NOLOOK)
                s.update(probe)  # the pick this delegation spent, if any
                cid = s["chores"].pop(chore)[3] if chore is not None else None
                if (c := probe.get("claimed")) and cid:
                    k, m = "%s %r" % c, s.get("meta") if isinstance(s.get("meta"), dict) else {}
                    s["meta"] = {**m, k: {**(m.get(k) if isinstance(m.get(k), dict) else {}), "chore": cid}}
                if node and probe.get("claimed"):
                    from . import plan
                    plan.start(s, node, *probe["claimed"])
                s.pop("claimed", None)
                s["delegations_since"] = s.get("delegations_since", 0) + 1
                s.pop("paused", None)
        elif kind == "edit" and not s.get("done"):
            notes.append(NODONE)
        if kind in DIRECT and not shell:
            limit = cfg["direct_calls"] + s.get("extra", 0)
            cfg["meter"] and s.get("direct", 0) >= limit and notes.append(METER % (s.get("direct", 0), limit, cfg["direct_extension"]))
            if kind == "edit":
                s["changed"] = True
                s.pop("paused", None)
            s["direct"], s["direct_since"] = s.get("direct", 0) + 1, s.get("direct_since", 0) + 1
    if deny:  # Claude Code, Codex and Qwen Code all read this shape; the reason goes to the model
        return print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                        "permissionDecisionReason": say("\n".join(deny + notes))}})) or 0
    notes and print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": say("\n".join(notes))}}))
    return 0


def _outside(s, tool, ti, brief, text, shell, names, cfg):
    """(why it strays, reminder lines, the plan node it starts, the issued chore it spends, the state with its pick spent)."""
    from . import plan
    why, soft = [], []
    stray, node, chore = plan.deny(s, brief, shell)
    shell and not cfg["shell_workers"] and why.append(NOSHELL)
    s.get("done") or chore is not None or why.append(NODONE)
    stray and (cfg["enforce"] or plan.get(s)) and why.append(stray)  # as reminders, plan notes only once there is a plan
    offered_chore = chore is not None and isinstance(s.get("chores"), list) and s["chores"][chore][0] == "models offered"
    probe = json.loads(json.dumps({k: s.get(k) for k in ("picked", "starts", "pending", "meta", "workers_since") if k in s}))
    table_text = store.read(models.table()) + "\n" + models.wheel()[0]
    if tool != "workflow" and not models.claim(probe, text, not shell and bool(names[0]), node):
        known = models.known(table_text, text)
        if not offered_chore and models.usable(table_text):  # with no usable table there is nothing to pick from: `sisi models` says to research it
            not shell and text.strip() and not known and models.stale(text)
            why.append(UNKNOWN if not shell and text.strip() and not known else UNPICKED)
    elif tool != "workflow":
        w = probe["workers_since"][-1]
        probe["claimed"] = (w, probe["starts"][w][-1])
        m = (probe.get("meta") or {}).get("%s %r" % probe["claimed"]) or {}
        node and m.get("node") not in (None, node) and why.append("sisi: this worker was picked for node %s, not %s; pick again with `sisi pick --node %s`." % (m["node"], node, node))
    if node and plan.concurrent(s, node) and ti.get("isolation") != "worktree":
        (why if tool in ("agent", "task") or tool.endswith("delegate_task") else soft).append(
            "sisi: node %s runs beside others: start it with isolation \"worktree\" so it gets its own checkout." % node)
    return why, soft, node, chore, probe


def direct(args, cwd=None):
    """`sisi direct "<reason>"`: the lead says why doing more itself costs less than delegating it."""
    reason, sid, cfg = " ".join(" ".join(args).split()), store.current_session(cwd), store.config()
    if len(reason.split()) < 4 or not sid:
        print('usage: sisi direct "<why doing this yourself costs less than briefing a worker>"')
        return 1
    with store.session(sid) as s:
        s["extra"] = s.get("extra", 0) + cfg["direct_extension"]
        s.setdefault("reasons_since", []).append(reason[:200])
    print("%d more direct calls this turn. The reason goes into the retro." % cfg["direct_extension"])
    return 0


def _block(reason):
    reason.strip() and print(json.dumps({"decision": "block", "reason": say(reason.strip())}))
    return 0


def gate(p, for_subagent=False):
    """End of turn: when the lead changed things and has not held the retro, send it back to hold it."""
    sid, cwd = p["session_id"], p["cwd"] or os.getcwd()
    if for_subagent or not sid or p["subagent"] or not store.config()["gate"]:
        return 0
    with store.session(sid) as s:
        _begin(s, cwd)
        claim = "" if s.get("claimed") else __import__("sisi.faults", fromlist=["claim"]).claim(p["transcript_path"], p["last_message"])  # asked once a turn, of workers too
        claim and s.update(claimed=1)
        if s.get("worker"):
            return _block(claim)
        models.sync_late(s, cwd, sid)
        open_f, starts = _faults(cwd, True, sid), s["starts"] if isinstance(s.get("starts"), dict) else {}
        seen = [x for x in (s["reminded"] if isinstance(s.get("reminded"), list) else [])
                if isinstance(x, list) and len(x) == 2 and x[1] in (starts.get(x[0]) if isinstance(starts.get(x[0]), list) else ())]
        late = models.overdue({"starts": {w: [t for t in v if [w, t] not in seen] for w, v in starts.items() if isinstance(v, list)}, "meta": s.get("meta")})
        reason, demand = " ".join("sisi: " + LATE % (who, time.strftime("%H:%M", time.localtime(t)), flag, flag) for w, t in late for who, flag in [models.job_ref(s, w, t, False)]), False
        if not reason and isinstance(s.get("plan"), dict):  # ready worker nodes not started: dispatch them before the turn ends
            from . import plan
            reason = plan.gate(s)
        if not reason and not s.get("paused"):
            checks = (s.get("done") or {}).get("checks") or []
            unsaid = ["%d. %s" % (i, c["text"]) for i, c in enumerate(checks, 1) if not c["verdict"]]
            failed = [str(i) for i, c in enumerate(checks, 1) if c["verdict"] == "fail"]
            worked = s.get("changed") or store.snapshot(cwd) != s.get("snapshot")
            quick = 0 <= time.time() - s.get("began", 0) < 60 * store.config()["retro_minutes"] and not s.get("delegations_since") and not s.get("fails_since")
            if checks and not unsaid and not failed and (not worked or quick):
                from . import retro
                if not retro.unfinished(s):
                    retro.record(s, cwd, {}, sid)  # every check passed and nothing changed, or it was quick and alone: the work closes itself
            else:
                reason = "" if unsaid and models.waiting(s) else OPEN % "; ".join(unsaid) if unsaid else GATE if worked else FAILED % ", ".join(failed) if failed else ""
                demand = bool(reason and not unsaid)
        reason = " ".join(x for x in (open_f, reason) if x)
        if reason and s.get("blocks", 0) < 2:
            seen += [[w, t] for w, t in late]
        s.pop("reminded", None) if not seen else s.update(reminded=seen)
        if not reason or s.get("blocks", 0) >= 2:
            return _block(claim)
        s["blocks"] = s.get("blocks", 0) + 1
        demand and s.setdefault("retro_demanded", time.time())
        if unjudged := models.unjudged(s):
            reason += "\nsisi: unjudged jobs: " + ", ".join(unjudged)
    return _block(reason + "\n" + claim)
