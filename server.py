"""YT Downloader: run it, use the window that opens. Files are saved to the Downloads folder."""
import html, os, socket, subprocess, sys, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import deno, imageio_ffmpeg, yt_dlp
from yt_dlp.utils import Popen  # hides the console window of child processes on Windows

PORT = 8765
ORIGIN = f"127.0.0.1:{PORT}"
CONF = Path.home() / ".ytdownloader"  # remembers the chosen save folder between launches
window = None  # the native window, when there is one (it owns the folder picker)
QUALITIES = {"2160", "1440", "1080", "720", "480"}
FORMATS = {"mp4", "mkv", "mp3", "m4a"}
# H.264 encoders to try in order: the graphics chip first (many times faster), software last (always works)
ENCODERS = {"darwin": ["h264_videotoolbox"], "win32": ["h264_nvenc", "h264_qsv", "h264_amf"]}.get(sys.platform, ["h264_nvenc"]) + ["libx264"]

PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>YT Downloader</title>
<style>
body{font:16px system-ui;max-width:560px;margin:8vh auto;padding:0 16px}
input,select,button,progress{font:inherit;box-sizing:border-box;width:100%;margin:4px 0 12px}
input,select,button{padding:10px} button{cursor:pointer} progress{height:18px} small{color:#555}
</style>
<h1>YT Downloader</h1>
<form id=f>
<label for=url>Video link (YouTube, Instagram, Pinterest, TikTok, X, Facebook and most other sites)</label>
<input id=url name=url type=url required autofocus placeholder="Paste a link and press Enter">
<label for=fmt>Format</label>
<select id=fmt name=fmt><option value=mp4>MP4 video (works in Premiere Pro)<option value=mkv>MKV video (original, for VLC)<option value=mp3>MP3 audio<option value=m4a>M4A audio</select>
<label for=q>Max video quality</label>
<select id=q name=q><option value=2160 selected>4K (2160p)<option value=1440>1440p<option value=1080>1080p (fastest)<option value=720>720p<option value=480>480p</select>
<label for=dir>Save to</label>
<input id=dir name=dir required value="{{DIR}}">
<button type=button id=pick>Choose folder</button>
<small>MP4 above 1080p is converted after downloading so it opens in Premiere Pro. That step takes extra time.</small>
<button id=go>Download</button>
</form>
<div id=stage></div>
<progress id=bar max=100 hidden aria-labelledby=stage></progress>
<p id=msg role=status></p>
<script>
pick.onclick = async () => { const d = await (await fetch("/pick")).text(); if (d) dir.value = d; };
f.onsubmit = async e => {
  e.preventDefault(); go.disabled = true; msg.textContent = ""; bar.hidden = false; bar.removeAttribute("value");
  let last = "Failed: the app stopped responding. Close it and open it again.", buf = "";
  try {
    const r = await fetch("/download?" + new URLSearchParams(new FormData(f)));
    const rd = r.body.pipeThrough(new TextDecoderStream()).getReader();
    for (;;) {
      const {value, done} = await rd.read();
      if (done) break;
      const lines = (buf + value).split("\\n"); buf = lines.pop();
      for (const l of lines) {
        const [p, pct, label] = l.split("\\t");
        if (p !== "P") { if (l) last = l; continue; }
        stage.textContent = label + (pct ? " " + Math.round(pct) + "%" : "");
        if (pct) bar.value = pct; else bar.removeAttribute("value");
      }
    }
    if (buf) last = buf;
  } catch {}
  bar.hidden = true; stage.textContent = ""; msg.textContent = last; go.disabled = false;
};
</script>"""


def save_dir():
    try:
        d = Path(CONF.read_text(encoding="utf-8").strip())
        if d.is_dir():
            return d
    except OSError:
        pass
    return Path.home() / "Downloads"


def ok_url(url):
    u = urlparse(url)
    # any web link is allowed (yt-dlp decides if the site is supported); never local files or option-looking text
    return u.scheme in ("http", "https") and bool(u.hostname)


def ytdlp_args(url, q, fmt, out):
    if fmt in ("mp3", "m4a"):
        kind = ["-x", "--audio-format", fmt]
    elif fmt == "mp4":  # prefer H.264/AAC (native up to 1080p, no conversion); above that convert() fixes the codec
        kind = ["-S", f"res:{q},hdr:sdr,vcodec:h264,acodec:aac", "--merge-output-format", "mp4"]
    else:
        kind = ["-S", f"res:{q}", "--merge-output-format", "mkv"]
    return ["--no-playlist", "--no-colors", "--force-overwrites",
            "--ffmpeg-location", imageio_ffmpeg.get_ffmpeg_exe(),
            "--js-runtimes", f"deno:{deno.find_deno_bin()}",
            "-o", os.path.join(str(out).replace("%", "%%"), "%(title).100s.%(ext)s"), *kind, "--", url]


def convert(path, info, step):
    """Re-encode in place to H.264/AAC when needed: Premiere Pro can't import AV1, VP9 or Opus."""
    v_ok = (info.get("vcodec") or "").startswith("avc1")
    a_ok = (info.get("acodec") or "").startswith("mp4a")
    if v_ok and a_ok:
        return
    dur = info.get("duration") or 0
    rate = "45M" if (info.get("height") or 0) > 1440 else "20M"
    tmp = path + ".h264.mp4"
    err = ""
    for enc in ["copy"] if v_ok else list(ENCODERS):
        quality = [] if enc == "copy" else ["-pix_fmt", "yuv420p"] + (
            ["-preset", "veryfast", "-crf", "20"] if enc == "libx264" else ["-b:v", rate])
        p = Popen([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-v", "error", "-nostats", "-progress", "pipe:1", "-i", path,
                   "-c:v", enc, *quality, "-c:a", "copy" if a_ok else "aac", tmp],
                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            step("Converting for Premiere Pro")
            for line in p.stdout:
                key, _, val = line.strip().partition("=")
                if key == "out_time_us" and val.isdigit() and dur:
                    step("Converting for Premiere Pro", min(int(val) / 1e6 / dur * 100, 100))
            err = p.stderr.read()
            if p.wait() == 0:
                os.replace(tmp, path)
                return
        finally:  # page closed or encoder failed: don't leave ffmpeg or a half file behind
            if p.poll() is None:
                p.kill()
            Path(tmp).unlink(missing_ok=True)
        if enc in ENCODERS and enc != "libx264":
            ENCODERS.remove(enc)  # this machine can't use it: skip it next time
    raise RuntimeError("conversion failed: " + err[-300:])


def download(url, q, fmt, out, send):
    def step(label, pct=None):  # "P<tab>percent<tab>label" lines drive the page's progress bar
        send(f"P\t{'' if pct is None else f'{pct:.1f}'}\t{label}")

    def hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            kind = "audio" if d["info_dict"].get("vcodec") in (None, "none") else "video"
            step(f"Downloading {kind}", d.get("downloaded_bytes", 0) / total * 100 if total else None)
        elif d["status"] == "finished":
            step("Finishing")

    class Log:
        debug = warning = error = staticmethod(send)

    step("Getting video info")
    opts = yt_dlp.parse_options(ytdlp_args(url, q, fmt, out)).ydl_opts
    # CLI options default to swallowing errors; make them raise so failures are reported
    with yt_dlp.YoutubeDL({**opts, "ignoreerrors": False, "noprogress": True, "logger": Log, "progress_hooks": [hook]}) as ydl:
        info = ydl.extract_info(url, download=True)
    if fmt == "mp4":
        for item in info.get("entries") or [info]:  # an Instagram post can hold several videos
            convert(item["requested_downloads"][0]["filepath"], item, step)
    info = (info.get("entries") or [info])[0]
    # say what was actually saved: a video without a 4K version comes out smaller than asked
    return f"{info.get('width')}x{info['height']} video" if fmt in ("mp4", "mkv") and info.get("height") else "audio"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # only our own page may call us: blocks other websites (CSRF) and DNS rebinding
        if self.headers.get("Host") != ORIGIN or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return self.reply(403, "Forbidden")
        u = urlparse(self.path)
        if u.path == "/":
            return self.reply(200, PAGE.replace("{{DIR}}", html.escape(str(save_dir()))), "text/html; charset=utf-8")
        if u.path == "/pick":  # native folder picker; empty answer when cancelled or there is no window
            import webview
            picked = window.create_file_dialog(webview.FOLDER_DIALOG) if window else None
            return self.reply(200, picked[0] if picked else "")
        if u.path != "/download":
            return self.reply(404, "Not found")
        qs = parse_qs(u.query)
        url, q, fmt, out = (qs.get(k, [d])[0] for k, d in (("url", ""), ("q", "2160"), ("fmt", "mp4"), ("dir", str(save_dir()))))
        if not ok_url(url) or q not in QUALITIES or fmt not in FORMATS:
            return self.reply(400, "Failed: need a web link starting with http, a valid quality and a valid format.")
        if not os.path.isdir(out):
            return self.reply(400, "Failed: that folder does not exist. Choose another one.")
        CONF.write_text(out, encoding="utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

        def send(line):
            self.wfile.write((line + "\n").encode())
            self.wfile.flush()

        try:
            send(f"Done. Saved {download(url, q, fmt, out, send)} to {out}")
        except ConnectionError:
            pass  # page was closed: nothing left to report to
        except (Exception, SystemExit) as e:  # SystemExit: yt-dlp's option parser exits on bad options
            why = str(e) or repr(e)
            if "instagram" in url and ("login" in why.lower() or "empty media response" in why.lower()):
                why = "Instagram only shows this post to logged-in users, so the app cannot download it."
            elif "Unsupported URL" in why:
                why = "This site is not supported, or this page has no video the app can find."
            elif "DRM" in why:
                why = "This video is copy-protected (DRM), so it cannot be downloaded."
            elif "not a bot" in why:
                why = "YouTube is asking this network to prove it is not a bot. Wait a while and try again."
            try:
                send(f"Failed: {why}")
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
    assert ok_url("https://www.instagram.com/reel/abc/") and ok_url("https://in.pinterest.com/pin/1/") and ok_url("https://pin.it/abc")
    assert ok_url("https://vimeo.com/1") and ok_url("http://example.org/v.mp4")
    assert not ok_url("--exec=rm") and not ok_url("file:///etc/passwd") and not ok_url("https:///nohost") and not ok_url("ftp://a/b")
    assert "-x" in ytdlp_args("u", "720", "mp3", ".") and "res:720" in ytdlp_args("u", "720", "mkv", ".")
    assert "vcodec:h264" in ytdlp_args("u", "2160", "mp4", ".")[-5] and ENCODERS[-1] == "libx264"
    assert ytdlp_args("u", "720", "mp4", "a%b")[ytdlp_args("u", "720", "mp4", "a%b").index("-o") + 1].startswith("a%%b")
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
        window = webview.create_window("YT Downloader", page, width=640, height=860)
        webview.start()  # returns when the window is closed, which quits the app
