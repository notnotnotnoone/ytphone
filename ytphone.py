"""ytphone: download YouTube videos/playlists and beam them to your phone over local Wi-Fi."""
from __future__ import annotations

__version__ = "1.0.0"

import http.server
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import zipfile
from collections import deque
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.css.query import NoMatches
from textual.theme import Theme
from textual.widgets import Button, Footer, Input, ProgressBar, RichLog, Select, Static

ROOT = Path(__file__).resolve().parent


def default_downloads() -> Path:
    """--out > $YTPHONE_DIR > ./downloads in a source checkout > ~/Downloads/ytphone."""
    if env := os.environ.get("YTPHONE_DIR"):
        return Path(env).expanduser()
    if (ROOT / "pyproject.toml").exists():
        return ROOT / "downloads"
    return Path.home() / "Downloads" / "ytphone"


DOWNLOADS = default_downloads()
# Make the venv's Deno (from yt-dlp[deno]) visible to yt-dlp even outside `uv run`.
os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")


# ───────────────────────── ffmpeg ─────────────────────────
def find_ffmpeg() -> str | None:
    if p := shutil.which("ffmpeg"):
        return p
    pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    hits = list(pkgs.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"))
    return str(hits[0]) if hits else None


def ensure_ffmpeg(say) -> str | None:
    if p := find_ffmpeg():
        return p
    say("ffmpeg not found - installing via winget (one-time, ~1 min)...")
    try:
        subprocess.run(
            ["winget", "install", "--id", "Gyan.FFmpeg", "-e", "--silent",
             "--accept-package-agreements", "--accept-source-agreements"],
            capture_output=True, timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return find_ffmpeg()


# ───────────────────────── network ─────────────────────────
VIRTUAL = re.compile(
    r"vethernet|wsl|hyper-v|virtual|vmware|vbox|\btap\b|\btun\b|wintun|vpn|tailscale|"
    r"zerotier|hamachi|wireguard|openvpn|loopback|bluetooth",
    re.I,
)


def lan_ip() -> str:
    """IPv4 of the real LAN adapter (has a default gateway, not virtual); Wi-Fi preferred."""
    ps = (
        "Get-NetIPConfiguration | Where-Object {$_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up'} | "
        "ForEach-Object {\"$($_.InterfaceAlias)|$($_.InterfaceDescription)|$($_.IPv4Address.IPAddress)\"}"
    )
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=20).stdout
    except Exception:
        out = ""
    cands = []
    for line in out.splitlines():
        parts = line.strip().split("|")
        if len(parts) == 3 and parts[2] and not VIRTUAL.search(parts[0] + " " + parts[1]):
            cands.append(parts)
    cands.sort(key=lambda c: not re.search(r"wi-?fi|wlan|wireless", c[0] + " " + c[1], re.I))
    if cands:
        return cands[0][2]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def quick_ip() -> str:
    """Instant fallback: the address of the default-route adapter."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# Slow lookups (PowerShell adapter query ~15-20s, PATH scan ~1-2s) run once at startup in the background.
CACHE: dict = {}


def warm_cache() -> None:
    CACHE["ffmpeg"] = find_ffmpeg()
    CACHE["ip"] = lan_ip()


def qr_text(data: str) -> str:
    """Unicode half-block QR: dark modules show the terminal background, light ones are white."""
    import qrcode
    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_L)
    qr.add_data(data)
    qr.make(fit=True)
    m = qr.get_matrix()
    if len(m) % 2:
        m.append([False] * len(m[0]))
    glyph = {(True, True): " ", (True, False): "▄", (False, True): "▀", (False, False): "█"}
    return "\n".join(
        "".join(glyph[(top, bot)] for top, bot in zip(m[y], m[y + 1], strict=True)) for y in range(0, len(m), 2)
    )


class Server:
    """Serves one file with Content-Length + Content-Disposition: attachment."""

    def __init__(self, path: Path, on_event):
        self.path = path
        name = path.name
        ascii_name = re.sub(r'["\\]', "_", name.encode("ascii", "ignore").decode()) or "download"
        disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def headers_for(self):
                """Send headers; returns (start, end) byte range to send, or None on 404/416."""
                if self.path.split("?")[0] not in ("/", "/" + quote(name)):
                    self.send_error(404)
                    return None
                size = path.stat().st_size
                start, end = 0, size - 1
                m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
                if m and (m.group(1) or m.group(2)):  # resume support for download managers
                    if m.group(1):
                        start = int(m.group(1))
                        end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                    else:
                        start = max(size - int(m.group(2)), 0)
                    if start > end:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.end_headers()
                        return None
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                else:
                    self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(end - start + 1))
                self.send_header("Content-Disposition", disposition)
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                return start, end

            def do_HEAD(self):
                on_event(f"{self.client_address[0]} checking the file (HEAD request)")
                self.headers_for()

            def do_GET(self):
                rng = self.headers_for()
                if rng is None:
                    return
                start, end = rng
                size, total = path.stat().st_size, end - start + 1
                ip, sent = self.client_address[0], 0
                resumed = f" (resuming from {start / MiB:.0f} MiB)" if start else ""
                on_event(f"{ip} connected, sending {total / MiB:.1f} MiB{resumed}")
                last = 0.0
                try:
                    with open(path, "rb") as f:
                        f.seek(start)
                        while sent < total and (chunk := f.read(min(1 << 20, total - sent))):
                            self.wfile.write(chunk)
                            sent += len(chunk)
                            if time.monotonic() - last > 0.5 or sent == total:
                                last = time.monotonic()
                                on_event(f"{ip} downloading {(start + sent) * 100 // size}%"
                                         f" ({(start + sent) / MiB:.1f}/{size / MiB:.1f} MiB)")
                except OSError:
                    if sent < 2 * MiB:
                        on_event(f"{ip} closed its first connection: normal, the phone hands the "
                                 "download to its download manager, which reconnects")
                    else:
                        on_event(f"{ip} dropped at {(start + sent) * 100 // size}%: tap the link again, it resumes")
                    return
                on_event(f"{ip} completed ✓")

        self.httpd = http.server.ThreadingHTTPServer(("0.0.0.0", 0), Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


# ───────────────────────── download pipeline ─────────────────────────
MiB = 1048576


def clean(m: str) -> str:
    return re.sub(r"^(ERROR|WARNING):\s*", "", re.sub(r"\x1b\[[0-9;]*m", "", m))


class Collector:
    """yt-dlp logger: every line yt-dlp prints is forwarded as an event (shown in DETAILS)."""

    def __init__(self, on_event):
        self.errors: list[str] = []
        self.on_event = on_event

    def debug(self, m):
        self.on_event("raw", clean(m))
    info = debug

    def warning(self, m):
        self.on_event("warn", clean(m))

    def error(self, m):
        m = clean(m)
        if m not in self.errors:
            self.errors.append(m)
            self.on_event("skip", m)


FRIENDLY = [
    (r"cancelled", "Cancelled", "Press Enter to start again."),
    (r"confirm you.?re not a bot|sign in to confirm", "YouTube bot-check",
     "Press F3 to pick a browser where you're signed in to YouTube, then try again."),
    (r"private video", "Private video", ""),
    (r"members[- ]only|join this channel", "Members-only video", ""),
    (r"available in your country|geo.?restrict", "Region-locked", ""),
    (r"age.?restrict|inappropriate|confirm your age", "Age-restricted",
     "Press F3 to use cookies from a signed-in browser."),
    (r"unavailable|has been removed|deleted|terminated", "Video unavailable or deleted", ""),
    (r"unsupported url|not a valid url|no video formats", "That doesn't look like a YouTube link",
     "Paste a youtube.com or youtu.be link."),
    (r"cookie", "Couldn't read browser cookies",
     "Fully close that browser (it locks its cookies), or pick another one with F3."),
    (r"getaddrinfo|timed out|connection|network|unreachable|ssl", "Network problem",
     "Check your internet connection and try again. Already-finished tracks are kept."),
    (r"ffmpeg", "ffmpeg problem", "Run: winget install Gyan.FFmpeg"),
]
ACTIVITY = {
    "youtube:tab": "reading playlist", "youtube": "talking to YouTube", "info": "getting video info",
    "ExtractAudio": "converting to MP3", "EmbedThumbnail": "embedding cover art",
    "Metadata": "writing title & artist tags", "ThumbnailsConvertor": "preparing cover art",
    "Merger": "merging video + audio", "VideoConvertor": "converting video", "download": "downloading",
    "MoveFiles": "finishing up", "Cookies": "reading browser cookies", "zip": "packing zip",
    "net": "finding your Wi-Fi address", "ffmpeg": "checking ffmpeg",
}


def friendly(msg: str) -> tuple[str, str]:
    """Raw yt-dlp error -> (short human message, tip)."""
    vid = re.search(r"\[youtube\] ([\w-]{11})", msg)
    suffix = f"  ({vid.group(1)})" if vid else ""
    for pat, short, tip in FRIENDLY:
        if re.search(pat, msg, re.I):
            return short + suffix, tip
    return re.sub(r"^\[[^\]]+\]\s*", "", msg)[:140], ""


def activity(msg: str) -> str:
    m = re.match(r"\[([^\]]+)\]\s*(.*)", msg)
    if not m:
        return msg
    return ACTIVITY.get(m.group(1), m.group(1).lower()) + "..."


def fmt_eta(s) -> str:
    return "--:--" if s is None else f"{int(s) // 60:02d}:{int(s) % 60:02d}"


def safe(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', "-", name)
    return re.sub(r"\s+", " ", name).strip(" .-") or "Untitled"


YTDLP_READY = threading.Event()
_ytdlp_lock = threading.Lock()


def preload_ytdlp() -> None:
    """Import yt-dlp in the background (it can take ~10s on a cold disk)."""
    with _ytdlp_lock:
        if YTDLP_READY.is_set() or getattr(preload_ytdlp, "started", False):
            return
        preload_ytdlp.started = True

    def run():
        import yt_dlp  # noqa: F401
        YTDLP_READY.set()
    threading.Thread(target=run, daemon=True).start()


def ensure_ytdlp(on_event) -> None:
    """Wait for the preload, emitting a heartbeat every second so it never looks frozen."""
    preload_ytdlp()
    t0 = time.monotonic()
    if not YTDLP_READY.is_set():
        on_event("raw", "[ytphone] loading yt-dlp modules from disk...")
    while not YTDLP_READY.wait(1):
        on_event("raw", f"[ytphone] still loading yt-dlp modules... {time.monotonic() - t0:.0f}s "
                        "(one-time per launch)")


def download(url, mp4, browser, ffmpeg, on_event, stats: dict, cancelled=lambda: False):
    """Returns (files, skipped_errors, title, is_playlist, out_dir). Progress goes into `stats`."""
    ensure_ytdlp(on_event)
    import yt_dlp

    probe = Collector(on_event)
    on_event("raw", f"[ytphone] yt-dlp {yt_dlp.version.__version__} loaded, reading link info")
    opts0 = {"quiet": True, "verbose": True, "extract_flat": "in_playlist", "ignoreerrors": True, "logger": probe,
             "socket_timeout": 20, "extractor_retries": 3}
    if browser:
        opts0["cookiesfrombrowser"] = (browser,)
    with yt_dlp.YoutubeDL(opts0) as ydl:
        info = ydl.extract_info(url, download=False) or {}
    if not info:
        raise RuntimeError(probe.errors[0] if probe.errors else "Couldn't read that link")
    # Demo-only cap for the README recording: first 4 videos of this exact
    # playlist so the GIF stays snappy. TODO(record): remove after capture.
    demo_items = None
    if info.get("id") == "PLLdYrxvfuqos":
        info["entries"] = list(info.get("entries") or [])[:4]
        demo_items = "1-4"
    is_pl = info.get("_type") == "playlist"
    total = len(info.get("entries") or []) if is_pl else 1
    title = info.get("title") or "Untitled"
    ext = "mp4" if mp4 else "mp3"

    # downloads/Audio|Video/<Playlist>/01 - Title.mp3   or   downloads/Audio|Video/Singles/Title.mp3
    kind_dir = DOWNLOADS / ("Video" if mp4 else "Audio")
    out_dir = kind_dir / (safe(title) if is_pl else "Singles")
    out_dir.mkdir(parents=True, exist_ok=True)
    width = max(2, len(str(total)))
    name = f"%(playlist_index)0{width}d - %(title)s.%(ext)s" if is_pl else "%(title)s.%(ext)s"
    stats.update(total=total, idx=1, frac=0.0, t=time.monotonic(), status="starting")
    on_event("found", f"Found {total} track{'s' * (total != 1)} · {title}")
    on_event("raw", f"[ytphone] saving to {out_dir}")

    files: list[str] = []
    log = Collector(on_event)
    last = [0.0]

    def hook(d):
        if cancelled():
            raise yt_dlp.utils.DownloadCancelled("Cancelled by you")
        info_d = d.get("info_dict", {})
        now = time.monotonic()
        stats.update(t=now, idx=info_d.get("playlist_index") or 1, title=info_d.get("title", ""))
        if d["status"] == "downloading":
            size = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            got = d.get("downloaded_bytes") or 0
            stats.update(status="downloading", got=got, size=size, frac=got / size if size else 0.0,
                         speed=d.get("speed"), eta=d.get("eta"),
                         frag=d.get("fragment_index"), fragc=d.get("fragment_count"))
            if now - last[0] >= 1:
                last[0] = now
                sp = d.get("speed")
                rate = f"{sp / MiB:.2f} MiB/s" if sp else "no speed reported"
                on_event("prog", f"[progress] {got / MiB:.1f}/{size / MiB:.1f} MiB · {rate}")
        elif d["status"] == "finished":
            stats.update(status="processing", frac=1.0)
            on_event("raw", f"[progress] downloaded {Path(d.get('filename', '')).name}")

    def pp_hook(d):
        if cancelled():
            raise yt_dlp.utils.DownloadCancelled("Cancelled by you")
        stats.update(t=time.monotonic(), status=f"ffmpeg: {d['postprocessor']}")
        on_event("raw", f"[pp] {d['postprocessor']} {d['status']}")

    def opts(cookie_browser):
        o = {
            "outtmpl": {"default": str(out_dir / name), "pl_thumbnail": ""},
            "ffmpeg_location": ffmpeg, "ignoreerrors": True, "quiet": True, "noprogress": True,
            "verbose": True, "logger": log, "progress_hooks": [hook], "postprocessor_hooks": [pp_hook],
            "post_hooks": [lambda f: (files.append(f), on_event("done", Path(f).name))],
            "windowsfilenames": True,
            # stall resistance
            "socket_timeout": 20,                 # a silent connection errors out after 20s...
            "retries": 10, "fragment_retries": 10,  # ...and is retried automatically
            "extractor_retries": 3, "file_access_retries": 5,
            "retry_sleep_functions": {"http": lambda n: min(2 ** n, 10), "fragment": lambda n: min(2 ** n, 10)},
            "throttledratelimit": 100 * 1024,     # YouTube throttling us below 100 KiB/s -> re-extract
            "concurrent_fragment_downloads": 4,
            "continuedl": True,
        }
        if demo_items:  # demo-only cap, see above
            o["playlist_items"] = demo_items
        if is_pl:  # re-running the same playlist resumes instead of re-downloading
            o["download_archive"] = str(out_dir / ".ytphone-archive.txt")
        if mp4:  # prefer H.264/AAC so phones play it natively
            o["format"] = "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
            o["merge_output_format"] = "mp4"
        else:
            o["format"] = "bestaudio/best"
            o["writethumbnail"] = True
            o["postprocessors"] = [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"},
                {"key": "FFmpegMetadata", "add_metadata": True},
                {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"},
                {"key": "EmbedThumbnail"},
            ]
        if cookie_browser:
            o["cookiesfrombrowser"] = (cookie_browser,)
        return o

    def run(cookie_browser):
        try:
            with yt_dlp.YoutubeDL(opts(cookie_browser)) as ydl:
                ydl.download([url])
        except yt_dlp.utils.DownloadCancelled:
            log.errors.append("Cancelled")
        except Exception as e:  # e.g. cookie DB locked
            log.errors.append(clean(str(e)))
            on_event("skip", clean(str(e)))

    run(browser)
    # Automatic fallback: bot-check -> retry once with browser cookies.
    if not browser and not cancelled() and any("confirm you" in e for e in log.errors):
        log.errors.clear()
        on_event("stage", "YouTube bot-check hit, retrying with Chrome cookies...")
        run("chrome")

    if is_pl:  # everything in the folder (includes tracks finished on earlier runs)
        files = [str(p) for p in sorted(out_dir.glob(f"*.{ext}"))]
    else:
        files = [f for f in dict.fromkeys(files) if Path(f).exists()]
    return files, log.errors, title, is_pl, out_dir


def package(files, is_pl, out_dir, on_event) -> Path:
    if not is_pl:
        return Path(files[0])
    zp = out_dir.parent / f"{out_dir.name}.zip"  # sits right next to its folder
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as z:  # mp3/mp4 are already compressed
        for i, f in enumerate(files, 1):
            z.write(f, Path(f).name)
            on_event("raw", f"[zip] {i}/{len(files)} {Path(f).name} ({Path(f).stat().st_size / MiB:.1f} MiB)")
    return zp


# ───────────────────────── TUI ─────────────────────────
BANNER = [
    "╦ ╦╔╦╗   ╔═╗╦ ╦╔═╗╔╗╔╔═╗",
    "╚╦╝ ║ ─► ╠═╝╠═╣║ ║║║║║╣ ",
    " ╩  ╩    ╩  ╩ ╩╚═╝╝╚╝╚═╝",
]
PHASES = ["FETCH", "DOWNLOAD", "PACK", "SERVE"]
COOKIES = [("", "off"), ("chrome", "Chrome"), ("edge", "Edge"), ("firefox", "Firefox")]
THEME = Theme(name="tuff", primary="#00ffa3", secondary="#7c5cff", accent="#ff3d81", warning="#ffb020",
              error="#ff4d6d", success="#00ffa3", background="#0b0d12", surface="#12151d",
              panel="#1a1e29", dark=True)


def lerp_color(t: float) -> str:
    """mint -> violet -> pink gradient"""
    stops = [(0, 255, 163), (124, 92, 255), (255, 61, 129)]
    t = min(max(t, 0), 1) * 2
    a, b = stops[int(min(t, 1.999))], stops[int(min(t, 1.999)) + 1]
    f = t - int(min(t, 1.999))
    r, g, b_ = (int(a[k] + (b[k] - a[k]) * f) for k in range(3))
    return f"#{r:02x}{g:02x}{b_:02x}"


def banner() -> Text:
    w = max(len(r) for r in BANNER)
    out = Text()
    for row in BANNER:
        for x, ch in enumerate(row):
            out.append(ch, style=f"bold {lerp_color(x / w)}")
        out.append("\n")
    out.append("download  ·  convert  ·  beam to your phone", style="dim italic")
    return out


SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
PULSE = "◜◝◞◟"
STALE = 2.0  # seconds without any new event before the UI says so explicitly


def clock(s: float) -> str:
    return f"{int(s) // 60:02d}:{int(s) % 60:02d}"


class PhoneApp(App):
    TITLE = "ytphone"
    BINDINGS = [("q", "quit", "Quit"), ("f2", "mode", "MP3/MP4"), ("f3", "cookie", "Cookies"),
                ("c", "cancel", "Cancel"), ("d", "details", "Details"), ("n", "new", "New")]
    CSS = """
    Screen { background: $background; padding: 0 2; overflow-y: auto; }
    #banner { height: auto; margin-top: 1; }
    #phase { margin-top: 1; height: 1; }
    .panel { border: round $primary 40%; padding: 0 1; margin-top: 1; height: auto; }
    .panel:focus-within { border: round $primary; }
    #url { border: none; background: $surface; padding: 0 1; height: 1; margin-top: 1; }
    #url:focus { background: $panel; }
    #opts { height: 3; margin-top: 1; }
    #opts Button { min-width: 11; margin-right: 1; border: none; height: 3; background: $surface; color: $text-muted; }
    #opts Button.-on { background: $secondary; color: white; text-style: bold; }
    #cookies { width: 26; }
    #start { dock: right; background: $accent; color: white; text-style: bold; min-width: 10; }
    #hint { color: $text-muted; height: 1; }
    #stats { height: 1; margin-top: 1; }
    #track { text-style: bold; text-wrap: nowrap; text-overflow: ellipsis; height: 1; margin-top: 1; }
    #now { text-wrap: nowrap; text-overflow: ellipsis; height: 1; }
    ProgressBar { margin-top: 1; width: 100%; }
    Bar { width: 1fr; }
    Bar > .bar--bar { color: $primary; background: $surface; }
    Bar > .bar--complete { color: $accent; }
    #log { height: auto; max-height: 6; margin-top: 1; background: transparent; scrollbar-size-vertical: 1; }
    #details { border: round $secondary 50%; }
    #diag { height: auto; color: $text-muted; }
    #raw { height: 10; background: transparent; scrollbar-size-vertical: 1; }
    #err { display: none; border: round $error; }
    #errmsg { color: $error; text-style: bold; }
    #errtip { margin-top: 1; }
    #errraw { color: $text-muted; margin-top: 1; }
    #serve { display: none; border: round $primary; }
    #qr { color: white; background: black; width: auto; height: auto; margin-right: 3; }
    #info { height: auto; width: 1fr; }
    #file { text-style: bold; margin-top: 1; }
    #link { margin-top: 1; }
    #phone { margin-top: 1; }
    #skipped { color: $warning; margin-top: 1; }
    """

    busy = False
    mp4 = False
    cookie_i = 0
    server: Server | None = None
    preset = None
    cancel = False
    worker_thread: threading.Thread | None = None

    def compose(self) -> ComposeResult:
        yield Static(banner(), id="banner")
        yield Static("", id="phase")
        with Vertical(classes="panel", id="inputbox"):
            yield Input(placeholder="paste a YouTube video or playlist link, then press Enter", id="url")
            with Horizontal(id="opts"):
                yield Button("♫ MP3", id="mp3", classes="-on")
                yield Button("▶ MP4", id="mp4")
                yield Select([(f"cookies: {n}", k) for k, n in COOKIES], value="", allow_blank=False, id="cookies")
                yield Button("GO ▸", id="start")
            yield Static("Enter to start · F2 switch MP3/MP4 · F3 cookies (only if YouTube asks)", id="hint")
        with Vertical(classes="panel", id="dl"):
            yield Static("", id="stats")
            yield Static("", id="track", markup=False)
            yield ProgressBar(total=100, show_eta=False, id="bar")
            yield Static("", id="now")
            yield RichLog(id="log", wrap=True, markup=False, max_lines=500)
        with Vertical(classes="panel", id="err"):
            yield Static("", id="errmsg", markup=False)
            yield Static("", id="errtip", markup=False)
            yield Static("", id="errraw", markup=False)
        with Horizontal(classes="panel", id="serve"):
            yield Static("", id="qr", markup=False)
            with Vertical(id="info"):
                yield Static("", id="file", markup=False)
                yield Static("", id="link")
                yield Static("", id="phone")
                yield Static("", id="skipped", markup=False)
        with Vertical(classes="panel", id="details"):
            yield Static("", id="diag")
            yield RichLog(id="raw", wrap=False, markup=False, max_lines=2000)
        yield Footer()

    def on_mount(self) -> None:
        self.register_theme(THEME)
        self.theme = "tuff"
        self.q: deque = deque()          # events from worker/server threads (thread-safe appends)
        self.stats: dict = {}            # live numbers written by the yt-dlp hooks
        self.last_t = time.monotonic()   # when anything last happened
        self.last_msg = ""
        self.activity_text = "Paste a link above to begin."
        self.started = 0.0
        self.frame = 0
        self.retries = 0
        self.watch: Path | None = None   # file ffmpeg/yt-dlp is currently writing
        self.watch_size = -1
        self.phone_state = ""
        self.http_reqs = 0
        self.query_one("#inputbox").border_title = "LINK"
        self.query_one("#dl").border_title = "PROGRESS"
        self.query_one("#err").border_title = "SOMETHING WENT WRONG"
        self.query_one("#serve").border_title = "SCAN WITH YOUR PHONE CAMERA"
        self.query_one("#details").border_title = "DETAILS · live yt-dlp output (d to hide)"
        self.set_phase(-1)
        self.query_one("#now", Static).update(Text(self.activity_text, style="dim"))
        self.push("raw", f"[ytphone] ready · saving to {DOWNLOADS}")
        self.set_interval(1 / 12, self.tick)
        preload_ytdlp()
        threading.Thread(target=warm_cache, daemon=True).start()
        if p := self.preset:
            self.set_mode(p.mp4)
            if p.cookies:
                self.cookie_i = [k for k, _ in COOKIES].index(p.cookies)
                self.query_one("#cookies", Select).value = p.cookies
            if p.url:
                self.query_one("#url", Input).value = p.url
                self.begin()
        else:
            self.query_one("#url", Input).focus()

    def push(self, kind: str, msg: str) -> None:
        """Any thread: record an event. The UI drains these 12x per second."""
        self.q.append((time.monotonic(), datetime.now(), kind, msg))

    # ── heartbeat: drain events, measure idle time, never show a silent spinner ──
    def tick(self) -> None:
        try:
            self._tick()
        except NoMatches:  # widgets gone during shutdown
            pass

    def _tick(self) -> None:
        self.frame += 1
        now = time.monotonic()
        raw = self.query_one("#raw", RichLog)
        while self.q:
            t, wall, kind, msg = self.q.popleft()
            self.last_t, self.last_msg = max(self.last_t, t), msg
            self.handle(kind, msg)
            style = {"warn": "#ffb020", "skip": "#ff4d6d", "done": "#00ffa3", "found": "#7c5cff",
                     "stage": "bold", "http": "#7c5cff"}.get(kind, "dim" if msg.startswith("[debug]") else "")
            raw.write(Text(f"{wall:%H:%M:%S}.{wall.microsecond // 1000:03d}  {msg}", style=style))
        st = self.stats
        if st.get("t", 0) > self.last_t:   # bytes are flowing even if no log line was printed
            self.last_t = st["t"]
        if self.watch and self.watch.exists():  # ffmpeg writing output = alive
            size = self.watch.stat().st_size
            if size != self.watch_size:
                self.watch_size, self.last_t = size, now
        since = now - self.last_t
        if self.busy and not self.server:
            self.render_progress(st)
            self.render_now(now, since, st)
        elif self.server and not self.phone_state.startswith("✓"):
            dot = PULSE[(self.frame // 2) % len(PULSE)]
            self.query_one("#phone", Static).update(Text(
                f"{dot} {self.phone_state or 'waiting for your phone... (server is listening)'}",
                style="#ffb020" if self.phone_state else "#7c5cff"))
        self.render_diag(now, since, st)

    def handle(self, kind: str, msg: str) -> None:
        if "loading yt-dlp" in msg:
            self.activity_text = re.sub(r"^\[ytphone\]\s*", "", msg)
        elif kind == "raw" and msg.startswith("[") and not msg.startswith(("[debug]", "[progress]", "[pp]")):
            self.activity_text = activity(msg)
        elif kind == "stage":
            self.activity_text = msg
        elif kind == "found":
            self.set_phase(1)
            self.log_line("◆ " + msg, "#7c5cff")
        elif kind == "done":
            self.log_line("✓ " + msg, "#00ffa3")
        elif kind == "skip" and msg != "Cancelled":
            self.log_line("✗ skipped: " + friendly(msg)[0], "#ffb020")
        elif kind == "warn" and re.search(r"retry|retrying", msg, re.I):
            self.retries += 1
            self.log_line("↻ " + msg[:120], "#ffb020")
        elif kind == "http":
            self.http_reqs += "connected" in msg
            self.serve_event(msg)
        if "has already been recorded in the archive" in msg:
            self.log_line("• already downloaded earlier, keeping it", "dim")
        if m := re.search(r'Destination: (.+)$|Merging formats into "(.+)"$', msg):
            self.watch, self.watch_size = Path(m.group(1) or m.group(2)), -1

    def render_progress(self, st: dict) -> None:
        if not st.get("total"):
            return
        i, n, frac = st.get("idx", 1), st["total"], st.get("frac", 0.0)
        status = st.get("status", "")
        sp = st.get("speed")
        s = Text()
        cells = [("TRACK", f"{i}/{n}"),
                 ("THIS TRACK", f"{frac:.0%}" if status == "downloading" else status or "-"),
                 ("SPEED", f"{sp / MiB:.2f} MiB/s" if sp and status == "downloading" else "-"),
                 ("ETA", fmt_eta(st.get("eta")) if status == "downloading" else "-")]
        for label, val in cells:
            s.append(label + " ", style="dim")
            s.append(val, style="bold #00ffa3")
            s.append("    ")
        self.query_one("#stats", Static).update(s)
        if st.get("title"):
            self.query_one("#track", Static).update(("▶ " if self.mp4 else "♪ ") + st["title"])
        self.query_one("#bar", ProgressBar).update(total=100, progress=((i - 1) + frac) / n * 100)

    def render_now(self, now: float, since: float, st: dict) -> None:
        t = Text()
        if since <= STALE:
            t.append(SPIN[self.frame % len(SPIN)] + " ", style="bold #00ffa3")
            t.append(self.activity_text)
            t.append(f"   {clock(now - self.started)}", style="dim")
        else:
            color = "#ffb020" if since < 10 else "#ff8c42" if since < 20 else "#ff4d6d"
            t.append(f"⚠ nothing new for {since:.1f}s", style=f"bold {color}")
            t.append(f" · last: {self.last_msg[:70]}", style=color)
            status = st.get("status", "")
            lm = self.last_msg
            if "loading yt-dlp" in lm:
                hint = "Python is importing yt-dlp (one-time per launch; up to ~15s on a cold disk)"
            elif "jsc:deno" in lm or "challenge" in lm.lower():
                hint = "Deno is solving YouTube's JS challenge (normally 1-5s)"
            elif "cookies" in lm.lower():
                hint = "reading browser cookies (close the browser if this hangs)"
            elif status.startswith("ffmpeg"):
                hint = "ffmpeg is working on the CPU; output file size isn't changing"
            elif since >= 20:
                hint = "connection looks stuck: yt-dlp gives up on it at 20s and retries (up to 10x) · c to cancel"
            elif status == "downloading":
                hint = "no bytes arriving · auto-retry kicks in at 20s"
            else:
                hint = "waiting for YouTube to answer"
            t.append(f" · {hint}", style="italic " + color)
        self.query_one("#now", Static).update(t)

    def render_diag(self, now: float, since: float, st: dict) -> None:
        sep = ("  │  ", "dim")
        t = Text()
        alive = self.worker_thread is not None and self.worker_thread.is_alive()
        parts = [("elapsed", clock(now - self.started) if self.started else "--:--"),
                 ("last event", f"{since:.1f}s ago")]
        if st.get("size"):
            parts.append(("bytes", f"{st.get('got', 0) / MiB:.1f}/{st['size'] / MiB:.1f} MiB"))
        if st.get("fragc"):
            parts.append(("fragment", f"{st.get('frag') or 0}/{st['fragc']}"))
        parts += [("retries", str(self.retries)), ("stage", st.get("status") or ("serving" if self.server else "idle")),
                  ("worker", "● running" if alive else "○ idle")]
        if self.watch and self.watch.exists() and self.busy and not self.server:
            parts.append(("writing", f"{self.watch.name[:40]} {self.watch_size / MiB:.1f} MiB"))
        if self.server:
            parts.append(("server", f"0.0.0.0:{self.server.port} · {self.http_reqs} request(s)"))
        for k, (label, val) in enumerate(parts):
            if k:
                t.append(*sep)
            t.append(label + " ", style="dim")
            stale = label == "last event" and since > STALE and self.busy and not self.server
            t.append(val, style="bold #ff4d6d" if stale else "bold")
        self.query_one("#diag", Static).update(t)

    # ── small helpers ──
    def set_phase(self, i: int) -> None:
        t = Text()
        for k, name in enumerate(PHASES):
            on = k <= i
            t.append(("● " if on else "○ ") + name, style=("bold " + lerp_color(k / 3)) if on else "dim")
            if k < len(PHASES) - 1:
                t.append("  ──  ", style=lerp_color(k / 3) if k < i else "dim")
        self.query_one("#phase", Static).update(t)

    def set_mode(self, mp4: bool) -> None:
        self.mp4 = mp4
        self.query_one("#mp3").set_class(not mp4, "-on")
        self.query_one("#mp4").set_class(mp4, "-on")

    def log_line(self, text: str, style: str = "") -> None:
        self.query_one("#log", RichLog).write(Text(text, style=style))

    def lock(self, locked: bool) -> None:
        for w in ("#url", "#mp3", "#mp4", "#cookies", "#start"):
            self.query_one(w).disabled = locked

    # ── input handling ──
    def on_input_submitted(self, _) -> None:
        self.begin()

    def on_button_pressed(self, e: Button.Pressed) -> None:
        if e.button.id in ("mp3", "mp4"):
            self.set_mode(e.button.id == "mp4")
        else:
            self.begin()

    def action_mode(self) -> None:
        if not self.busy:
            self.set_mode(not self.mp4)
            self.notify(f"Mode: {'MP4 video' if self.mp4 else 'MP3 audio'}", timeout=1.5)

    def action_cookie(self) -> None:
        if not self.busy:
            self.cookie_i = (self.cookie_i + 1) % len(COOKIES)
            self.query_one("#cookies", Select).value = COOKIES[self.cookie_i][0]
            self.notify(f"Cookies: {COOKIES[self.cookie_i][1]}", timeout=1.5)

    def action_details(self) -> None:
        d = self.query_one("#details")
        d.display = not d.display

    def action_cancel(self) -> None:
        if self.busy and not self.server and not self.cancel:
            self.cancel = True
            self.push("stage", "cancelling... (stops at the next data chunk, at most ~20s)")
            self.notify("Cancelling... finished tracks are kept.", timeout=3)

    def action_new(self) -> None:
        if self.busy and self.server:  # serving -> start over
            self.server.httpd.shutdown()
            self.push("http", "server stopped")
            self.server = None
            self.phone_state = ""
            self.busy = False
            self.started = 0.0
            self.lock(False)
            self.query_one("#serve").display = False
            self.query_one("#url", Input).value = ""
            self.query_one("#url", Input).focus()
            self.set_phase(-1)
            self.query_one("#now", Static).update(Text("Paste another link.", style="dim"))

    def begin(self) -> None:
        url = self.query_one("#url", Input).value.strip()
        if self.busy:
            return
        if not url:
            self.notify("Paste a YouTube link first.", severity="warning", timeout=2)
            return
        self.busy, self.cancel = True, False
        self.started = self.last_t = time.monotonic()
        self.stats.clear()
        self.retries, self.watch, self.http_reqs = 0, None, 0
        self.activity_text = "starting..."
        self.lock(True)
        self.screen.set_focus(None)  # so hotkeys work instead of typing
        for w in ("#serve", "#err"):
            self.query_one(w).display = False
        self.query_one("#log", RichLog).clear()
        self.query_one("#stats", Static).update("")
        self.query_one("#track", Static).update("")
        self.query_one("#bar", ProgressBar).update(total=None)  # pulses until bytes flow
        self.job(url, self.mp4, self.query_one("#cookies", Select).value or None)

    # ── worker ──
    @work(thread=True, exclusive=True)
    def job(self, url: str, mp4: bool, browser: str | None) -> None:
        self.worker_thread = threading.current_thread()
        ui, ev = self.call_from_thread, self.push
        ev("stage", f"[ytphone] job: {url} · {'MP4' if mp4 else 'MP3'} · cookies {browser or 'off'}")
        ui(self.set_phase, 0)
        ev("raw", "[ffmpeg] looking for ffmpeg...")
        ff = CACHE.get("ffmpeg") or ensure_ffmpeg(lambda m: ev("stage", m))
        if not ff:
            ui(self.fail, "ffmpeg is missing")
            return
        ev("raw", f"[ffmpeg] using {ff}")
        ev("stage", "asking YouTube about this link...")
        try:
            files, skipped, title, is_pl, out_dir = download(
                url, mp4, browser, ff, ev, self.stats, lambda: self.cancel)
        except Exception as e:
            ui(self.fail, clean(str(e)))
            return
        if self.cancel:
            ui(self.fail, "Cancelled", [s for s in skipped if s != "Cancelled"])
            return
        if not files:
            ui(self.fail, skipped[0] if skipped else "Nothing could be downloaded", skipped)
            return
        ui(self.set_phase, 2)
        self.stats["status"] = "packing"
        ev("stage", f"[zip] packing {len(files)} file(s) into a zip..." if is_pl else "getting the file ready...")
        path = package(files, is_pl, out_dir, ev)
        if ip := CACHE.get("ip"):
            ev("raw", f"[net] LAN address (Wi-Fi adapter, looked up at startup): {ip}")
        else:
            ip = quick_ip()
            ev("raw", f"[net] adapter lookup still running; using default-route address {ip}")
        self.server = Server(path, lambda m: ev("http", m))
        ev("raw", f"[http] serving {path.name} on 0.0.0.0:{self.server.port}")
        ui(self.serving, f"http://{ip}:{self.server.port}/{quote(path.name)}", path, len(files), skipped)

    def fail(self, msg, skipped=()) -> None:
        short, tip = friendly(msg)
        self.query_one("#errmsg", Static).update("✗ " + short)
        tip = tip or "Check the link and press Enter to try again."
        self.query_one("#errtip", Static).update("→ " + tip)
        self.query_one("#errraw", Static).update(msg if msg != short else "")
        self.query_one("#err").display = True
        self.query_one("#bar", ProgressBar).update(total=100, progress=0)
        self.busy = False
        self.lock(False)
        self.set_phase(-1)
        self.query_one("#now", Static).update(Text("Fix it up and press Enter to try again.", style="dim"))
        self.query_one("#url", Input).focus()
        self.bell()

    def serving(self, link, path: Path, n, skipped) -> None:
        self.set_phase(3)
        self.stats["status"] = "serving"
        self.query_one("#bar", ProgressBar).update(total=100, progress=100)
        took = clock(time.monotonic() - self.started)
        self.query_one("#now", Static).update(Text(f"✓ done in {took}, ready to send", style="bold #00ffa3"))
        self.query_one("#qr", Static).update(qr_text(link))
        self.query_one("#file", Static).update(
            f"{path.name}\n{path.stat().st_size / MiB:.1f} MiB · {n} file{'s' * (n != 1)}\n"
            f"saved in {path.parent.relative_to(ROOT) if path.is_relative_to(ROOT) else path.parent}")
        self.query_one("#link", Static).update(
            f'[dim]or open[/dim] [bold #00ffa3][link="{link}"]{link}[/link][/]\n'
            "[dim]phone must be on the same Wi-Fi[/dim]")
        self.query_one("#skipped", Static).update(
            f"⚠ skipped {len(skipped)}:\n" + "\n".join(f"  · {friendly(s)[0]}" for s in skipped) if skipped else "")
        self.query_one("#serve").display = True
        self.query_one("#serve").border_subtitle = "n new download · q quit"
        self.call_after_refresh(lambda: self.query_one("#serve").scroll_visible(animate=True))
        self.notify("Ready! Scan the QR code with your phone.", timeout=4)

    def serve_event(self, msg: str) -> None:
        if "completed" in msg:
            self.phone_state = "✓ " + msg.replace(" ✓", "") + " · enjoy!"
            self.query_one("#phone", Static).update(Text(self.phone_state, style="bold #00ffa3"))
            self.notify("Transfer complete ✓", timeout=4)
            self.bell()
        elif "dropped at" in msg:
            self.phone_state = msg
            self.notify("Phone dropped mid-transfer. Tap the link again; it resumes where it stopped.",
                        severity="warning", timeout=5)
        elif "stopped" not in msg:
            self.phone_state = msg


def doctor() -> int:
    """Check everything ytphone depends on. Returns a process exit code."""
    import tempfile
    import urllib.request
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ok = True

    def line(good: bool, label: str, detail: str) -> None:
        nonlocal ok
        ok &= good
        print(f"  {'✓' if good else '✗'} {label:<14} {detail}")

    print(f"ytphone {__version__} · Python {sys.version.split()[0]}\n")
    # `yt-dlp -v` with no URL prints its debug header (versions, JS runtimes) and exits.
    out = subprocess.run([sys.executable, "-m", "yt_dlp", "-v"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    text = out.stdout + out.stderr
    ver = re.search(r"yt-dlp version (\S+)", text)
    line(bool(ver), "yt-dlp", ver.group(1) if ver else "not importable")
    js = re.search(r"JS runtimes: (.+)", text)
    line(bool(js) and "none" not in js.group(1), "JS runtime", js.group(1) if js else "none found (Deno missing)")
    ff = find_ffmpeg()
    line(bool(ff), "ffmpeg", ff or "not found - run: winget install Gyan.FFmpeg (or just start ytphone)")
    ip = lan_ip()
    line(not ip.startswith("127."), "Wi-Fi address", ip)
    try:
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=DOWNLOADS):
            pass
        line(True, "save folder", str(DOWNLOADS))
    except OSError as e:
        line(False, "save folder", f"{DOWNLOADS} not writable ({e})")
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "ytphone test.zip"
        f.write_bytes(os.urandom(256 * 1024))
        srv = Server(f, lambda m: None)
        try:
            body = urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/", timeout=10).read()
            line(body == f.read_bytes(), "local server", f"serving on 0.0.0.0:{srv.port} works")
        except Exception as e:
            line(False, "local server", str(e))
        finally:
            srv.httpd.shutdown()
            srv.httpd.server_close()
    print("\nAll good." if ok else "\nSomething's missing (see ✗ above).")
    return 0 if ok else 1


def main() -> None:
    import argparse
    global DOWNLOADS
    ap = argparse.ArgumentParser(prog="ytphone", description="Download YouTube videos/playlists and beam them "
                                                             "to your phone over Wi-Fi.")
    ap.add_argument("url", nargs="?", help="video/playlist URL (starts immediately)")
    ap.add_argument("--mp4", action="store_true", help="download video (MP4) instead of audio (MP3)")
    ap.add_argument("--cookies", choices=["chrome", "edge", "firefox"], help="use cookies from this browser")
    ap.add_argument("--out", metavar="DIR", help=f"where to save files (default: {DOWNLOADS})")
    ap.add_argument("--doctor", action="store_true", help="check ffmpeg, Deno, network and exit")
    ap.add_argument("--version", action="version", version=f"ytphone {__version__}")
    a = ap.parse_args()
    if a.out:
        DOWNLOADS = Path(a.out).expanduser().resolve()
    if a.doctor:
        sys.exit(doctor())
    app = PhoneApp()
    app.preset = a
    app.run()


if __name__ == "__main__":
    main()
