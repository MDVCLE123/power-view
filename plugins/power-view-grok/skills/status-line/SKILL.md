---
name: status-line
description: Sets up power-view's status line in Grok, the live steps box above the shortcuts bar plus model, effort, context, branch and cost. Use when the user runs /status-line or asks to turn the power-view status line on or off.
user-invocable: true
disable-model-invocation: true
---

# Status line

A plugin can't set Grok's status line; only the user's own `~/.grok/config.toml` can. power-view keeps a launcher at `~/.grok/power-view/statusline` (written at each session start, so it follows plugin updates). The section that turns it on is:

```toml
[ui.status_line]
type = "command"
command = "~/.grok/power-view/statusline"
```

1. Check that `~/.grok/power-view/statusline` exists. If it doesn't, the plugin's hooks haven't run yet: tell the user to trust and enable power-view-grok (`/plugins`, or `grok plugin install … --trust`) and start a new session, then stop.
2. Read `~/.grok/config.toml`.
   - With no `[ui.status_line]` section, add the section above at the end of the file (create the file if there isn't one).
   - With one already there, show the user what it holds and the section above, and replace it only if they say to.
   - To turn it off when they ask, set `type = "disabled"` in that section.
3. Tell the user Grok reads this at startup, so it shows from their next launch. `grok inspect` lists any problem with the section.
