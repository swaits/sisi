"""Wiring sisi into every agent tool on the machine, and putting a checked copy of the product in place."""
import json, os, re, shutil, subprocess, sys, tempfile, time
from . import models, rules, store

BLOCK = re.compile(r"<!-- sisi:begin -->\n.*?<!-- sisi:end -->\n?", re.S)
SISI = re.compile(r"bin/sisi (tick|prompt|watch|gate)\b")  # what marks a hook entry as sisi's, old or new
SUBS = ("tick", "prompt", "watch", "gate")


def _current():
    return os.path.join(store.LIB, "current")


def _book():
    return os.path.join(store.DATA, "generated", "core.md")


def _table():
    try:
        return json.loads(store.read(os.path.join(store.ROOT, "canon", "harnesses.json")))
    except ValueError:
        return []


def _dir(h):
    """The tool's folder when it is installed, else None."""
    d = os.environ.get(h.get("env", "")) or os.path.expanduser(h["detect"])
    return d if os.path.isdir(d) else None


def _read(path):
    """The file's text, "" when there is none. A file that cannot be read as text raises, so it is never overwritten."""
    if not os.path.lexists(path):
        return ""
    with open(path, encoding="utf-8") as f:
        return f.read()


def _save(path, text):
    real = os.path.realpath(path)  # a link to the real file (a dotfiles repository) stays a link
    if os.path.exists(real) and not os.stat(real).st_mode & 0o200:
        raise OSError("it is read-only")
    store.write(real, text)


def _ours(entry):
    return isinstance(entry, dict) and bool(SISI.search(str(entry.get("command"))))


def _load(path):
    """The hooks file's JSON object and its hooks. ValueError when sisi cannot edit it safely."""
    raw = _read(path)
    try:
        doc = json.loads(raw) if raw.strip() else {}
    except ValueError:
        raise ValueError("it is not plain JSON (a comment or a trailing comma?)")
    hooks = doc.get("hooks", {}) if isinstance(doc, dict) else None
    if not isinstance(hooks, dict) or not all(isinstance(v, list) for v in hooks.values()):
        raise ValueError("its hooks are not in a shape sisi can edit")
    return raw, doc, hooks


def _entries(h):
    """The hook entries this tool gets, in order: (event, entry)."""
    exe, spec = os.path.join(_current(), "bin", "sisi"), h["hooks"]
    return [(spec[sub], dict({"matcher": "*"} if sub == "watch" else {}, hooks=[
        {"type": "command", "command": "test -x %s || exit 0 ; %s %s" % (exe, exe, sub)}])) for sub in SUBS]


def _env(out, defaults, previous, adding):
    """Update only missing defaults or values still owned by sisi. Keep a pre-existing empty env."""
    current = out.get("env", {})
    if not isinstance(current, dict):
        return {}
    ours = {k: v for k, v in defaults.items() if current.get(k) == v and previous.get("set", {}).get(k) == v}
    if adding:
        ours.update({k: v for k, v in defaults.items() if k not in current})
        if ours:
            made = "env" not in out or previous.get("made", False)
            out["env"] = {**current, **ours}
            return {"set": ours, "made": made}
    elif ours:
        out["env"] = {k: v for k, v in current.items() if k not in ours}
        if not out["env"] and previous.get("made"):
            del out["env"]
    return {}


def _sync(path, wanted, env=None):
    """Commit ownership only after the settings write succeeds, so a failed uninstall can be retried."""
    with store.lock("settings"):
        raw, doc, hooks = _load(path)
        out = dict(doc)
        if env:
            from . import agent_settings
            real, own = os.path.realpath(path), os.path.join(store.STATE, "agent-env.json")
            owned = json.loads(agent_settings.read_bytes(own) or "{}")
            if not isinstance(owned, dict) or not isinstance(prev := owned.get(real, {}), dict) or not isinstance(prev.get("set", {}), dict):
                raise ValueError("invalid agent settings record")
            rec = _env(out, env, prev, bool(wanted))
        if not env or rec == prev:
            return _edit(path, wanted, raw, doc, hooks, out)
        if rec:
            owned[real] = rec
        else:
            owned.pop(real, None)
        pending = own + ".pending"
        store.write(pending, json.dumps(owned))  # establish that we can save the undo record first
        try:
            result = _edit(path, wanted, raw, doc, hooks, out)
            os.replace(pending, own)
            return result
        finally:
            if os.path.exists(pending):
                os.remove(pending)


def _edit(path, wanted, raw, doc, hooks, out):
    new = {}
    for event, groups in hooks.items():
        kept = []
        for g in groups:
            inner = g.get("hooks") if isinstance(g, dict) else None
            mine = [x for x in inner if _ours(x)] if isinstance(inner, list) else []
            if not mine:
                kept.append(g)
            elif len(mine) < len(inner):
                kept.append(dict(g, hooks=[x for x in inner if not _ours(x)]))
        if kept or not groups:
            new[event] = kept
    for event, entry in wanted:
        new.setdefault(event, []).append(entry)
    if new or "hooks" in doc:
        out["hooks"] = new
    if out == doc:
        return "unchanged"
    if _read(path) != raw:
        raise ValueError("the settings changed during install")
    if raw and wanted and not os.path.exists(os.path.realpath(path) + ".before-sisi"):
        store.write(os.path.realpath(path) + ".before-sisi", raw)
    if not wanted and out in ({}, {"hooks": {}}):
        os.remove(os.path.realpath(path))  # nothing but sisi's entries was there
        return "file removed"
    _save(path, json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    return "wired" if wanted else "removed"


def _clean(h, d):
    """Take out what an older sisi left in this tool: its hook entries in a json file, or a file it generated."""
    done = []
    for rel in h.get("clean", []):
        path = os.path.join(d, rel)
        if rel.endswith(".json"):
            how = _sync(path, [])
            done += ["sisi's entries from " + rel] if how == "removed" else [rel] if how == "file removed" else []
        elif os.path.isfile(path) and not os.path.islink(path) and "sisi:generated" in _read(path)[:300]:
            os.remove(path)
            done.append(rel)
    return "removed " + ", ".join(done) if done else ""


def _rulebook(h, d, book, mode):
    """Deliver the rulebook to the tool's instructions file. mode: add (create it), refresh (only what sisi put
    there), remove, or check. Returns how it stands; a file sisi cannot own is left alone and reported."""
    target = os.path.join(d, h["rules"])
    if os.path.islink(target):
        if os.path.realpath(target) != os.path.realpath(book):
            return "left alone: it is a link to %s, not to the rulebook" % os.path.realpath(target)
        if mode == "remove":
            os.remove(target)
            return "link removed"
        return "linked"
    text = _read(target)
    block = "<!-- sisi:begin -->\n%s<!-- sisi:end -->\n" % ("@%s\n" % book if h.get("import") else store.read(book))
    found = BLOCK.search(text)
    if mode == "remove":
        if found:
            rest = BLOCK.sub("", text, count=1)
            os.remove(target) if not rest else _save(target, rest)
        return "removed" if found else ""
    if not found and mode == "add":
        if not os.path.exists(target) and not h.get("import"):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.symlink(book, target)
            return "linked"
        _save(target, block + text)
        found = True
    elif found and mode != "check":
        (new := BLOCK.sub(lambda m: block, text, count=1)) != text and _save(target, new)
    if not found:
        return "MISSING (run `sisi install`)"
    return "imported" if h.get("import") else "in a marked block"


def refresh(book):
    """The rulebook was rebuilt: bring the copy that sisi put into a tool's real instructions file up to date."""
    for h in _table():
        try:
            if h.get("rules") and _dir(h):
                _rulebook(h, _dir(h), book, "refresh")
        except (OSError, ValueError):
            pass


def _apply(mode):
    book, bad = rules.build_rulebook() if mode == "add" else _book(), 0
    for h in _table():
        d = _dir(h)
        wire = lambda: _sync(os.path.join(d, h["hooks"]["file"]), _entries(h) if mode == "add" else [], h.get("set_env")) if h.get("hooks") else ""
        steps = [("hooks", wire), ("old files", lambda: _clean(h, d))]
        if h.get("agent_settings"):
            from . import agent_settings
            steps.append(("agent settings", lambda: agent_settings.sync(d, h["agent_settings"], mode)))
        if h.get("rules"):
            steps.insert(0, ("rulebook", lambda: _rulebook(h, d, book, mode)))
        for label, step in steps if d else ():
            try:
                msg = step()
            except (OSError, ValueError) as e:
                msg, bad = "left alone (%s)" % e, 1
            if msg:
                print("%s %s: %s" % (h["name"], label, msg))
    return bad


def _command(mode):
    """`sisi` on PATH: ~/.local/bin/sisi, a link to the launcher. Anything else already there is left alone."""
    link, exe = os.path.join(store.HOME, ".local", "bin", "sisi"), os.path.join(_current(), "bin", "sisi")
    mine = os.path.islink(link) and os.readlink(link) == exe
    if mode == "remove" and mine:
        os.remove(link)
        try:
            os.removedirs(os.path.dirname(link))  # the folders install made, while they are empty
        except OSError:
            pass
    elif mode == "add" and not os.path.lexists(link):
        os.makedirs(os.path.dirname(link), exist_ok=True)
        os.symlink(exe, link)
        print("sisi command: linked %s" % link)
    elif mode == "add" and not mine:
        print("sisi command: left alone: %s is already there and is not sisi's link to %s" % (link, exe))


def install():
    """Rulebook and hooks into every tool that is installed, and `sisi` on PATH. Safe to repeat."""
    _command("add")
    return _apply("add")


def uninstall():
    """Take out exactly what install put in."""
    _command("remove")
    return _apply("remove")


def _source():
    """The URL this checkout came from: its github or origin remote, else its first. "" when it has none."""
    names = store.git(["remote"], store.ROOT)[1].split()
    for name in [n for n in ("github", "origin") if n in names] + names:
        rc, url = store.git(["remote", "get-url", name], store.ROOT)
        return url.strip() if rc == 0 else ""
    return ""


SHA = r"[0-9a-f]{40}"


def _head(root):
    """The commit a release of this checkout is of: HEAD, with "-dirty" when the tree differs from it (a developer's
    unpushed release is never auto-replaced), "" outside git."""
    rc, sha = store.git(["rev-parse", "HEAD"], root)
    return sha.strip() + ("-dirty" if store.git(["status", "--porcelain", "--", ":(top)", ":(top,exclude).sisi"], root)[1].strip() else "") if not rc and re.fullmatch(SHA, sha.strip()) else ""


def _current_commit():
    """The commit the release in use records (SOURCE line three), "" when it records none (an old release)."""
    return (store.read(os.path.join(_current(), "SOURCE")).split("\n") + ["", "", ""])[2].strip()


def _auto_log(result, old="", new=""):
    try:
        store.append(os.path.join(store.STATE, "auto-update.log"), "%s %s %s->%s" % (time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()), result, (old or "?")[:7], (new or "?")[:7]))
    except OSError:
        pass
    return 0


def _float(text, default):
    try:
        return float(text)
    except (TypeError, ValueError):
        return default


def maybe_auto_update():
    """Session start: print a pending updated-itself notice once, and when a check is due start `sisi update --auto`
    fully detached. No network or git here, silent on any failure, and the new timestamp is written before starting."""
    try:
        path = os.path.join(store.STATE, "auto-update-notice")
        try:
            os.replace(path, taken := "%s.taken-%d" % (path, os.getpid()))  # claim it first: only one session start wins
            new, _, old = store.read(taken).strip().partition(" ")
            os.remove(taken)
            new and print("sisi: updated itself to %s (was %s); `sisi rollback` goes back." % (new[:7], old[:7] if old else "unknown"))
        except OSError:
            pass
        cfg, exe = store.config(), os.path.join(_current(), "bin", "sisi")
        stamp = os.path.join(store.STATE, "auto-update-check")
        if not cfg.get("auto_update") or not os.path.isfile(exe) or time.time() - _float(store.read(stamp).strip() or 0, 0) < _float(cfg.get("update_hours"), 24) * 3600:
            return  # off, nothing installed to update yet, or not due (no stamp is spent before an install exists)
        store.write(stamp, str(time.time()))
        with open(os.path.join(store.STATE, "auto-update.log"), "ab") as log:
            subprocess.Popen([sys.executable, "-B", exe, "update", "--auto"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, close_fds=True)
    except Exception:
        pass


def _switch(dest):
    tmp = _current() + ".new"
    if os.path.lexists(tmp):
        os.remove(tmp)
    os.symlink(dest, tmp)
    os.replace(tmp, _current())


def release():
    """Run the tests, then make this copy the one the hooks run. The four newest releases are kept. Run through the
    installed command (a copy in the releases folder) it releases the checkout that copy came from, if there is one."""
    folder, src = os.path.join(store.LIB, "releases"), (store.read(os.path.join(store.ROOT, "SOURCE")).split("\n") + ["", ""])[1].strip()
    if store.ROOT.startswith(os.path.realpath(folder) + os.sep):  # the installed command: a copy of it ships nothing new
        if src and os.path.isfile(os.path.join(src, "bin", "sisi")):  # SOURCE: the remote's url, then the checkout's path
            print("sisi release: this is the installed copy; releasing from %s instead." % src)
            return subprocess.run([sys.executable, os.path.join(src, "bin", "sisi"), "release"]).returncode
        print("sisi release: run it from the source checkout.")
        return 1
    head = _head(store.ROOT)  # before the test run: it leaves __pycache__ behind, which is not a change to the product
    if subprocess.run([sys.executable, os.path.join("tests", "run.py")], cwd=store.ROOT).returncode:
        print("sisi release: the tests fail. Nothing was released.")
        return 1
    name = time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "%03dZ" % (time.time() % 1 * 1000)  # two in one second differ
    dest = os.path.join(folder, name)
    shutil.copytree(store.ROOT, dest, ignore=shutil.ignore_patterns(".git", ".agent-work", ".sisi", "__pycache__"))
    store.write(os.path.join(dest, "SOURCE"), "%s\n%s\n%s\n" % (_source(), os.path.abspath(store.ROOT), head))
    _switch(dest)
    subprocess.run([os.path.join(dest, "bin", "sisi"), "rulebook"])
    for old in [o for o in sorted(os.listdir(folder)) if o != name][:-3]:  # never the one just put in use, even when the clock is behind
        shutil.rmtree(os.path.join(folder, old), ignore_errors=True)
    print("released %s" % name)
    return 0


def rollback():
    """Go back to the release before the one in use."""
    folder = os.path.join(store.LIB, "releases")
    now = os.path.basename(os.path.realpath(_current()))
    older = [n for n in sorted(os.listdir(folder)) if n < now] if os.path.isdir(folder) else []
    if not older:
        print("sisi rollback: there is no earlier release.")
        return 1
    _switch(os.path.join(folder, older[-1]))
    exe = os.path.join(_current(), "bin", "sisi")  # the copy now in use rebuilds the rulebook its own way
    if subprocess.run([exe, "rulebook"], capture_output=True).returncode:
        subprocess.run([exe, "install"], capture_output=True)
    print("now running release %s (was %s)" % (older[-1], now))
    return 0


def update(auto=False):
    """Fetch the newest sisi from where the release in use came from, and release it. No checkout needed.
    With auto=True (the detached background job): silent, locked, and it skips anything but a straight
    move forward along the remote's main branch."""
    if auto:
        return _auto_update()
    url = store.read(os.path.join(_current(), "SOURCE")).split("\n")[0].strip()
    if not url:
        print("sisi update: the release in use does not record where it came from. Run `sisi release` from a checkout that has a remote.")
        return 1
    with tempfile.TemporaryDirectory(prefix="sisi-update-") as tmp:
        src = os.path.join(tmp, "sisi")
        if subprocess.run(["git", "clone", "-q", "--depth", "1", url, src]).returncode:
            print("sisi update: could not fetch %s. Nothing was changed." % url)
            return 1
        return subprocess.run([sys.executable, os.path.join(src, "bin", "sisi"), "release"]).returncode


def _auto_update():
    """One background check: ls-remote, and only a known ancestor (or an unknown commit) moves forward through the
    usual tested release. One log line per run, nothing to any terminal; always exits 0."""
    with store.lock("auto-update", wait=False) as held:
        if not held:
            return 0
        old, new = _current_commit(), ""
        try:
            url = str(store.config().get("update_url") or "").strip()
            rc, out = store.git(["ls-remote", url, "refs/heads/main"], store.ROOT, timeout=60) if url else (1, "")
            new = out.split()[0] if rc == 0 and out.split() else ""
            if not re.fullmatch(SHA, new):
                return _auto_log("failed ls-remote" if url else "skipped no update_url", old, new)
            if old == new:
                return _auto_log("current", old, new)
            if old and not re.fullmatch(SHA, old):  # e.g. a "-dirty" developer release
                return _auto_log("skipped local commit is not an ancestor (unrecorded changes)", old, new)
            with tempfile.TemporaryDirectory(prefix="sisi-update-") as tmp:
                src = os.path.join(tmp, "sisi")
                if subprocess.run(["git", "clone", "-q", url, src], stdin=subprocess.DEVNULL, capture_output=True).returncode:
                    return _auto_log("failed fetch", old, new)
                head = store.git(["rev-parse", "HEAD"], src)[1].strip()
                new = head if re.fullmatch(SHA, head) else new
                if old and store.git(["merge-base", "--is-ancestor", old, new], src)[0] != 0:
                    return _auto_log("skipped local commit is not an ancestor of remote main", old, new)
                if subprocess.run([sys.executable, "-B", os.path.join(src, "bin", "sisi"), "release"], stdin=subprocess.DEVNULL, capture_output=True).returncode:
                    return _auto_log("failed tests, nothing switched", old, new)
            landed = _current_commit()
            if landed and landed != old:
                store.write(os.path.join(store.STATE, "auto-update-notice"), "%s %s\n" % (landed, old))
                return _auto_log("updated", old, landed)
            return _auto_log("failed release, nothing switched", old, new)
        except Exception as e:  # a background job never breaks or talks to a session
            return _auto_log("failed %r" % (e,), old, new)


def _wired(h, d):
    """Does the tool's hooks file hold every current sisi entry?"""
    hooks = _load(os.path.join(d, h["hooks"]["file"]))[2]
    have = {(event, SISI.search(x["command"]).group(1)) for event, groups in hooks.items() for g in groups
            if isinstance(g, dict) and isinstance(g.get("hooks"), list) for x in g["hooks"] if _ours(x)}
    return {(h["hooks"][sub], sub) for sub in SUBS} <= have


def _state(h, d):
    if not d:
        return "not installed"
    if not h.get("rules"):
        return "not covered"
    try:
        state = "rulebook " + _rulebook(h, d, _book(), "check")
        if h.get("hooks"):
            state += "; hooks " + ("wired" if _wired(h, d) else "MISSING (run `sisi install`)")
        return state if h.get("hooks") else state + "; rulebook only"
    except (OSError, ValueError, TypeError) as e:
        return "unreadable (%s)" % e


def doctor(cwd=None):
    book = store.read(_book())
    age = models.age_days()
    print("this copy:       %s" % store.ROOT)
    print("release in use:  %s" % (os.path.realpath(_current()) if os.path.lexists(_current()) else "none: run `sisi release`"))
    print("your store:      %s" % store.DATA)
    print("rulebook:        %d lines, %d characters" % (len(book.splitlines()), len(book)))
    proj_n = len(rules.scope_lines(rules.PROJECT, cwd, migrate=False))
    print("learned rules:   %d for all projects, %d for this one%s" % (len(rules.lines(rules.path(rules.USER))), proj_n, " (waiting to be moved from store)" if os.path.isfile(rules._legacy(cwd)) else ""))
    proj_n and print("project note:    %s" % rules.note(cwd, write=False))
    print("models table:    %s" % ("none yet" if age is None else "%d days old" % age))
    print("sisi on PATH:    %s" % (shutil.which("sisi") or "no: add ~/.local/bin to PATH (`sisi install` links it there)"))
    for h in _table():
        print("%-13s %s%s" % (h["name"] + ":", _state(h, _dir(h)), ". " + h.get("limits", "") if _dir(h) else ""))
    return 0
