<p align="center">
  <img src="./assets/readme/demo.gif" width="100%" alt="ytphone demo, recorded live: paste a playlist link, watch it convert four tracks, scan the QR with your phone. Boring middle cut.">
</p>

# ytphone

**YouTube to your phone, over Wi-Fi. No cables, no cloud, no app.**

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](#install)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

ytphone is a terminal app for Windows. Paste a YouTube video or playlist link and it downloads the media with [yt-dlp](https://github.com/yt-dlp/yt-dlp), converts it to MP3 (or MP4), and shows a QR code. Scan the code with your phone camera and the file downloads straight from your PC over the local network.

## Features

- Single videos and whole playlists, as MP3 (with cover art and tags) or MP4.
- QR code hand-off to any phone on the same Wi-Fi. No phone app needed.
- Live **Details** panel showing everything yt-dlp is doing, so a download never just spins.
- Automatic retries for silent or throttled connections; unavailable videos are skipped, not fatal.
- Resumable: paste the same playlist link again and finished tracks are not downloaded twice.
- Built-in `--doctor` check for yt-dlp, Deno, ffmpeg, your Wi-Fi address, and the local server.

## Install

Requires **Windows 10/11** and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```powershell
# Install uv (skip if you already have it)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# Install ytphone
uv tool install git+https://github.com/notnotnotnoone/ytphone
```

Python, yt-dlp, and the Deno JS runtime are installed for you. **ffmpeg** is installed via `winget` the first time it is needed.

Verify your setup at any time:

```powershell
ytphone --doctor
```

## Usage

```powershell
ytphone
```

1. **Paste** a YouTube video or playlist link and press `Enter`.
2. **Watch** it download: track count, percent, speed, ETA, and a live log.
3. **Scan** the QR code with your phone camera. The phone must be on the same Wi-Fi.
4. **Tap** to download. Press `q` when you are done.

You can also skip the prompt:

```powershell
ytphone "https://youtube.com/playlist?list=..."     # MP3, starts right away
ytphone "https://youtu.be/..." --mp4                 # video instead of audio
ytphone "https://youtu.be/..." --out D:\Music        # save somewhere else
```

### Command-line options

| Option | Description |
|---|---|
| `--mp4` | Download video (MP4) instead of audio (MP3) |
| `--out DIR` | Where to save files |
| `--doctor` | Check ffmpeg, Deno, and network, then exit |
| `--version` | Print the version and exit |

### Keys

| Key | Action |
|---|---|
| `Enter` | Start |
| `F2` | Switch MP3 / MP4 |
| `F3` | Pick a browser to borrow cookies from (only if YouTube asks) |
| `c` | Cancel (finished tracks are kept) |
| `d` | Show or hide the **Details** panel |
| `n` | Start a new download (from the QR screen) |
| `q` | Quit |

### What your phone gets

| You paste | Your phone gets |
|---|---|
| A single video | The file itself: `Title.mp3` with cover art and tags |
| A playlist | One `.zip` of numbered tracks: `01 - Title.mp3`, `02 - ...` |

Deleted, private, members-only, and region-locked videos are skipped. You get a list of them at the end.

### Where files are saved

The save location is chosen in this order: `--out`, the `YTPHONE_DIR` environment variable, `.\downloads` when running from a source checkout, otherwise `~/Downloads/ytphone`.

```text
downloads/
├── Audio/
│   ├── Lofi Study Mix/          01 - Aruarian Dance.mp3, 02 - ...
│   ├── Lofi Study Mix.zip
│   └── Singles/                 Some Video.mp3
└── Video/
    └── ...
```

## How it works

- **UI:** a single-file [Textual](https://textual.textualize.io) TUI (`ytphone.py`).
- **Download:** yt-dlp with the [Deno](https://deno.com) JS runtime, plus ffmpeg for conversion.
- **Transfer:** a small built-in HTTP server on your LAN with `Range` support, so interrupted phone downloads can resume. The QR code encodes its URL.
- **Network:** the Wi-Fi address picker skips WSL, Hyper-V, and VPN adapters.

### Reliability

- **Details panel:** every yt-dlp line, timestamped, plus time since the last event, bytes received, fragments, retries, current stage, and whether the worker is alive.
- **2-second rule:** if nothing happens for more than 2 seconds, the spinner stops and shows `nothing new for 6.2s · last: ...` with what it is waiting on. The warning turns yellow, then orange, then red.
- **Retries:** silent connections time out after 20s and are retried (up to 10 times). Throttled downloads are restarted automatically. A bad track never stops the batch.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Sign in to confirm you're not a bot" | It retries automatically with Chrome cookies. If that fails, press `F3` to pick Firefox or Edge (any browser where you're signed in to YouTube), close that browser, and try again. |
| Phone can't open the link | Same Wi-Fi network? When Windows Firewall asks about Python, allow it on **Private** networks. Guest Wi-Fi networks often block device-to-device traffic. |
| "disconnected / closed its first connection" | Normal. The phone's browser hands the download to its download manager, which reconnects right after. |
| `q` types a letter | You're in the link box. Click outside it or start a download first. |
| ffmpeg missing | `winget install Gyan.FFmpeg`, then run `ytphone --doctor`. |
| Anything else | Run `ytphone --doctor` and open an issue with its output and the Details panel text. |

## Development

```powershell
git clone https://github.com/notnotnotnoone/ytphone
cd ytphone
uv run ytphone          # run from source (saves to .\downloads)
uv run pytest           # offline tests, no network
uv run ruff check .
```

`run.bat` does the same as `uv run ytphone` and opens it in Windows Terminal, if you would rather double-click. CI runs ruff and pytest on Windows with Python 3.10 and 3.13.

README visuals: [`assets/readme/hero.svg`](assets/readme/hero.svg).

## Legal

Only download content you have the rights to. Respect YouTube's Terms of Service and your local copyright laws. ytphone is not affiliated with YouTube or Google.

## License

[MIT](LICENSE)
