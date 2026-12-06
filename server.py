"""YT Downloader: run it, use the page that opens. Files are saved to the Downloads folder."""
import os, socket, sys, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import deno, imageio_ffmpeg, yt_dlp

PORT = 8765
ORIGIN = f"127.0.0.1:{PORT}"
OUT = Path.home() / "Downloads"
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
QUALITIES = {"2160", "1440", "1080", "720", "480"}
FORMATS = {"mp4", "mkv", "mp3", "m4a"}

PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>YT Downloader</title>
<style>
body{font:16px system-ui;max-width:560px;margin:12vh auto;padding:0 16px}
input,select,button{font:inherit;padding:10px;box-sizing:border-box;width:100%;margin:4px 0 12px}
button{cursor:pointer} pre{white-space:pre-wrap;color:#555}
</style>
<h1>YT Downloader</h1>
<form id=f>
<label for=url>YouTube link</label>
<input id=url name=url type=url required placeholder="https://www.youtube.com/watch?v=...">
<label for=fmt>Format</label>
<select id=fmt name=fmt><option value=mp4>MP4 video (H.264, works in Premiere Pro)<option value=mkv>MKV video (original, fastest, for VLC)<option value=mp3>MP3 audio<option value=m4a>M4A audio</select>
<label for=q>Max video quality</label>
<select id=q name=q><option value=2160>4K (2160p)<option value=1440>1440p<option value=1080>1080p<option value=720>720p<option value=480>480p</select>
<p>MP4 above 1080p is converted after downloading, which can take several minutes.</p>
<button id=go>Download</button>
</form>
<p id=msg role=status></p><pre id=log></pre>
<script>
f.onsubmit = async e => {
  e.preventDefault(); go.disabled = true; msg.textContent = "Downloading…"; log.textContent = "";
  let last = "Failed: the app is not running.";
  try {
    const r = await fetch("/download?" + new URLSearchParams(new FormData(f)));
    const rd = r.body.pipeThrough(new TextDecoderStream()).getReader();
    for (;;) {
      const {value, done} = await rd.read();
      if (done) break;
      last = value.trim().split("\\n").pop() || last;
      log.textContent = last;
    }
  } catch {}
  msg.textContent = last; log.textContent = ""; go.disabled = false;
};
</script>"""


def ok_url(url):
    u = urlparse(url)
    return u.scheme in ("http", "https") and u.hostname in HOSTS


def ytdlp_args(url, q, fmt):
    if fmt in ("mp3", "m4a"):
        kind = ["-x", "--audio-format", fmt]
    elif fmt == "mp4" and int(q) > 1080:
        # above 1080p YouTube only has AV1/VP9, which Premiere Pro can't import: convert to H.264/AAC
        # shortcut: always converts and shows no progress while converting; check the codec first if that gets annoying
        kind = ["-S", f"res:{q},hdr:sdr", "--merge-output-format", "mkv", "--recode-video", "mp4", "--postprocessor-args",
                "VideoConvertor:-c:v libx264 -preset veryfast -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k"]
    elif fmt == "mp4":  # H.264/AAC exists natively up to 1080p: no conversion needed
        kind = ["-S", f"res:{q},vcodec:h264,acodec:aac", "--merge-output-format", "mp4"]
    else:
        kind = ["-S", f"res:{q}", "--merge-output-format", "mkv"]
    return ["--no-playlist", "--newline", "--no-colors", "--force-overwrites",
            "--ffmpeg-location", imageio_ffmpeg.get_ffmpeg_exe(),
            "--js-runtimes", f"deno:{deno.find_deno_bin()}",
            "-o", str(OUT / "%(title).100s.%(ext)s"), *kind, "--", url]


class Log:  # yt-dlp logger that streams every line to the browser
    def __init__(self, out):
        self.out = out

    def debug(self, m):
        self.out.write((m + "\n").encode())
        self.out.flush()

    warning = debug

    def error(self, m):
        self.err = m
        self.debug(m)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # only our own page may call us: blocks other websites (CSRF) and DNS rebinding
        if self.headers.get("Host") != ORIGIN or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return self.reply(403, "Forbidden")
        u = urlparse(self.path)
        if u.path == "/":
            return self.reply(200, PAGE, "text/html; charset=utf-8")
        if u.path != "/download":
            return self.reply(404, "Not found")
        qs = parse_qs(u.query)
        url, q, fmt = (qs.get(k, [d])[0] for k, d in (("url", ""), ("q", "2160"), ("fmt", "mp4")))
        if not ok_url(url) or q not in QUALITIES or fmt not in FORMATS:
            return self.reply(400, "Failed: need a YouTube link, a valid quality and a valid format.")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        log = Log(self.wfile)
        try:
            parsed = yt_dlp.parse_options(ytdlp_args(url, q, fmt))
            with yt_dlp.YoutubeDL({**parsed.ydl_opts, "logger": log}) as ydl:
                failed = ydl.download(parsed.urls)  # CLI options make yt-dlp return a code instead of raising
            log.debug(f"Failed: {getattr(log, 'err', 'unknown error')}" if failed else f"Done. Saved to {OUT}")
        except ConnectionError:
            pass  # page was closed: nothing left to report to
        except (Exception, SystemExit) as e:  # SystemExit: yt-dlp's option parser exits on bad options
            try:
                log.debug(f"Failed: {e!r}")
            except ConnectionError:
                pass

    def reply(self, code, body, ctype="text/plain; charset=utf-8"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    assert ok_url("https://youtu.be/abc") and ok_url("https://www.youtube.com/watch?v=abc")
    assert not ok_url("--exec=rm") and not ok_url("file:///etc/passwd") and not ok_url("https://evil.com/youtube.com")
    assert "-x" in ytdlp_args("u", "720", "mp3") and "res:720" in ytdlp_args("u", "720", "mkv")
    # windowed builds have no console: give stray prints somewhere to go
    sys.stdout, sys.stderr = sys.stdout or open(os.devnull, "w"), sys.stderr or open(os.devnull, "w")
    page = f"http://{ORIGIN}"
    try:  # already running (second launch): reuse its server
        socket.create_connection(("127.0.0.1", PORT), 0.5).close()
        serving = False
    except OSError:
        threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever, daemon=True).start()
        serving = True
    if "--headless" in sys.argv:
        threading.Event().wait()
    elif sys.platform.startswith("linux"):
        # shortcut: a native window on Linux needs GTK/Qt system packages, so use the browser; bundle them if Linux matters
        webbrowser.open(page)
        if serving:
            threading.Event().wait()
    else:
        import webview
        webview.create_window("YT Downloader", page, width=640, height=720)
        webview.start()  # returns when the window is closed, which quits the app
