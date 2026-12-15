"""sisi's defaults in an agent tool's own TOML settings: added where the person set nothing, undone to the byte."""
import contextlib, copy, json, os, re, stat

from . import store

tomllib = None  # before Python 3.11
with contextlib.suppress(ImportError):
    import tomllib

LIMIT, EFFORT, OURS, MOST = 128, "model_reasoning_effort", " # added by sisi", 16 << 20
MADE = "# Made by sisi; removed with its defaults if nothing else is added.\n"
HEADER = re.compile(r"""^[ \t]*\[[ \t]*(["']?)agents\1[ \t]*\][ \t]*(?:#[^\r\n]*)?(?=\r?$)""", re.M)


def read_bytes(path):
    """The bytes of a bounded regular file, None if there is none; OSError for a link, ValueError for anything else."""
    if not os.path.lexists(path):
        return None
    with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode) or len(raw := f.read(MOST + 1)) > MOST:
            raise ValueError("%s is not a regular file of at most %d bytes" % (path, MOST))
        return raw


def _parse(text):
    try:
        return tomllib.loads(text)
    except RecursionError:
        raise ValueError("TOML nested too deeply") from None


def _advertised(d, conf, effort, unsure):
    """Use the selected profile, explicit model, or first visible model. Retain an existing default on a cache read failure."""
    profiles, name = conf.get("profiles", {}), conf.get("profile")
    if not isinstance(profiles, dict) or name is not None and not isinstance(name, str):
        return False
    profile = profiles.get(name) if name is not None else {}
    if not isinstance(profile, dict) or EFFORT in profile:
        return False
    model = profile.get("model", conf.get("model"))
    try:
        models = json.loads(read_bytes(os.path.join(d, "models_cache.json")) or b"")["models"]
        if model is None:
            m = min((m for m in models if m["visibility"] == "list"), key=lambda m: m["priority"], default=None)
        else:
            m = next((m for m in models if m["slug"] == model), None)
        return m is not None and effort in [e["effort"] for e in m["supported_reasoning_levels"]]
    except (OSError, ValueError, TypeError, LookupError, RecursionError):
        return unsure


def _change(text, key, value, spots):
    """`text` after the first (start, end, new) of `spots` that sets only `key` (None: removes it), else `text` as it was."""
    flat = lambda o: json.dumps({k: v for k, v in o.items() if (k, v) != ("agents", {})}, sort_keys=True, default=repr)  # nan == nan
    want = copy.deepcopy(_parse(text))
    at = want if key == EFFORT else want.setdefault("agents", {})
    if isinstance(at, dict):
        at.pop(key, None) if value is None else at.update({key: value})
        for start, end, new in spots:
            with contextlib.suppress(ValueError):
                if flat(_parse(out := text[:start] + new + text[end:])) == flat(want):
                    return out
    return text


def sync(d, spec, mode):
    """Add (or remove) the defaults of `spec` in `d`; what to print, or ''. ValueError or OSError: unsafe, untouched."""
    path, limit, effort, notes = os.path.join(d, spec["file"]), spec["limit"], spec["effort"], []
    if not tomllib:
        return path + ": left alone, reading it needs Python 3.11 or newer"
    rows = {limit: "%s = %d%s" % (limit, LIMIT, OURS), EFFORT: '%s = "%s"%s' % (EFFORT, effort, OURS)}
    with store.lock("agent-settings"):
        raw = read_bytes(path)
        new = text = (raw or b"").decode("utf-8").removeprefix(MADE)
        made = raw is None or raw.startswith(MADE.encode())
        for key, row in rows.items():  # ours come out first, so a second add, or a changed model, starts clean
            spots = re.finditer(r"\r?\n{0}\Z|^{0}(?:\r?\n|\Z)".format(r"(?:agents\.)?" + re.escape(row)), new, re.M)
            new = _change(new, key, None, [(*m.span(), "") for m in spots])
        conf = _parse(new)  # refuses a file that is not TOML, in either mode
        if mode == "add":
            nl, top, agents = "\r\n" if "\r\n" in new else "\n", re.match(r"(?:#:.*\n)*", new).end(), conf.get("agents", {})
            if EFFORT not in conf and _advertised(d, conf, effort, rows[EFFORT] in text):
                new = _change(new, EFFORT, effort, [(top, top, rows[EFFORT] + nl)])
            if not (isinstance(agents, dict) and {limit, spec["alias"]} & set(agents)):
                spots = [(m.end(), m.end(), nl + rows[limit]) for m in HEADER.finditer(new)]
                new = _change(new, limit, LIMIT, spots + [(top, top, "agents." + rows[limit] + nl)])
            notes = ["%s %s" % (k, "set" if row in new else "left alone (yours already, or not possible here)")
                     for k, row in rows.items() if row not in new or row not in text]
        if raw is not None and not os.lstat(path).st_mode & 0o200:
            raise OSError("it is read-only")
        if read_bytes(path) != raw:
            raise ValueError("%s changed while it was read" % path)
        if made and raw and not new:
            os.remove(path)
        elif (out := (MADE if made and mode == "add" else "") + new).encode("utf-8") != (raw or b""):
            store.write(path, out)
    return "%s: %s" % (path, "; ".join(notes)) if notes else ""
