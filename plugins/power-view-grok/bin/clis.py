"""The agent CLIs power-view can ask from Grok: how each runs headless in a
folder, how its output reads, and how to continue it in a terminal. Ported
from the Claude Code plugin's hooks/clis.ts, with Claude Code added (from
Grok, handing off to Claude is asking it) and Grok itself left out.
"""
import json
import os
import shutil

MODE_HINTS = {"plan": "read-only, proposes a plan", "ask": "read-only, answers questions", "agent": "can edit files"}


def _with(flag, value):
    value = (value or "").strip()
    return [] if value == "" else [flag, value]


def _cursor_argv(path, prompt, mode, model, cwd, session_id):
    return [path, "-p", "--output-format", "stream-json", "--trust", "--workspace", cwd,
            *([] if mode == "agent" else ["--mode", mode]), *_with("--model", model),
            *(["--resume", session_id] if session_id else []), prompt]


def _claude_argv(path, prompt, mode, model, cwd, session_id):
    return [path, "-p", "--output-format", "json",
            "--permission-mode", "acceptEdits" if mode == "agent" else "plan",
            *_with("--model", model), *(["--resume", session_id] if session_id else []), prompt]


CLI_SPECS = [
    {"id": "claude", "name": "Claude Code", "bin": "claude", "modes": ["plan", "agent"], "format": "claude-json", "canResume": True,
     "argv": _claude_argv,
     "interactive": lambda path, sid: [path, "--resume", sid] if sid else [path]},
    {"id": "cursor", "name": "Cursor Agent", "bin": "cursor-agent", "modes": ["plan", "ask", "agent"], "format": "cursor-json", "canResume": True,
     "argv": _cursor_argv,
     "interactive": lambda path, sid: [path, "--resume", sid] if sid else [path]},
    {"id": "codex", "name": "Codex", "bin": "codex", "modes": ["plan", "agent"], "format": "text", "canResume": False,
     "argv": lambda path, prompt, mode, model, cwd, sid: [path, "exec", "--skip-git-repo-check", "-C", cwd,
                                                          *(["--full-auto"] if mode == "agent" else ["-s", "read-only"]), *_with("-m", model), prompt],
     "interactive": lambda path, sid: [path]},
    {"id": "gemini", "name": "Gemini CLI", "bin": "gemini", "modes": ["plan", "agent"], "format": "text", "canResume": False,
     "argv": lambda path, prompt, mode, model, cwd, sid: [path, *(["--approval-mode", "auto_edit"] if mode == "agent" else []), *_with("-m", model), "-p", prompt],
     "interactive": lambda path, sid: [path]},
    {"id": "aider", "name": "Aider", "bin": "aider", "modes": ["ask", "agent"], "format": "text", "canResume": False,
     "argv": lambda path, prompt, mode, model, cwd, sid: [path, "--message", prompt, "--yes-always", "--no-pretty", "--no-stream",
                                                          *([] if mode == "agent" else ["--chat-mode", "ask"]), *_with("--model", model)],
     "interactive": lambda path, sid: [path]},
    {"id": "opencode", "name": "OpenCode", "bin": "opencode", "modes": ["agent"], "format": "text", "canResume": False,
     "argv": lambda path, prompt, mode, model, cwd, sid: [path, "run", *_with("-m", model), prompt],
     "interactive": lambda path, sid: [path]},
    {"id": "amp", "name": "Amp", "bin": "amp", "modes": ["agent"], "format": "text", "canResume": False,
     "argv": lambda path, prompt, mode, model, cwd, sid: [path, "-x", prompt],
     "interactive": lambda path, sid: [path]},
    {"id": "goose", "name": "Goose", "bin": "goose", "modes": ["agent"], "format": "text", "canResume": False,
     "argv": lambda path, prompt, mode, model, cwd, sid: [path, "run", "-t", prompt],
     "interactive": lambda path, sid: [path, "session"]},
    {"id": "qwen", "name": "Qwen Code", "bin": "qwen", "modes": ["agent"], "format": "text", "canResume": False,
     "argv": lambda path, prompt, mode, model, cwd, sid: [path, *_with("-m", model), "-p", prompt],
     "interactive": lambda path, sid: [path]},
]

# Where CLIs install themselves outside a login shell's PATH
EXTRA_DIRS = ["~/.local/bin", "~/.cursor/bin", "~/.npm-global/bin", "~/.bun/bin", "~/.cargo/bin", "/opt/homebrew/bin", "/usr/local/bin"]


def safe_prompt(prompt):
    """The prompt goes last in argv; one starting with a dash (a Markdown bullet, say)
    would read as a flag, so it gets a leading space."""
    return " " + prompt if prompt.startswith("-") else prompt


def safe_value(value):
    """A model or session id the CLI takes as a flag's value: no dashes up front, no spaces."""
    value = (value or "").strip()
    return value if value and not value.startswith("-") and not any(c.isspace() for c in value) else ""


def build_argv(s, path, prompt, mode, model, cwd, session_id):
    return s["argv"](path, safe_prompt(prompt), mode, safe_value(model), cwd, safe_value(session_id) or None)


def spec(cli_id):
    return next((s for s in CLI_SPECS if s["id"] == cli_id or s["name"].lower() == str(cli_id).lower() or s["bin"] == cli_id), None)


def find(bin_name, which=shutil.which):
    found = which(bin_name)
    if found:
        return found
    for d in EXTRA_DIRS:
        p = os.path.join(os.path.expanduser(d), bin_name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def available(which=shutil.which):
    out = []
    for s in CLI_SPECS:
        path = find(s["bin"], which)
        if path:
            out.append({"id": s["id"], "name": s["name"], "path": path, "modes": s["modes"], "canResume": s["canResume"]})
    return out


def _base(path):
    return path.split("/")[-1] if isinstance(path, str) else ""


def describe_cursor_tool(key, args):
    name = key[: -len("ToolCall")] if key.endswith("ToolCall") else key
    if name == "read":
        return f"Read {_base(args.get('path'))}"
    if name == "glob":
        return f"Search for {args.get('globPattern', '')}"
    if name == "grep":
        return f"Search for {args.get('pattern', '')}"
    if name in ("edit", "write"):
        return f"Edit {_base(args.get('path'))}"
    if name == "delete":
        return f"Delete {_base(args.get('path'))}"
    if name == "ls":
        return f"List {_base(args.get('path')) or 'folder'}"
    if name == "shell":
        return f"Run {str(args.get('command', '')).split(chr(10))[0]}"
    return name[:1].upper() + name[1:]


def parse_cursor_line(line):
    """One line of Cursor's --output-format stream-json."""
    try:
        ev = json.loads(line)
    except ValueError:
        return None
    if not isinstance(ev, dict):
        return None
    t = ev.get("type")
    if t == "system":
        return {"sessionId": ev.get("session_id"), "model": ev.get("model")}
    if t == "assistant":
        content = (ev.get("message") or {}).get("content")
        content = content if isinstance(content, list) else []
        text = "".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str))
        return {"text": text} if text else None
    if t == "tool_call":
        call = ev.get("tool_call") or {}
        key = next((k for k in call if k.endswith("ToolCall")), None)
        if key is None:
            return None
        return {"tool": describe_cursor_tool(key, (call.get(key) or {}).get("args") or {}), "isToolDone": ev.get("subtype") == "completed"}
    if t == "result":
        u = ev.get("usage") or {}
        tokens = sum(n for n in (u.get("inputTokens"), u.get("outputTokens"), u.get("cacheReadTokens"), u.get("cacheWriteTokens")) if isinstance(n, (int, float)))
        return {"isDone": True, "isError": ev.get("is_error") is True or ev.get("subtype") != "success", "tokens": tokens}
    return None


def parse_output(fmt, stdout):
    """A finished run's output → {reply, tools, sessionId, isError, tokens}."""
    result = {"reply": "", "tools": [], "sessionId": None, "isError": False, "tokens": 0}
    if fmt == "cursor-json":
        texts = []
        for line in stdout.splitlines():
            ev = parse_cursor_line(line)
            if not ev:
                continue
            if ev.get("sessionId"):
                result["sessionId"] = ev["sessionId"]
            if ev.get("text"):
                texts.append(ev["text"])
            if ev.get("tool") and ev.get("isToolDone"):
                result["tools"].append(ev["tool"])
            if ev.get("isDone"):
                result["isError"] = ev.get("isError", False)
                result["tokens"] = ev.get("tokens", 0)
        result["reply"] = "".join(texts).strip()
        return result
    if fmt == "claude-json":
        try:
            ev = json.loads(stdout.strip().splitlines()[-1] if stdout.strip() else "{}")
        except ValueError:
            ev = None
        if isinstance(ev, dict):
            result["reply"] = str(ev.get("result") or "").strip()
            result["sessionId"] = ev.get("session_id")
            result["isError"] = ev.get("is_error") is True
            u = ev.get("usage") or {}
            result["tokens"] = sum(n for n in (u.get("input_tokens"), u.get("output_tokens"), u.get("cache_read_input_tokens"), u.get("cache_creation_input_tokens")) if isinstance(n, (int, float)))
            return result
    result["reply"] = stdout.strip()
    return result


def shell_line(cwd, argv):
    q = lambda s: "'" + str(s).replace("'", "'\\''") + "'"  # noqa: E731
    return f"cd {q(cwd)} && " + " ".join(q(a) for a in argv)
