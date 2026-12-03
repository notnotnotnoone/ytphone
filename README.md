<div align="center">

# ytphone

**YouTube → your phone, over Wi-Fi. No cables, no cloud, no app.**

Paste a video or playlist link. It downloads, converts to MP3 (or MP4), and shows a QR code.<br>
Scan it with your phone camera and the file lands in your downloads.

![ytphone screenshot](docs/screenshot.svg)

</div>

---

## Install

You need **Windows 10/11** and [**uv**](https://docs.astral.sh/uv/getting-started/installation/), a one-line Python installer:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Then install ytphone:

```powershell
uv tool install git+https://github.com/notnotnotnoone/ytphone
```

That's it. Python, yt-dlp, and the Deno JS runtime are installed for you, and **ffmpeg** installs itself (via `winget`) the first time you need it.

> **Check your setup:** `ytphone --doctor` checks yt-dlp, Deno, ffmpeg, your Wi-Fi address, and the local server in one go.

## Use

```powershell
ytphone
```

1. **Paste** a YouTube video or playlist link and press **Enter**.
2. **Watch** it download: track count, %, speed, ETA, and a live log of everything yt-dlp is doing.
3. **Scan** the QR code with your phone camera. Your phone must be on the same Wi-Fi.
4. **Tap** to download. Press **`q`** when you're done.

Or skip the typing:

```powershell
ytphone "https://youtube.com/playlist?list=..."     # MP3, starts right away
ytphone "https://youtu.be/..." --mp4                 # video instead
ytphone "https://youtu.be/..." --out D:\Music        # save somewhere else
```

### What you get

| You paste | Your phone gets |
|---|---|
| A single video | The file itself: `Title.mp3` with cover art and tags |
| A playlist | One `.zip` of numbered tracks: `01 - Title.mp3`, `02 - ...` |

Deleted, private, members-only, and region-locked videos are **skipped, not fatal**. You get a list at the end.

### Where files are saved

```
downloads/                       (~/Downloads/ytphone when installed as a tool)
├── Audio/
│   ├── Lofi Study Mix/          01 - Aruarian Dance.mp3, 02 - ...
│   ├── Lofi Study Mix.zip
│   └── Singles/                 Some Video.mp3
└── Video/
    └── ...
```

**Interrupted?** Paste the same playlist link again and it resumes. Finished tracks aren't downloaded twice.

### Keys

| Key | Action |
|---|---|
| `Enter` | Start |
| `F2` | Switch MP3 ↔ MP4 |
| `F3` | Pick a browser to borrow cookies from (only if YouTube asks) |
| `c` | Cancel (finished tracks are kept) |
| `d` | Show/hide the **Details** panel |
| `n` | Start a new download (from the QR screen) |
| `q` | Quit |

## It never just spins

Progress screens that sit on a spinner or freeze at 43% are the worst. ytphone always shows you what's going on:

- **Live details panel:** every line yt-dlp prints, timestamped, plus time since the last event, bytes received, fragments, retries, current stage, and whether the worker is alive.
- **2-second rule:** if nothing happens for more than 2 seconds, the spinner stops and you get `⚠ nothing new for 6.2s · last: …` with what it's waiting on. The warning turns yellow, then orange, then red.
- **Built-in resilience:** silent connections time out after 20s and are retried (up to 10×). Throttled downloads are restarted automatically. A bad track never stops the batch.
- **Phone transfers resume:** the server supports `Range` requests, so a dropped 300 MB zip carries on where it stopped.

## Troubleshooting

| Problem | Fix |
|---|---|
| **"Sign in to confirm you're not a bot"** | It retries automatically with Chrome cookies. If that fails, press `F3` to pick Firefox or Edge (any browser where you're signed in to YouTube), close that browser, and try again. |
| **Phone can't open the link** | Same Wi-Fi network? When Windows Firewall asks about Python, allow it on **Private** networks. Guest Wi-Fi networks often block device-to-device traffic. |
| **"disconnected / closed its first connection"** | Normal. The phone's browser hands the download to its download manager, which reconnects right after. |
| **`q` types a letter** | You're in the link box. Click outside it or start a download first. |
| **ffmpeg missing** | `winget install Gyan.FFmpeg`, then run `ytphone --doctor`. |
| **Anything else** | Run `ytphone --doctor` and open an issue with its output and the Details panel text. |

## How it works

```
link ─► yt-dlp (+ Deno solves YouTube's JS challenge) ─► ffmpeg (MP3 + cover art + tags)
     ─► zip (stored, no recompression) ─► tiny HTTP server on your LAN ─► QR code ─► phone
```

- **UI:** [Textual](https://textual.textualize.io)
- **Downloads:** [yt-dlp](https://github.com/yt-dlp/yt-dlp) with `yt-dlp-ejs` and [Deno](https://deno.com) for YouTube's 2025+ JS challenges
- **Wi-Fi address:** picks your real Wi-Fi/Ethernet adapter and skips WSL, Hyper-V and VPN adapters
- **The whole app** is one file: [`ytphone.py`](ytphone.py)

## Development

```powershell
git clone https://github.com/notnotnotnoone/ytphone
cd ytphone
uv run ytphone          # run from source (saves to .\downloads)
uv run pytest           # offline tests
uv run ruff check .
```

`run.bat` does the same as `uv run ytphone` and opens it in Windows Terminal, if you'd rather double-click.

## Legal

Only download content you have the rights to. Respect YouTube's Terms of Service and your local copyright laws. ytphone is not affiliated with YouTube or Google.

[MIT License](LICENSE)
