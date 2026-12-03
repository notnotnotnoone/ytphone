"""Offline tests: no network, no YouTube. Run with `uv run pytest`."""
import os
import socket
import time
import urllib.request
import zipfile
from pathlib import Path

import pytest

import ytphone


# ── naming ──
@pytest.mark.parametrize("raw, expected", [
    ("My Playlist", "My Playlist"),
    ('AC/DC: "Live" <2024>?', "AC-DC- -Live- -2024"),
    ("  lots   of   space  ", "lots of space"),
    ("trailing dots...", "trailing dots"),
    ("???", "Untitled"),
    ("", "Untitled"),
])
def test_safe(raw, expected):
    assert ytphone.safe(raw) == expected


# ── error translation ──
@pytest.mark.parametrize("raw, short", [
    ("[youtube] abcdefghijk: Sign in to confirm you’re not a bot", "YouTube bot-check  (abcdefghijk)"),
    ("[youtube] abcdefghijk: Private video. Sign in if you've been granted access", "Private video  (abcdefghijk)"),
    ("[youtube] abcdefghijk: Video unavailable", "Video unavailable or deleted  (abcdefghijk)"),
    ("[generic] 'hello' is not a valid URL", "That doesn't look like a YouTube link"),
    ("[youtube] abcdefghijk: The uploader has not made this video available in your country",
     "Region-locked  (abcdefghijk)"),
    ("Cancelled", "Cancelled"),
])
def test_friendly(raw, short):
    assert ytphone.friendly(raw)[0] == short


def test_friendly_unknown_passes_through():
    assert ytphone.friendly("[foo] something odd happened") == ("something odd happened", "")


def test_collector_strips_ansi_and_prefix():
    events = []
    c = ytphone.Collector(lambda k, m: events.append((k, m)))
    c.error("\x1b[0;31mERROR:\x1b[0m [youtube] x: boom")
    c.error("\x1b[0;31mERROR:\x1b[0m [youtube] x: boom")  # duplicates collapse
    c.warning("WARNING: careful")
    assert c.errors == ["[youtube] x: boom"]
    assert events == [("skip", "[youtube] x: boom"), ("warn", "careful")]


def test_activity():
    assert ytphone.activity("[ExtractAudio] Destination: a.mp3") == "converting to MP3..."
    assert ytphone.activity("[youtube] abc: Downloading webpage") == "talking to YouTube..."
    assert ytphone.activity("plain text") == "plain text"


# ── QR ──
def test_qr_is_square_block_art():
    rows = ytphone.qr_text("http://192.168.1.50:8080/My%20Playlist.zip").splitlines()
    assert len({len(r) for r in rows}) == 1             # all rows equal width
    assert len(rows) * 2 >= len(rows[0])                # half-block rows: ~square
    assert set("".join(rows)) <= set(" ▀▄█")


# ── packaging ──
def test_package_zip_is_stored_and_named_after_folder(tmp_path):
    folder = tmp_path / "Audio" / "My Playlist"
    folder.mkdir(parents=True)
    files = []
    for i in (1, 2):
        f = folder / f"0{i} - Song {i}.mp3"
        f.write_bytes(os.urandom(1000))
        files.append(str(f))
    zp = ytphone.package(files, True, folder, lambda k, m: None)
    assert zp == tmp_path / "Audio" / "My Playlist.zip"
    with zipfile.ZipFile(zp) as z:
        assert sorted(z.namelist()) == ["01 - Song 1.mp3", "02 - Song 2.mp3"]
        assert all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist())


def test_package_single_returns_file(tmp_path):
    f = tmp_path / "Song.mp3"
    f.write_bytes(b"x")
    assert ytphone.package([str(f)], False, tmp_path, lambda k, m: None) == f


# ── HTTP server ──
@pytest.fixture
def served(tmp_path):
    f = tmp_path / "Mix – 2026 ✓.zip"     # non-ASCII name on purpose
    data = os.urandom(3 * ytphone.MiB + 123)
    f.write_bytes(data)
    events = []
    srv = ytphone.Server(f, events.append)
    yield f"http://127.0.0.1:{srv.port}/", data, events
    srv.httpd.shutdown()
    srv.httpd.server_close()


def test_server_full_download(served):
    url, data, events = served
    r = urllib.request.urlopen(url)
    assert r.status == 200
    assert int(r.headers["Content-Length"]) == len(data)
    assert r.headers["Content-Disposition"].startswith("attachment;")
    assert "filename*=UTF-8''" in r.headers["Content-Disposition"]
    assert r.read() == data
    time.sleep(0.1)
    assert events[-1].endswith("completed ✓")


def test_server_head(served):
    url, data, _ = served
    r = urllib.request.urlopen(urllib.request.Request(url, method="HEAD"))
    assert r.status == 200 and int(r.headers["Content-Length"]) == len(data)
    assert r.headers["Accept-Ranges"] == "bytes"


def test_server_resume_range(served):
    url, data, _ = served
    r = urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=1000-"}))
    assert r.status == 206
    assert r.headers["Content-Range"] == f"bytes 1000-{len(data) - 1}/{len(data)}"
    assert r.read() == data[1000:]


def test_server_suffix_range(served):
    url, data, _ = served
    r = urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=-500"}))
    assert r.status == 206 and r.read() == data[-500:]


def test_server_bad_range_and_404(served):
    url, data, _ = served
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={len(data) + 5}-"}))
    assert e.value.code == 416
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(url + "other.zip")
    assert e.value.code == 404


def test_server_reports_browser_handoff(served):
    url, _, events = served
    port = int(url.rsplit(":", 1)[1].strip("/"))
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
    s.recv(100)
    s.close()
    for _ in range(50):
        if any("closed its first connection" in e for e in events):
            break
        time.sleep(0.1)
    assert any("closed its first connection" in e for e in events)


# ── TUI ──
async def test_tui_starts_and_hotkeys_work():
    app = ytphone.PhoneApp()
    async with app.run_test(size=(110, 50)) as pilot:
        await pilot.pause()
        assert app.query_one("#url").has_focus
        app.screen.set_focus(None)
        await pilot.press("f2")
        assert app.mp4 is True
        await pilot.press("f3")
        assert app.query_one("#cookies").value == "chrome"
        await pilot.press("d")
        assert app.query_one("#details").display is False


def test_default_downloads_in_checkout():
    assert ytphone.default_downloads() in (Path(os.environ["YTPHONE_DIR"]) if "YTPHONE_DIR" in os.environ
                                           else ytphone.ROOT / "downloads",)
