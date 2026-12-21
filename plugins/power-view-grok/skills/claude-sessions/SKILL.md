---
name: claude-sessions
description: Lists recent Claude Code conversations on this device, with each one's title, folder, last prompt and when, and the command to resume it in a terminal. Use when the user asks what they were doing in Claude Code, or to find or resume a Claude conversation.
argument-hint: "[how many]"
user-invocable: true
---

# Claude sessions

Call the power-view `claude_sessions` tool (pass `count` if the user gave a number, otherwise leave it out) and show the list as it comes back: name, folder, how long ago, and the last prompt.

If the user picks one, give them its resume command in a code block for them to run in a terminal. Don't run it yourself: it opens an interactive Claude Code session.

For Grok's own sessions, point them to `/dashboard` (`Ctrl+\`) and `/resume` (`Ctrl+R`), which Grok has built in.
