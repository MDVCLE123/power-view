"""Shared logic for power-view on Grok Build: the steps run kept per session,
labels for tool calls, and the steps box drawn as text.

The hooks (pv-hook) write a session's run, the status line (pv-statusline)
draws it, and the MCP server (pv-mcp) draws it as its `steps` tool's result.
Ported from the Claude Code plugin's hooks/register.tsx and hooks/format.ts.
"""
import json
import os
import re
import tempfile
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

STATUSES = ("pending", "in_progress", "completed", "blocked")

# Bookkeeping tools, never shown as auto steps (Grok's wire names and the steps tool)
QUIET_TOOLS = {
    "todo_write", "todowrite", "search_tool", "tool_search", "use_tool", "skill",
    "update_goal", "enter_plan_mode", "exit_plan_mode", "send_feedback",
}
# Auto steps shown at once; earlier ones fold into one line
AUTO_ROWS = 6

SPINNER = ["✳", "✶", "✻", "✽", "✻", "✶"]
CELL = "▉"

COLORS = {
    "border": "#e8799b",
    "title": ["#f4a261", "#ef6f8f", "#c77dff", "#7aa2f7"],
    "overall": ["#f0965a", "#e8607f"],
    "done": ["#3fa34d", "#86d993"],
    "working": ["#b4545e", "#f27a9b"],
    "track": "#2b3047",
    "check": "#86d993",
    "dot": "#c77dff",
    "working_text": "#f27a9b",
    "blocked": "#ef5f5f",
}


# ── Where runs live ──────────────────────────────────────────────────

def state_dir():
    return os.environ.get("POWER_VIEW_GROK_STATE") or os.path.join(os.path.expanduser("~"), ".grok", "power-view")


def run_path(session_id):
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(session_id or "unknown"))[:128] or "unknown"
    return os.path.join(state_dir(), "runs", safe + ".json")


def load_run(session_id):
    try:
        with open(run_path(session_id), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def save_run(session_id, run):
    path = run_path(session_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".run-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(run, f)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class SessionLock:
    """Hooks for parallel tool calls run at once; one writer per session at a time."""

    def __init__(self, session_id):
        self.path = run_path(session_id) + ".lock"
        self.f = None

    def __enter__(self):
        if fcntl is None:
            return self
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        if self.f is not None:
            fcntl.flock(self.f, fcntl.LOCK_UN)
            self.f.close()
        return False


def prune_runs(max_age_days=7, now=None):
    """Runs of sessions untouched for a week go."""
    folder = os.path.join(state_dir(), "runs")
    cutoff = (now if now is not None else time.time()) - max_age_days * 86400
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    removed = 0
    for name in names:
        # A run's file changes at every save; its lock goes with it, never on its own age
        if not name.endswith(".json"):
            continue
        p = os.path.join(folder, name)
        try:
            if os.path.getmtime(p) < cutoff:
                os.unlink(p)
                removed += 1
                try:
                    os.unlink(p + ".lock")
                except OSError:
                    pass
        except OSError:
            pass
    return removed


# ── Text helpers (hooks/format.ts) ───────────────────────────────────

def first_line(text):
    lines = str(text or "").strip().split("\n")
    return re.sub(r"\s+", " ", lines[0] if lines else "")


def basename(path):
    if not isinstance(path, str):
        return ""
    return path.rstrip("/").split("/")[-1] or path


def format_elapsed(ms):
    s = max(0, int(ms // 1000))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s // 3600}h {(s // 60) % 60:02d}m"


def truncate(text, width):
    text = str(text)
    if width <= 0:
        return ""
    return text if len(text) <= width else text[: max(0, width - 1)] + "…"


def _first(d, *keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v
    return None


def describe_call(tool, args):
    """A short label for one of Grok's tool calls."""
    tool = str(tool or "")
    args = args if isinstance(args, dict) else {}
    description = _first(args, "description")
    if description:
        return first_line(description)
    t = tool.lower()
    path = _first(args, "file_path", "path", "target_file", "filePath", "notebook_path")
    if t in ("read_file", "read", "view", "cat"):
        return f"Read {basename(path)}".strip()
    if t in ("search_replace", "edit", "multiedit", "hashline_edit", "str_replace", "apply_patch"):
        return f"Edit {basename(path)}".strip() if path else "Edit files"
    if t in ("write", "write_file", "create_file"):
        return f"Write {basename(path)}".strip()
    if t in ("run_terminal_command", "run_terminal_cmd", "bash", "shell", "exec_command"):
        cmd = _first(args, "command", "cmd")
        return f"Run {truncate(first_line(cmd), 50)}" if cmd else "Run a command"
    if t in ("grep", "glob", "search", "codebase_search", "file_search"):
        pattern = _first(args, "pattern", "query", "glob")
        return f"Search for {pattern}" if pattern else "Search files"
    if t in ("list_dir", "ls"):
        d = _first(args, "target_directory", "path")
        return f"List {basename(d) or 'folder'}"
    if t == "web_search":
        q = _first(args, "query")
        return f"Search the web for {q}" if q else "Search the web"
    if t == "web_fetch":
        return "Read a web page"
    if t in ("spawn_subagent", "task"):
        return "Start a helper agent"
    if t == "ask_user_question":
        return "Ask you a question"
    if "__" in tool:
        parts = tool.split("__")
        server, name = (parts[-2], parts[-1]) if len(parts) >= 2 else ("", tool)
        server = re.sub(r"^(mcp|plugin)[-_]", "", server).replace("_", " ").replace("-", " ")
        q = _first(args, "query")
        return f"{server} {name.replace('_', ' ')}{': ' + q if q else ''}".strip()
    return f"Run {tool}" if tool else "Work"


def is_steps_tool(tool):
    """The plugin's own steps tool, whatever prefix Grok gives its server."""
    t = str(tool or "").lower()
    return bool(re.search(r"power[-_]?view.*steps$", t)) or t == "steps"


def is_todo_tool(tool):
    return str(tool or "").lower() in ("todo_write", "todowrite")


def is_quiet(tool):
    t = str(tool or "").lower()
    return t in QUIET_TOOLS or is_steps_tool(t)


# ── The run (hooks/register.tsx setSteps / addAutoStep) ─────────────

def to_status(value):
    return value if value in ("in_progress", "completed", "blocked") else "pending"


def new_run(title, now_ms):
    return {"title": title or "Working", "steps": [], "startedAt": now_ms, "endedAt": None, "isAuto": True, "todos": {}, "todoOrder": []}


def set_steps(run, items, title, now_ms):
    """Merges a new full list into the run, keeping each step's timings."""
    run = dict(run or new_run("", now_ms))
    previous = run.get("steps") or []
    texts = {item["text"] for item in items}
    steps = []
    for i, item in enumerate(items):
        old = next((p for p in previous if p.get("text") == item["text"]), None)
        # A reworded step keeps the timings of the step in its place, unless that step is still in the list
        if old is None and i < len(previous) and previous[i].get("text") not in texts:
            old = previous[i]
        step = {"text": item["text"], "status": item["status"]}
        started = (old or {}).get("startedAt")
        if started is None and item["status"] != "pending":
            started = now_ms
        if started is not None:
            step["startedAt"] = started
        if item["status"] == "completed":
            step["endedAt"] = (old or {}).get("endedAt") or now_ms
        steps.append(step)
    run["steps"] = steps
    if isinstance(title, str) and title.strip():
        run["title"] = title.strip()
    run["title"] = run.get("title") or "Working"
    run["endedAt"] = None
    run["isAuto"] = False
    return run


def add_auto_step(run, text, now_ms):
    """Shows a tool call as the working step, finishing the one before it."""
    if run is None or not run.get("isAuto") or run.get("endedAt") is not None:
        return run
    steps = list(run.get("steps") or [])
    if steps and steps[-1].get("text") == text and steps[-1].get("status") == "in_progress":
        return run
    steps = [dict(s, status="completed", endedAt=now_ms) if s.get("status") == "in_progress" else s for s in steps]
    steps.append({"text": text, "status": "in_progress", "startedAt": now_ms})
    return dict(run, steps=steps)


def parse_steps_input(args):
    """The steps tool's input → (title, [{text, status}])."""
    args = args if isinstance(args, dict) else {}
    out = []
    for s in args.get("steps") if isinstance(args.get("steps"), list) else []:
        if isinstance(s, str):
            text, status = s, "pending"
        elif isinstance(s, dict):
            text = s.get("text") or s.get("content") or s.get("title") or ""
            status = s.get("status")
        else:
            continue
        text = first_line(text)
        if text:
            out.append({"text": text, "status": to_status(status)})
    title = args.get("title") if isinstance(args.get("title"), str) else None
    return title, out


def apply_todos(run, args, now_ms):
    """Grok's own todo_write ({merge, todos: [{id, content, status}]}) feeds the box too."""
    run = dict(run or new_run("", now_ms))
    args = args if isinstance(args, dict) else {}
    todos = dict(run.get("todos") or {})
    order = list(run.get("todoOrder") or [])
    if not args.get("merge"):
        todos, order = {}, []
    for t in args.get("todos") if isinstance(args.get("todos"), list) else []:
        if not isinstance(t, dict):
            continue
        tid = str(t.get("id") or t.get("content") or len(order))
        cur = dict(todos.get(tid) or {"content": "", "status": "pending"})
        if isinstance(t.get("content"), str) and t["content"].strip():
            cur["content"] = t["content"]
        if t.get("status"):
            cur["status"] = t["status"]
        todos[tid] = cur
        if tid not in order:
            order.append(tid)
    run["todos"], run["todoOrder"], run["source"] = todos, order, "todo"
    items = []
    for tid in order:
        t = todos.get(tid) or {}
        if t.get("status") == "cancelled" or not t.get("content"):
            continue
        items.append({"text": first_line(t["content"]), "status": to_status(t.get("status"))})
    run = set_steps(run, items, None, now_ms)
    run["source"] = "todo"
    return run


def end_run(run, now_ms):
    """The turn ended: auto steps finish, the clock stops."""
    if run is None:
        return None
    run = dict(run)
    if run.get("isAuto"):
        run["steps"] = [dict(s, status="completed", endedAt=now_ms) if s.get("status") == "in_progress" else s for s in run.get("steps") or []]
    if run.get("endedAt") is None:
        run["endedAt"] = now_ms
    return run


# ── Drawing ──────────────────────────────────────────────────────────

def _hex(color):
    n = int(color[1:], 16)
    return (n >> 16) & 255, (n >> 8) & 255, n & 255


def gradient(stops, t):
    if len(stops) < 2:
        return stops[0] if stops else COLORS["track"]
    x = min(1.0, max(0.0, t)) * (len(stops) - 1)
    i = min(len(stops) - 2, int(x))
    a, b = _hex(stops[i]), _hex(stops[i + 1])
    f = x - i
    return "#" + "".join(f"{round(a[k] + (b[k] - a[k]) * f):02x}" for k in range(3))


def fg(color):
    r, g, b = _hex(color)
    return f"\033[38;2;{r};{g};{b}m"


RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"


def summarize(run, now_ms):
    """The numbers the box shows."""
    steps = run.get("steps") or []
    total = len(steps)
    done = sum(1 for s in steps if s.get("status") == "completed")
    active = next((i for i, s in enumerate(steps) if s.get("status") in ("in_progress", "blocked")), -1)
    step_number = active + 1 if active >= 0 else min(total, done + 1)
    finished = run.get("endedAt") is not None or (total > 0 and done == total)
    is_auto = bool(run.get("isAuto"))
    percent = None if total == 0 or (is_auto and not finished) else round(done / total * 100)
    started = run.get("startedAt")
    started = now_ms if started is None else started
    at = run.get("endedAt") if run.get("endedAt") is not None else max(now_ms, started)
    if total == 0:
        label = "Done" if finished else "Planning…"
    elif is_auto:
        label = f"{total} steps" if finished else f"Step {step_number}"
    else:
        label = f"Step {step_number} of {total}"
    return {
        "total": total, "done": done, "active": active, "finished": finished, "percent": percent,
        "label": label, "elapsed": format_elapsed(at - started),
    }


def _bar(width, filled, stops, color, chunks=6):
    """A bar of `width` cells, `filled` lit along the gradient. The colour changes
    in at most `chunks` steps, since Grok counts the escapes in its 1024 per line."""
    if not color:
        return "█" * filled + "░" * (width - filled)
    out = []
    size = max(1, -(-filled // chunks)) if filled else 1
    for start in range(0, filled, size):
        n = min(size, filled - start)
        mid = (start + n / 2) / max(1, width - 1)
        out.append(fg(gradient(stops, mid)) + CELL * n)
    if width > filled:
        out.append(fg(COLORS["track"]) + CELL * (width - filled))
    return "".join(out) + RESET


ANSI = re.compile(r"\033\[[0-9;]*m")
LINE_LIMIT = 1000


def fit(line):
    """Grok cuts a row at 1024 characters, escapes included: past the limit, drop the colour."""
    if len(line) <= LINE_LIMIT:
        return line
    return truncate(ANSI.sub("", line), LINE_LIMIT)


def _visible_rows(run, max_rows):
    """The steps worth showing in `max_rows`: around the active one, the rest folded."""
    steps = run.get("steps") or []
    if len(steps) <= max_rows:
        return 0, steps, 0
    s = summarize(run, 0)
    focus = s["active"] if s["active"] >= 0 else min(len(steps) - 1, s["done"])
    start = max(0, min(focus - 1, len(steps) - max_rows))
    return start, steps[start:start + max_rows], len(steps) - start - max_rows


def step_row(step, is_next, width, color, now_ms):
    status = step.get("status")
    if status == "completed":
        mark, label = ("✓", "Done")
        mc, lc = COLORS["check"], None
    elif status == "in_progress":
        secs = (now_ms - (step.get("startedAt") or now_ms)) / 1000
        mark, label = ("●", f"Working {format_elapsed(secs * 1000)}" if secs >= 1 else "Working")
        mc, lc = COLORS["dot"], COLORS["working_text"]
    elif status == "blocked":
        mark, label = ("✗", "Blocked")
        mc, lc = COLORS["blocked"], COLORS["blocked"]
    else:
        mark, label = ("○", "Next" if is_next else "Up next")
        mc, lc = None, None
    text = truncate(step.get("text", ""), max(8, width - len(label) - 6))
    if not color:
        return f"  {mark} {text}  {label}"
    m = fg(mc) + mark + RESET if mc else DIM + mark + RESET
    t = (BOLD + text + RESET) if status in ("in_progress", "blocked") else (DIM + text + RESET if status == "pending" else text)
    lab = (BOLD + fg(lc) + label + RESET) if lc else (DIM + label + RESET if status == "pending" else label)
    return fit(f"  {m} {t}  {lab}")


def render_header(run, now_ms, width, color=True):
    s = summarize(run, now_ms)
    icon = "✓" if s["finished"] else SPINNER[int(now_ms // 1000) % len(SPINNER)]
    right = f"{s['percent']}%" if s["percent"] is not None else ""
    bar_w = max(6, min(24, width // 4))
    fixed = len(s["label"]) + bar_w + len(right) + len(s["elapsed"]) + 12
    title = truncate(run.get("title") or "Working", max(10, width - fixed))
    if s["total"] > 0 and s["percent"] is not None:
        bar = _bar(bar_w, round(s["done"] / s["total"] * bar_w), COLORS["overall"], color)
    else:
        lit = (int(now_ms // 1000) * 3) % (bar_w + 4)
        filled = 0 if s["finished"] and s["total"] == 0 else min(bar_w, lit)
        bar = _bar(bar_w, filled, COLORS["overall"], color)
    if not color:
        return f"{icon} {title} · {s['label']} {bar} {right} · {s['elapsed']}".replace("  ", " ").rstrip()
    words = title.split(" ")
    # Coloured word by word along the gradient, in up to 8 bands
    bands = min(8, len(words))
    parts, last_band = [], None
    for i, w in enumerate(words):
        band = i * bands // len(words)
        if band != last_band:
            w = fg(gradient(COLORS["title"], band / max(1, bands - 1))) + w
            last_band = band
        parts.append(w)
    colored = " ".join(parts)
    ic = fg(COLORS["check"] if s["finished"] else COLORS["title"][0]) + icon
    pct = f" {BOLD}{fg(COLORS['working_text'])}{right}{RESET}" if right else ""
    return fit(f"{BOLD}{ic} {colored}{RESET} {DIM}·{RESET} {s['label']} {bar}{pct} {DIM}· {s['elapsed']}{RESET}")


def render_status(run, now_ms, width=80, max_step_rows=3, color=True):
    """The status line's steps rows: a header, then the steps around the active one."""
    if not run:
        return []
    lines = [render_header(run, now_ms, width, color)]
    if run.get("endedAt") is not None:
        return lines
    start, rows, after = _visible_rows(run, max_step_rows)
    steps = run.get("steps") or []
    first_pending = next((i for i, st in enumerate(steps) if st.get("status") == "pending"), -1)
    for k, step in enumerate(rows):
        lines.append(step_row(step, start + k == first_pending, width, color, now_ms))
    if start > 0 and lines[1:]:
        lines[1] = lines[1] + (f"  {DIM}({start} earlier done){RESET}" if color else f"  ({start} earlier done)")
    if after > 0 and len(lines) > 1:
        lines[-1] = lines[-1] + (f"  {DIM}+{after} more{RESET}" if color else f"  +{after} more")
    return [fit(line) for line in lines]


def render_box(run, now_ms, width=72):
    """The whole box as plain text, for the steps tool's result."""
    s = summarize(run, now_ms)
    inner = max(30, width - 4)
    head = f"{'✓' if s['finished'] else '●'} {truncate(run.get('title') or 'Working', inner - len(s['elapsed']) - 3)}"
    head = head + " " * max(1, inner - len(head) - len(s["elapsed"])) + s["elapsed"]
    pct = f"{s['percent']}%" if s["percent"] is not None else ""
    bar_w = max(4, inner - len(s["label"]) - len(pct) - 3)
    filled = round(s["done"] / s["total"] * bar_w) if s["total"] else 0
    second = f"{s['label']} {'█' * filled}{'░' * (bar_w - filled)} {pct}".rstrip()
    steps = run.get("steps") or []
    first_pending = next((i for i, st in enumerate(steps) if st.get("status") == "pending"), -1)
    rows = [step_row(st, i == first_pending, inner, False, now_ms).strip() for i, st in enumerate(steps)]
    body = [head, second] + rows
    top = "╭" + "─" * (inner + 2) + "╮"
    bottom = "╰" + "─" * (inner + 2) + "╯"
    return "\n".join([top] + [f"│ {truncate(r, inner).ljust(inner)} │" for r in body] + [bottom])
