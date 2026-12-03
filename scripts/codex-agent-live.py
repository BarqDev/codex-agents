#!/usr/bin/env python3
"""Live progress for codex-agent runs.

  codex-agent-live.py fmt RUNDIR [--echo]   turn `codex exec --json` events (stdin) into readable steps
  codex-agent-live.py watch [NAME]          follow every active run live, one colored line per step
  codex-agent-live.py ps                    list recent runs with state and latest step
  codex-agent-live.py stop ID|NAME|all      stop running runs (by run id, name, or every one)
  codex-agent-live.py reap                  mark runs whose process is gone as stopped

Each run lives in ~/.claude/cache/codex-runs/<id>/ with meta.json, status.json, progress.log, last.txt.
"""
import json, os, re, signal, subprocess, sys, time

RUNS = os.path.expanduser("~/.claude/cache/codex-runs")
COLORS = [36, 33, 35, 32, 34, 91, 96, 93, 95, 92]


def load(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def one_line(text, limit=220):
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def unescape(line):
    """A logged message's line breaks back as lines ("\\n" in the log, "\\\\" for a backslash)."""
    return re.sub(r"\\(\\|n)", lambda m: "\n" if m.group(1) == "n" else "\\", line)


def unwrap_shell(cmd):
    # Codex runs commands as `/bin/zsh -lc "..."`; show just the inner command.
    m = re.match(r'^\S*/(?:ba|z)?sh -l?c (["\'])(.*)\1$', cmd or "", re.S)
    return m.group(2).replace('\\"', '"') if m else (cmd or "")


READ = {"cat", "head", "tail", "nl", "less", "more", "bat"}
SEARCH = {"rg", "grep", "egrep", "ag", "ack"}
LIST = {"ls", "find", "tree", "fd", "du"}
# Search options that take a value, so the pattern is the first word after them.
SEARCH_OPTS = {"-g", "--glob", "--iglob", "-t", "--type", "-T", "--type-not", "-A", "-B", "-C", "-m",
               "--max-count", "-f", "--file", "-M", "--max-columns", "--include", "--exclude"}


def short_path(path):
    if len(path) <= 40:
        return path
    parts = path.rstrip("/").split("/")
    return "…/" + "/".join(parts[-2:])


def some(paths):
    paths = [short_path(p) for p in paths]
    return ", ".join(paths[:3]) + (f" +{len(paths) - 3} more" if len(paths) > 3 else "")


def describe(cmd):
    """What a shell command does, as Codex CLI shows it: [("read"|"search"|"list", text)], or None
    when any part of it is not plain exploring (then it shows as "Ran")."""
    import shlex
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return None
    segments, cur, piped = [], [], False
    for t in tokens + [";"]:
        if t in ("&&", "||", ";", "|", "&", ";;", "\n"):
            # Only the first command of a pipeline says what is done (`rg x | head`).
            if cur and not piped:
                segments.append(cur)
            piped = t == "|"
            cur = []
        elif not piped:
            cur.append(t)
    out = []
    for argv in segments:
        while argv and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0]):
            argv = argv[1:]
        if not argv:
            continue
        prog, args = os.path.basename(argv[0]), argv[1:]
        if prog in ("cd", "true", "echo", "printf", "pwd"):
            continue
        if prog == "sed" and "-n" in args:
            rest = [a for a in args if a != "-n"]
            script = rest[0] if rest else ""
            spans = re.findall(r"(\d+)(?:,(\d+))?p", script)
            lines = ", ".join(f"{a}–{b}" if b else a for a, b in spans)
            files = [a for a in rest[1:] if not a.startswith("-")]
            if not files:
                return None
            out.append(("read", f"Read {some(files)}" + (f" · lines {lines}" if lines else "")))
        elif prog in READ:
            files = [a for a in args if not a.startswith("-") and not a.isdigit()]
            if not files:
                return None
            out.append(("read", f"Read {some(files)}"))
        elif prog == "wc":
            files = [a for a in args if not a.startswith("-")]
            out.append(("read", f"Counted lines in {some(files) if files else 'input'}"))
        elif prog == "rg" and "--files" in args:
            # `rg --files [paths]` lists files; it searches for nothing.
            paths = [a for a in args if not a.startswith("-")]
            out.append(("list", f"Listed files in {some(paths) if paths else 'the folder'}"))
        elif prog in SEARCH or (prog == "git" and args[:1] == ["grep"]):
            if prog == "git":
                args = args[1:]
            pattern, paths, i = None, [], 0
            while i < len(args):
                a = args[i]
                if a in ("-e", "--regexp") and i + 1 < len(args):
                    pattern = pattern or args[i + 1]
                    i += 2
                    continue
                if a in SEARCH_OPTS:
                    i += 2
                    continue
                if a.startswith("-"):
                    i += 1
                    continue
                if pattern is None:
                    pattern = a
                else:
                    paths.append(a)
                i += 1
            pat = one_line(pattern or "", 60).replace("`", "'")
            out.append(("search", f"Searched for `{pat}`" + (f" in {some(paths)}" if paths else "")))
        elif prog in LIST:
            paths = [a for a in args if not a.startswith("-")][:1] if prog == "find" else [a for a in args if not a.startswith("-")]
            out.append(("list", f"Listed {some(paths) if paths else 'the folder'}"))
        else:
            return None
    return out or None


ICONS = {"read": "📖", "search": "🔎", "list": "📂"}


def human(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)


def fmt(rundir, echo):
    """Turn `codex exec --json` events into readable steps, one per line in RUNDIR/progress.log:
    messages and reasoning first, commands as what they do (Read, Searched, Listed, Ran)."""
    out = open(os.path.join(rundir, "progress.log"), "a", buffering=1)
    started, explore = {}, {}

    def emit(line):
        out.write(f"{time.strftime('%H:%M:%S')} {line}\n")
        if echo:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()

    for raw in sys.stdin:
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        kind = ev.get("type", "")
        item = ev.get("item") or {}
        itype = item.get("type")
        iid = item.get("id")
        if kind == "item.started":
            started[iid] = time.time()
            if itype == "command_execution":
                cmd = unwrap_shell(item.get("command"))
                steps = describe(cmd)
                explore[iid] = steps is not None
                if steps:
                    for k, text in steps:
                        emit(f"{ICONS[k]} {text}")
                else:
                    emit(f"⚙ Ran `{one_line(cmd.replace(chr(10), ' ⏎ '), 160).replace('`', chr(39))}`")
            elif itype == "mcp_tool_call":
                emit(f"🔧 Used {item.get('server', '')}.{item.get('tool', '')}")
            elif itype == "web_search":
                emit(f"🌐 Searched the web for {one_line(item.get('query'), 120)}")
        elif kind == "item.completed":
            took = time.time() - started.pop(iid, time.time())
            if itype == "agent_message":
                # A message keeps its line breaks, written as "\\n" so it stays one log line;
                # the panel, the subagent view and watch turn them back into lines.
                text = (item.get("text") or "").strip()
                if len(text) > 2000:
                    text = text[:1999] + "…"
                emit(f"💬 {text.replace(chr(92), chr(92) * 2).replace(chr(10), chr(92) + 'n')}")
            elif itype == "reasoning":
                text = one_line(re.sub(r"\*\*", "", item.get("text") or ""), 200)
                if text:
                    emit(f"🧠 {text}")
            elif itype == "command_execution":
                rc = item.get("exit_code")
                lines = [l for l in (item.get("aggregated_output") or "").splitlines() if l.strip()]
                last = one_line(lines[-1], 120) if lines else ""
                if explore.pop(iid, False):
                    # Reading went fine: nothing to add. A search with no hits is not a failure.
                    if rc == 1 and not lines:
                        emit("  └ no matches")
                    elif rc not in (0, None):
                        emit(f"  └ ✗ {last or f'exit {rc}'}")
                elif rc == 0:
                    emit(f"  └ ✓ {len(lines)} lines of output · {took:.1f}s" if lines else f"  └ ✓ done · {took:.1f}s")
                else:
                    emit(f"  └ ✗ exit {rc} · {took:.1f}s" + (f" · {last}" if last else ""))
            elif itype == "file_change":
                verbs = {"add": "Added", "update": "Edited", "delete": "Deleted"}
                for c in item.get("changes") or []:
                    emit(f"✎ {verbs.get(c.get('kind', ''), 'Changed')} {short_path(c.get('path', ''))}")
            elif itype == "todo_list":
                todo = item.get("items") or []
                done = sum(1 for t in todo if t.get("completed"))
                nxt = next((t.get("text") for t in todo if not t.get("completed")), "")
                emit(f"☐ Plan {done}/{len(todo)} done" + (f" · next: {one_line(nxt, 100)}" if nxt else ""))
            elif itype == "mcp_tool_call":
                emit(f"  └ {'✗ failed' if item.get('error') else '✓ done'} · {took:.1f}s")
            elif itype == "error":
                emit(f"⚠ {one_line(item.get('message'))}")
        elif kind == "turn.completed":
            u = ev.get("usage") or {}
            emit(f"■ Done · {human(u.get('input_tokens', 0))} tokens in ({human(u.get('cached_input_tokens', 0))} cached), "
                 f"{human(u.get('output_tokens', 0))} out")
        elif kind in ("turn.failed", "error"):
            msg = (ev.get("error") or {}).get("message") if isinstance(ev.get("error"), dict) else ev.get("message")
            emit(f"⚠ {one_line(msg or json.dumps(ev))}")


def runs():
    try:
        names = sorted(os.listdir(RUNS))
    except OSError:
        return []
    return [os.path.join(RUNS, n) for n in names if os.path.isdir(os.path.join(RUNS, n))]


def elapsed(meta, status):
    end = status.get("ended") or time.time()
    s = int(end - meta.get("started", end))
    return f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"


def ps():
    rows = runs()[-20:]
    if not rows:
        print("no codex-agent runs yet")
        return
    for d in rows:
        meta, status = load(os.path.join(d, "meta.json"), {}), load(os.path.join(d, "status.json"), {})
        last = ""
        try:
            with open(os.path.join(d, "progress.log")) as f:
                last = (f.readlines() or [""])[-1].strip()
        except OSError:
            pass
        print(f"{status.get('state', '?'):8} {meta.get('name', '?'):24} {elapsed(meta, status):>7}  {one_line(last, 90)}")


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def mark_stopped(d, reason, ended=None):
    status = load(os.path.join(d, "status.json"), {})
    if status.get("state") != "running":
        return False
    tmp = os.path.join(d, "status.json.tmp")
    with open(tmp, "w") as f:
        json.dump({"state": "stopped", "rc": None, "reason": reason, "ended": ended or time.time()}, f)
    os.replace(tmp, os.path.join(d, "status.json"))
    with open(os.path.join(d, "progress.log"), "a") as f:
        f.write(f"{time.strftime('%H:%M:%S')} ■ Stopped · {reason}\n")
    return True


def descendants(pid):
    out = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout
    kids = {}
    for row in out.split("\n"):
        parts = row.split()
        if len(parts) == 2:
            kids.setdefault(int(parts[1]), []).append(int(parts[0]))
    found, todo = [], [int(pid)]
    while todo:
        for k in kids.get(todo.pop(), []):
            found.append(k)
            todo.append(k)
    return found


def reap():
    """A run whose wrapper process is gone (killed hard, machine slept and rebooted) is not running."""
    n = 0
    for d in runs():
        meta = load(os.path.join(d, "meta.json"))
        status = load(os.path.join(d, "status.json"), {})
        if not meta or status.get("state") != "running" or alive(meta.get("pid")):
            continue
        try:
            ended = os.path.getmtime(os.path.join(d, "progress.log"))
        except OSError:
            ended = None
        n += mark_stopped(d, "its process ended without a result", ended)
    return n


def stop(target):
    if not target:
        print("usage: codex-agent stop ID|NAME|all", file=sys.stderr)
        return 2
    hits = []
    for d in runs():
        meta = load(os.path.join(d, "meta.json"))
        status = load(os.path.join(d, "status.json"), {})
        if not meta or status.get("state") != "running":
            continue
        rid = os.path.basename(d)
        if target in ("all", rid, meta.get("name")) or rid.startswith(target):
            hits.append((d, meta))
    if not hits:
        print(f"no running Codex agent matches {target!r}", file=sys.stderr)
        return 1
    for d, meta in hits:
        open(os.path.join(d, "stopped"), "w").close()  # tells the wrapper it was stopped, not failed
        pid = meta.get("pid")
        if alive(pid):
            # The wrapper waits on its pipeline, so end Codex and the rest of the pipeline first.
            for p in reversed(descendants(pid)):
                try:
                    os.kill(p, signal.SIGTERM)
                except OSError:
                    pass
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass
            deadline = time.time() + 5
            while alive(pid) and time.time() < deadline:
                time.sleep(0.2)
            if alive(pid):
                for p in [int(pid)] + descendants(pid):
                    try:
                        os.kill(p, signal.SIGKILL)
                    except OSError:
                        pass
        note = "stopped by the user"
        if meta.get("model") == "chatgpt-app":
            note += " (the task may still finish in its ChatGPT app thread)"
        mark_stopped(d, note)
        print(f"stopped {meta.get('name')} ({os.path.basename(d)})")
    return 0


def watch(only):
    tracked = {}  # rundir -> [offset, color, announced_state]
    first = True
    print("Watching Codex agents (Ctrl-C to stop)…", flush=True)
    try:
        while True:
            for d in runs():
                meta = load(os.path.join(d, "meta.json"))
                if meta is None:
                    continue  # run dir created but meta.json not written yet
                status = load(os.path.join(d, "status.json"), {})
                name = meta.get("name", os.path.basename(d))
                if only and only not in name:
                    continue
                if d not in tracked:
                    # On startup, skip finished runs; afterwards every new run is shown.
                    if first and status.get("state") != "running":
                        tracked[d] = None
                        continue
                    color = COLORS[len(tracked) % len(COLORS)]
                    tracked[d] = [0, color, None]
                    where = meta.get("dir", "").replace(os.path.expanduser("~"), "~")
                    if len(where) > 60:
                        where = "…/" + "/".join(where.split("/")[-2:])
                    print(f"\033[1;{color}m▶ {name}\033[0m · {meta.get('model')} · {meta.get('effort')} · "
                          f"{meta.get('sandbox')} · {where}", flush=True)
                t = tracked[d]
                if t is None:
                    continue
                try:
                    with open(os.path.join(d, "progress.log")) as f:
                        f.seek(t[0])
                        chunk = f.read()
                        t[0] = f.tell()
                except OSError:
                    chunk = ""
                for line in chunk.splitlines():
                    for part in unescape(line).split("\n"):
                        print(f"\033[{t[1]}m{name:>18} │\033[0m {part}", flush=True)
                state = status.get("state")
                if state in ("done", "failed", "stopped") and t[2] != state:
                    t[2] = state
                    mark = ("\033[32m✓ done" if state == "done" else "\033[33m■ stopped" if state == "stopped"
                            else f"\033[31m✗ failed (exit {status.get('rc')})")
                    print(f"\033[1;{t[1]}m■ {name}\033[0m {mark}\033[0m in {elapsed(meta, status)}", flush=True)
            first = False
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fmt":
        fmt(sys.argv[2], "--echo" in sys.argv)
    elif cmd == "watch":
        watch(sys.argv[2] if len(sys.argv) > 2 else "")
    elif cmd == "ps":
        reap()
        ps()
    elif cmd == "stop":
        sys.exit(stop(sys.argv[2] if len(sys.argv) > 2 else ""))
    elif cmd == "kill-tree":
        for p in reversed(descendants(sys.argv[2])):
            if p == os.getpid():
                continue
            try:
                os.kill(p, signal.SIGTERM)
            except OSError:
                pass
    elif cmd == "mark-stopped":
        mark_stopped(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "stopped")
    elif cmd == "reap":
        n = reap()
        if n:
            print(f"marked {n} lost run(s) as stopped")
    else:
        print(__doc__)
        sys.exit(2)
