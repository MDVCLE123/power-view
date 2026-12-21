"""Recent Claude Code conversations, read from ~/.claude/projects, for the
claude_sessions tool. Ported from the Claude Code plugin's hooks/sessions.ts
(its RECENT_SCRIPT, gist, shortDir and ago). Lines are read as text and only
the few needed are parsed, since transcripts run to megabytes. A transcript
Claude never answered has nothing to pick up, so it is left out.
"""
import json
import os
import re

CWD = re.compile(r'"cwd":"((?:[^"\\]|\\.)*)"')


def _user_text(line):
    if '"tool_use_id"' in line or '"isMeta":true' in line or len(line) > 50000:
        return None
    try:
        c = json.loads(line).get("message", {}).get("content")
    except (ValueError, AttributeError):
        return None
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    c = (c or "").strip() if isinstance(c, str) else ""
    return None if not c or c.startswith("<") else c


def gist(reply):
    """A reply's first line that says something: no headings, rules or box drawing."""
    for raw in str(reply or "").split("\n"):
        line = re.sub(r"\s+", " ", re.sub(r"[`*_#>|┌┐└┘├┤│─━═✅✓]", " ", raw)).strip()
        if len(line.split(" ")) >= 4:
            return line[:200]
    return ""


def short_dir(cwd, home):
    return "~" + cwd[len(home):] if home and cwd and cwd.startswith(home) else (cwd or "")


def ago(ms, now_ms):
    s = max(0, round((now_ms - ms) / 1000))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{round(s / 60)}m"
    if s < 86400:
        return f"{round(s / 3600)}h"
    return f"{round(s / 86400)}d"


def recent(home, n=10):
    root = os.path.join(home, ".claude", "projects")
    files = []
    try:
        folders = os.listdir(root) if os.path.isdir(root) else []
    except OSError:
        folders = []
    for d in folders:
        if d.startswith("-private-") or "tmp-claude" in d:
            continue
        folder = os.path.join(root, d)
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for f in names:
            if not f.endswith(".jsonl"):
                continue
            p = os.path.join(folder, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            if st.st_size > 0:
                files.append((st.st_mtime, p))
    files.sort(reverse=True)
    out = []
    for mtime, p in files[: n * 3]:
        titles, cwd, first, last, reply, replies = {}, None, None, None, "", 0
        try:
            with open(p, errors="replace") as fh:
                for line in fh:
                    head = line[:40]
                    if '"custom-title"' in head or '"ai-title"' in head or '"agent-name"' in head or '"last-prompt"' in head:
                        try:
                            d = json.loads(line)
                        except ValueError:
                            continue
                        v = d.get("customTitle") or d.get("aiTitle") or d.get("agentName") or d.get("lastPrompt")
                        if v:
                            titles[d.get("type")] = v
                    elif '"isSidechain":true' in line:
                        continue
                    elif '"type":"assistant"' in line:
                        replies += 1
                        if '"type":"text"' in line and len(line) < 200000:
                            try:
                                c = json.loads(line).get("message", {}).get("content")
                            except ValueError:
                                c = None
                            if isinstance(c, list):
                                t = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text").strip()
                                if t:
                                    reply = t[:600]
                    elif '"type":"user"' in line:
                        if cwd is None:
                            m = CWD.search(line)
                            if m:
                                try:
                                    cwd = json.loads('"' + m.group(1) + '"')
                                except ValueError:
                                    cwd = None
                        text = _user_text(line)
                        if text:
                            first = first or text
                            last = text
        except OSError:
            continue
        if replies == 0:
            continue
        sid = os.path.basename(p)[:-6]
        last = titles.get("last-prompt") or last or ""
        name = titles.get("custom-title") or titles.get("agent-name") or titles.get("ai-title") or (first or last).split("\n")[0][:60]
        out.append({"sessionId": sid, "cwd": cwd, "name": name or sid[:8], "lastPrompt": " ".join(last.split())[:200],
                    "lastReply": gist(reply), "updatedAt": int(mtime * 1000)})
        if len(out) >= n:
            break
    return out
