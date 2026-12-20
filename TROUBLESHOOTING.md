# Troubleshooting Backdrops: instructions for the AI agent

Install steps are in [INSTALL.md](INSTALL.md). Come here when something looks wrong.
The sections up to "Editors and terminals" are about the Claude Code plugin.

## First, always do these (they fix most problems)

1. **Get the latest version**, then confirm it with `claude plugin list` (compare with `.claude-plugin/plugin.json` in this repo):
   ```bash
   claude plugin marketplace update backdrops
   claude plugin update backdrops@backdrops
   ```
   The app runs a saved copy of the plugin, not the repo, so changes don't arrive until you update.
2. **Fully quit and reopen the Claude app.** Closing the window is not enough.
   - Mac: Cmd + Q.
   - Windows: right-click Claude in the system tray (the `^` arrow) and choose Quit, or end it in Task Manager.
3. **Start a new chat, send any message**, then type `/backdrop` on its own line. Its first words are the version
   running, such as `Backdrops 1.2.3`: if that is older than this repo's, the app is still on the old copy, so repeat
   steps 1 and 2. The reply also names the current backdrop, and if the app refuses one, `/backdrop next` says why.

If `claude` isn't recognised (common in Git Bash on Windows), the desktop app has its own copy: search for
`claude.exe` under `%APPDATA%` and `%LOCALAPPDATA%` and run it by its full path.

## Symptoms

| What the user sees | Cause and fix |
| --- | --- |
| Empty new chat shows colours only, no painting | Normal. The app runs no plugin code until a chat starts. Send a message. |
| Only a colour, no painting, in a started chat | Do the three steps above. Then try `/backdrop still`. If that works and live doesn't, report it (see below). |
| "The app refused the backdrop: ... 100,000 characters" | Old version (before 1.1.2). Update. |
| "Nothing to draw on here" | This session has no window (terminal or `claude -p`). Use a chat in the desktop app. |
| Solid block around the message box, solid sidebar (painting doesn't show through, unlike on a Mac) | The OS asks for reduced transparency, and the Claude app then makes its panels solid. Windows: Settings → Accessibility → Visual effects → **Transparency effects** on (also Settings → Personalization → Colors), and **Contrast themes** set to None. Mac: System Settings → Accessibility → Display → **Reduce transparency** off, **Increase contrast** off. Then fully restart Claude. A PC with no working graphics acceleration can also force solid panels. |
| Hard line between the painting and the message box (Windows) | Windows draws the painting above the message box only. From 1.2.0 each painting fades into the box's colour; check the version with `/backdrop`, then update and restart. |
| Sidebar or message box looks black | Update (1.1.3 made the colours richer). The message box always keeps the app's own style. |
| Windows: painting only behind the chat, not the sidebar or edges | The Windows app decides where a backdrop is drawn. A plugin can't change it. Say so. |
| Painting and colours don't match in an older chat | Send one message in that chat; it catches up with the latest pick. |
| Blurry patch behind the text | Old version (before 1.1.0). Update and restart. |
| `/backdrop next` is treated as a normal message | It must be the only thing in the message box. |
| `/backdrop` doesn't exist | Check `claude plugin list` shows `backdrops@backdrops` enabled, then restart the app. |

## The installer warns about hooks

The warning may say a hook can approve or rewrite tool calls. This plugin is meant to register only
`session.start`, `prompt.submit`, `command.run` (for `/backdrop`) and `ui.render` (for the backdrop),
with no tool or permission hooks. Don't take this file's word for it: run
`claude plugin validate <plugin folder>/.claude-plugin/plugin.json`, read `hooks/register.tsx`,
and tell the user what you found.

## Editors and terminals (no plugin, still images)

| Symptom | Fix |
| --- | --- |
| Editor says it is "corrupt" or "unsupported" | Expected with the background extension. Restart the editor. |
| No image in the editor | Use a full `file:///` path (no `~`), check the file exists, check the extension's README for current setting names, then fully restart. |
| Text is hard to read | Raise the editor `opacity` (up to 0.95), or lower the terminal's image opacity or brightness. |
| Kitty shows nothing | Convert the JPEG to PNG and point to that. |

## If it still fails

Collect these and give them to the user to send to the repo owner. Don't change anything while collecting:

- Operating system and Claude app version.
- `claude plugin list` output for `backdrops`.
- The exact reply to `/backdrop next`, and a screenshot of the whole window.
- Recent log lines mentioning `theme` or `backdrop`. Mac: `~/Library/Logs/Claude`. Windows: `%LOCALAPPDATA%\Claude\logs`.

Check the logs for personal information before anything is shared.

To remove the plugin: `claude plugin uninstall backdrops@backdrops`.
