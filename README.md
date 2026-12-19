# Backdrops

45 hand-painted backdrops for your AI coding tools: nebulae, night skies, mountains, seas, forests and a neon city. Every one is painted stroke by stroke by a Python script, about 4,000 brush strokes each.

![All 45 backdrops](previews/_all.png)

## Install

Give your AI agent this link and say **"install this"**:

```
https://github.com/SilverArrowARS3719/Backdrop-Plugin
```

It follows [INSTALL.md](INSTALL.md), which has a route for each tool (see [Where it works](#where-it-works)). Problems? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

### In Claude Code

```
claude plugin marketplace add SilverArrowARS3719/Backdrop-Plugin
claude plugin install backdrops@backdrops
```

Restart the Claude app, then start a chat. Each painting comes with matching app colours, so the sidebar and panels are tinted to match.

**On an empty new chat** you'll see the painting's matching colours (the app remembers them), and the painting itself appears as soon as you send the first message, then stays for the whole chat. That's a limit of the Claude app, not this plugin: it doesn't run any plugin code until a chat starts.

## Use (Claude Code)

| Command | What it does |
|---|---|
| `/backdrop` | Shows the current backdrop and lists all 45 |
| `/backdrop moonlit-sea` | Switches to that one |
| `/backdrop next` / `prev` / `random` | Steps through them |
| `/backdrop live` | The default: the full-quality painting with twinkling stars and a light veil behind the text |
| `/backdrop still` | A flatter brushwork version the app draws by itself, if live ever fails to show |
| `/backdrop off` / `on` | Turns it off and back on |

Your choice is remembered across chats and restarts.

## Where it works

| Tool | How |
|---|---|
| **Claude Code desktop app** | The full plugin: live paintings, matching colours, `/backdrop` command |
| **Google Antigravity, VS Code, Cursor, Windsurf** (including Codex or Claude running inside them) | The painting behind the whole editor, through the open-source [background](https://github.com/shalldie/vscode-background) extension |
| **Grok Build, Codex CLI, Claude Code CLI, Gemini CLI** | The painting as your terminal's background (Ghostty, iTerm2, WezTerm, Kitty, Windows Terminal) |
| **Codex desktop app, ChatGPT and Grok apps** | Not possible: they only offer colour themes |

Outside Claude Code, the backdrop is a still image from `images/`, and you switch it in the editor's or terminal's settings.

## Make your own

The paintings come from [`scripts/painter.py`](scripts/painter.py), which needs Python 3.9 or newer and nothing else. Each scene is a short function: a sky, some clouds, a few mountain ridges, water and so on. The painter then works over it in brush strokes.

```
python3 scripts/painter.py              # repaint all 45 (about a minute)
python3 scripts/painter.py volcano      # repaint one
python3 scripts/preview.py              # PNG previews in previews/ (macOS)
python3 scripts/export_images.py        # 1920x1200 JPEGs in images/ for editors and terminals (macOS)
```

Each scene is written to `backgrounds/` as `<name>.svg` (live) and `<name>.json` (still), and its app colours go in `backgrounds/palettes.json`. A scene added to `SCENES` in the script shows up in `/backdrop` automatically.
