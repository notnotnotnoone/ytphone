<div align="center">

# ytphone

**YouTube → your phone over Wi-Fi. No cables, no cloud, no phone app.**

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Platform: Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](#install)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

[Install](#install) · [Usage](#usage) · [Shortcuts](#keyboard-shortcuts) · [Reliability](#it-never-just-spins) · [Troubleshooting](#troubleshooting)

<br />

<img src="./assets/readme/demo.gif" width="100%" alt="ytphone live demo: paste a playlist link, convert tracks to MP3, scan the QR code with your phone" />

<sub>Paste a video or playlist link → watch it convert with live progress → scan the QR code on your phone over local Wi-Fi.</sub>

</div>

---

**ytphone** is a minimal Windows terminal app powered by [yt-dlp](https://github.com/yt-dlp/yt-dlp). Paste a YouTube video or playlist URL, and it downloads the media, converts it to tagged MP3 (with cover art) or MP4, and spins up a local QR code so your phone can grab it straight over your Wi-Fi.

- **Single videos or full playlists** — singles arrive as `Title.mp3` (with cover art & metadata); playlists are bundled into one `.zip` of numbered tracks (`01 - Title.mp3`, `02 - ...`).
- **Zero phone setup** — just point your phone camera at the QR code on the same Wi-Fi network.
- **Resumable everywhere** — re-paste a playlist to skip finished tracks, and phone downloads support HTTP `Range` resume if a large `.zip` drops mid-transfer.
- **Self-healing downloads** — deleted, private, or region-locked tracks are skipped cleanly instead of aborting the playlist.

---

## Install

Requires **Windows 10/11** and [uv](https://docs.astral.sh/uv/getting-started/installation/):

```powershell
# 1. Install uv (skip if you already have it)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 2. Install ytphone
uv tool install git+https://github.com/notnotnotnoone/ytphone
```

Python, `yt-dlp`, and the Deno JS runtime are installed automatically. **ffmpeg** installs itself via `winget` the first time it's needed.

Verify everything in one command:

```powershell
ytphone --doctor
```

---

## Usage

Launch the interactive TUI:

```powershell
ytphone
```

1. **Paste** a YouTube video or playlist URL and press `Enter`.
2. **Watch** track count, %, speed, ETA, and the live `yt-dlp` log.
3. **Scan** the QR code with your phone (on the same Wi-Fi) and tap to download.
4. Press **`q`** when you're done.

Or pass a URL directly from the command line:

```powershell
ytphone "https://youtube.com/playlist?list=..."   # MP3 playlist, starts immediately
ytphone "https://youtu.be/..." --mp4               # MP4 video instead of MP3
ytphone "https://youtu.be/..." --out D:\Music      # custom output folder
```

### CLI Options & Keyboard Shortcuts

<table>
<tr>
<td valign="top" width="50%">

**CLI Options**

| Flag | Effect |
|---|---|
| `--mp4` | Download MP4 video instead of MP3 |
| `--out DIR` | Save files to a custom directory |
| `--doctor` | Check yt-dlp, Deno, ffmpeg & Wi-Fi |
| `--version` | Print version and exit |

</td>
<td valign="top" width="50%">

**TUI Shortcuts**

| Key | Action |
|---|---|
| `Enter` | Start download |
| `F2` | Toggle MP3 ↔ MP4 |
| `F3` | Pick browser cookies (if YouTube asks) |
| `c` | Cancel *(keeps finished tracks)* |
| `d` | Toggle live **Details** panel |
| `n` | New download *(from QR screen)* |
| `q` | Quit |

</td>
</tr>
</table>

<details>
<summary><strong>Where files are saved</strong></summary>

Save path resolution order: `--out` → `YTPHONE_DIR` env var → `.\downloads` (from a source checkout) → `~/Downloads/ytphone` (when installed via `uv tool`).

```text
downloads/
├── Audio/
│   ├── Lofi Study Mix/          # 01 - Track.mp3, 02 - ...
│   ├── Lofi Study Mix.zip       # beamed to your phone
│   └── Singles/                 # Single Video.mp3
└── Video/
    └── ...
```

</details>

---

## It Never Just Spins

Downloads that freeze silently at 43% are the worst. ytphone is built to stay transparent:

- **Live Details panel (`d`)** — timestamped `yt-dlp` output, time since last event, bytes received, fragments, retries, current stage, and worker health.
- **2-second rule** — if nothing updates for >2s, the spinner stops and displays `⚠ nothing new for 6.2s · last: …` (escalating yellow → orange → red).
- **Automatic retries** — silent connections time out after 20s and retry up to 10×; throttled streams restart automatically.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| **"Sign in to confirm you're not a bot"** | Automatically retries with Chrome cookies. If that still fails, press `F3` to pick Firefox or Edge (where you're signed in), close that browser, and retry. |
| **Phone can't open the QR link** | Ensure both devices are on the same Wi-Fi (guest networks often block LAN traffic) and allow Python on **Private** networks in Windows Firewall. |
| **"disconnected / closed its first connection"** | Normal — your phone's browser hands the download off to its download manager, which immediately reconnects. |
| **`q` types a letter instead of quitting** | Focus is in the URL input box; click outside it or start a download first. |
| **ffmpeg missing** | Run `winget install Gyan.FFmpeg`, then `ytphone --doctor`. |
| **Something else** | Run `ytphone --doctor` and open an issue with its output + Details panel log. |

---

## Architecture & Development

<details>
<summary><strong>How it works & local dev setup</strong></summary>

```text
URL ─► yt-dlp (+ Deno JS solver) ─► ffmpeg (MP3 + cover art + tags)
    ─► zip (stored, no recompression) ─► LAN HTTP server (Range resume) ─► QR ─► phone
```

- **Single-file app:** [`ytphone.py`](ytphone.py) built with [Textual](https://textual.textualize.io).
- **Smart LAN IP detection:** automatically skips WSL, Hyper-V, and VPN adapters to pick your real Wi-Fi/Ethernet IP.

```powershell
git clone https://github.com/notnotnotnoone/ytphone
cd ytphone
uv run ytphone          # run from source (saves to .\downloads)
uv run pytest           # offline test suite
uv run ruff check .     # lint check
```

Double-click `run.bat` to launch `uv run ytphone` directly in Windows Terminal.

</details>

---

## Legal & License

Only download content you have the rights to. Respect YouTube's Terms of Service and local copyright laws. `ytphone` is not affiliated with YouTube or Google.

Licensed under the [MIT License](LICENSE).
