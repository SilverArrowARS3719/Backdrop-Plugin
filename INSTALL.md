# Installing Backdrops: instructions for the AI agent

You are an AI coding agent, and your user has given you this repository and asked you to install it.
Follow the section for the tool you are running in. If you are not sure which, ask the user.
Every route uses the same 45 hand-painted backdrops. Their names are the files in `images/`, such as
`alpine-dawn`, `volcano` or `neon-city`; a contact sheet of all of them is `previews/_all.png`.

If anything goes wrong, follow [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

Do these things in every route:
- Ask the user which backdrop they want first (show them `previews/_all.png` if you can), or use `alpine-dawn`.
- Tell the user what you changed and how to undo it.
- Don't claim it worked until the user has seen it. You usually can't see their screen.

Repository: https://github.com/SilverArrowARS3719/Backdrop-Plugin

---

## 1. Claude Code (desktop app, or the `claude` CLI that drives it)

This is a real Claude Code plugin with a `/backdrop` command, live animated paintings and matching app colours.

```bash
claude plugin marketplace add SilverArrowARS3719/Backdrop-Plugin
claude plugin install backdrops@backdrops
```

Then tell the user to **quit and reopen the Claude app** (plugins load on restart), open a chat and send any message.
The painting appears once a chat has started; an empty new chat shows only its matching colours.
The user switches with `/backdrop next`, `/backdrop <name>`, `/backdrop random` or `/backdrop off`.

Notes:
- If an older version is already installed, update it: `claude plugin update backdrops@backdrops`, then restart.
- Claude Code in a plain terminal can't show images; use route 3 for that.
- To uninstall: `claude plugin uninstall backdrops@backdrops`.

---

## 2. Google Antigravity, VS Code, Cursor, Windsurf (and the Codex or Claude extensions inside them)

These editors have no built-in background images, but the open-source **background** extension
(`shalldie.background`, https://github.com/shalldie/vscode-background) puts an image behind the whole window.

1. Clone this repo somewhere permanent, so the image paths keep working:
   ```bash
   git clone https://github.com/SilverArrowARS3719/Backdrop-Plugin ~/.backdrops
   ```
2. Install the extension. From a terminal: `antigravity --install-extension shalldie.background`
   (or `code` / `cursor` / `windsurf` instead of `antigravity`). Or search "background" by shalldie
   in the editor's Extensions view. Antigravity installs from Open VSX; if it can't find it there,
   tell the user and stop.
3. Add this to the editor's user `settings.json`, with the user's home folder written out in full
   (no `~`) and the backdrop they picked:
   ```jsonc
   "background.fullscreen": {
     "images": ["file:///Users/NAME/.backdrops/images/alpine-dawn.jpg"],
     "opacity": 0.85,
     "size": "cover",
     "position": "center",
     "interval": 0
   }
   ```
   `opacity` is how solid the editor stays over the painting: 0.85 to 0.92 keeps code readable.
   Setting keys change between extension versions: check the extension's README and follow it if it differs.
4. The extension patches the editor's own files, so the editor will warn that it is "corrupt" or
   "unsupported". That's expected and harmless. Tell the user before they see it. Then fully restart the editor.
   On some systems the patch needs admin rights; if it fails, tell the user rather than working around it.

To change the backdrop, change the file name in `images`. To use several in rotation, list them and set
`interval` to the seconds between changes. To undo: run the extension's "Background: Uninstall" command
from the command palette, then remove the extension.

---

## 3. Terminal agents: Grok Build, Codex CLI, Claude Code CLI, Gemini CLI and others

A program in a terminal can't draw an image behind itself, so the painting goes on the **terminal app**.
Clone the repo first, as in step 2.1, then set the terminal's background image to
`~/.backdrops/images/<name>.jpg` (full path), dimmed so text stays readable:

| Terminal | What to set | Where |
| --- | --- | --- |
| Ghostty (1.2+) | `background-image = /Users/NAME/.backdrops/images/alpine-dawn.jpg`, `background-image-opacity = 0.3`, `background-image-fit = cover` | `~/.config/ghostty/config` |
| WezTerm | `config.background = { { source = { File = '/Users/NAME/.backdrops/images/alpine-dawn.jpg' }, hsb = { brightness = 0.3 } } }` | `~/.wezterm.lua` |
| Kitty | `background_image /Users/NAME/.backdrops/images/alpine-dawn.png`, `background_image_layout scaled`, `background_tint 0.7` | `~/.config/kitty/kitty.conf` |
| iTerm2 | Settings → Profiles → Window → Background image, blending about 0.7 | the app's settings (the user does this; give them the path) |
| Windows Terminal | `"backgroundImage": "C:\\Users\\NAME\\.backdrops\\images\\alpine-dawn.jpg"`, `"backgroundImageOpacity": 0.3`, `"backgroundImageStretchMode": "uniformToFill"` | the profile in `settings.json` |

- Older Kitty versions only take PNG: convert with `sips -s format png <jpg> --out <png>` (macOS) or any image tool.
- Apple's Terminal.app has no background images: suggest one of the terminals above, and don't install one without asking.
- Back up a config file before editing it, add to it rather than replacing it, and tell the user to open a new terminal window.

---

## 4. Codex desktop app, and the ChatGPT or Grok apps

These have no supported way to show a background image; colour themes only. Tell the user so plainly.
Don't install unofficial "skin" tools that modify the app unless the user asks for one by name.
If they also use a terminal or an editor, offer route 2 or 3 instead.
