"""YT Downloader: run it, use the window that opens. Files are saved to the Downloads folder."""
import html, json, mimetypes, os, re, socket, subprocess, sys, threading, webbrowser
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

PAGE = r"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{{NAME}}</title>
<style>
:root{--bg:#f5f5f6;--field:#fff;--line:rgba(23,23,26,.14);--text:#17171a;--text2:#5a5a63;--muted:#85858e;--accent:{{ACCENT}};--on-accent:{{ON_ACCENT}};
  --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--bg:#161618;--field:#1f1f22;--line:rgba(255,255,255,.12);--text:#ececee;--text2:#a6a6af;--muted:#7a7a84}}
*{box-sizing:border-box}
body{margin:0;padding:32px;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:560px;margin:0 auto}
header{display:flex;align-items:center;gap:12px;margin-bottom:32px}
header img{height:28px;width:auto}
h1{font-size:17px;font-weight:500;margin:0}
header p{margin:0;font-size:13px;color:var(--text2)}
label{display:block;font-size:13px;color:var(--text2);margin-bottom:8px}
input,select,button{font:inherit;color:inherit;height:40px;border-radius:8px;border:1px solid var(--line);background:var(--field);padding:0 12px;min-width:0;
  transition:border-color .12s,background-color .12s}
input:hover,select:hover{border-color:var(--muted)}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
button{cursor:pointer;white-space:nowrap}
button:disabled,select:disabled{opacity:.5;cursor:default}
.row{display:flex;gap:8px}
.row input{flex:1}
#go{background:var(--accent);color:var(--on-accent);border-color:transparent;font-weight:500;padding:0 20px}
#go:active:not(:disabled){transform:scale(.98)}
.hint{font-size:13px;color:var(--muted);margin:8px 0 0}
.options{display:grid;grid-template-columns:1fr 1fr;gap:16px 12px;margin-top:24px}
.options select{width:100%}
.wide{grid-column:1/-1}
#dir{font:13px var(--mono)}
#progress{margin-top:32px;min-height:56px}
.status{display:flex;justify-content:space-between;font-size:13px;color:var(--text2);margin-bottom:8px}
#num{font-family:var(--mono);font-variant-numeric:tabular-nums}
progress{display:block;width:100%;height:4px;border:0;border-radius:2px;background:var(--line);overflow:hidden;appearance:none;-webkit-appearance:none}
progress[hidden]{display:none}
progress::-webkit-progress-bar{background:transparent}
progress::-webkit-progress-value{background:var(--accent);transition:width .2s}
progress::-moz-progress-bar{background:var(--accent)}
progress:not([value])::-webkit-progress-bar{background:linear-gradient(var(--muted),var(--muted)) no-repeat 0/30% 100%}
#msg{margin:0;font-size:14px;overflow-wrap:anywhere}
</style>
<main>
<header>{{LOGO}}<div><h1>{{NAME}}</h1><p>{{TAGLINE}}</p></div></header>
<form id=f>
<label for=url>Video link</label>
<div class=row><input id=url name=url type=url required autofocus placeholder="Paste a link"><button id=go>Download</button></div>
<p class=hint>YouTube, Instagram, Pinterest, TikTok, X, Facebook and most other video sites</p>
<div class=options>
<div><label for=fmt>Format</label>
<select id=fmt name=fmt><option value=mp4>MP4, works in Premiere Pro<option value=mkv>MKV, original quality<option value=mp3>MP3 audio<option value=m4a>M4A audio</select></div>
<div><label for=q>Quality</label>
<select id=q name=q><option value=2160 selected>4K<option value=1440>1440p<option value=1080>1080p, fastest<option value=720>720p<option value=480>480p</select></div>
<div class=wide><label for=dir>Save to</label>
<div class=row><input id=dir name=dir required value="{{DIR}}"><button type=button id=pick>Choose</button></div>
<p class=hint>MP4 above 1080p is converted after downloading so it opens in Premiere Pro, which takes longer</p></div>
</div>
</form>
<div id=progress>
<div class=status><span id=stage></span><span id=num></span></div>
<progress id=bar max=100 hidden aria-labelledby=stage></progress>
<p id=msg role=status></p>
</div>
</main>
<script>
fmt.onchange = () => { q.disabled = fmt.value === "mp3" || fmt.value === "m4a"; };
pick.onclick = async () => { const d = await (await fetch("/pick")).text(); if (d) dir.value = d; };
f.onsubmit = async e => {
  e.preventDefault(); go.disabled = true; msg.textContent = ""; bar.hidden = false; bar.removeAttribute("value");
  let last = "Failed: the app stopped responding. Close it and open it again.", buf = "";
  try {
    const data = new URLSearchParams(new FormData(f)); data.set("q", q.value);
    const r = await fetch("/download?" + data);
    const rd = r.body.pipeThrough(new TextDecoderStream()).getReader();
    for (;;) {
      const {value, done} = await rd.read();
      if (done) break;
      const lines = (buf + value).split("\n"); buf = lines.pop();
      for (const l of lines) {
        const [p, pct, label] = l.split("\t");
        if (p !== "P") { if (l) last = l; continue; }
        stage.textContent = label; num.textContent = pct ? Math.round(pct) + "%" : "";
        if (pct) bar.value = pct; else bar.removeAttribute("value");
      }
    }
    if (buf) last = buf;
  } catch {}
  bar.hidden = true; stage.textContent = num.textContent = ""; msg.textContent = last; go.disabled = false;
};
</script>"""


# Rebranding: put a brand.json next to the app (same keys as below) to change these without rebuilding
BRAND = {"name": "Video Downloader", "tagline": "Save a video from a link", "accent": "#1f5fd1", "logo": ""}


def app_dir():  # the folder the user sees the app in
    if not getattr(sys, "frozen", False):
        return Path(__file__).parent
    exe = Path(sys.executable)
    return exe.parents[3] if sys.platform == "darwin" else exe.parent  # macOS: step out of X.app/Contents/MacOS


def brand():
    b = dict(BRAND)
    try:
        b.update({k: v for k, v in json.loads((app_dir() / "brand.json").read_text(encoding="utf-8")).items()
                  if k in BRAND and isinstance(v, str)})
    except (OSError, ValueError, AttributeError):
        pass  # no file or a broken one: keep the defaults
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", b["accent"]):
        b["accent"] = BRAND["accent"]
    # logo must be a plain image file name sitting next to brand.json
    if not (re.fullmatch(r"[\w.-]+\.(png|jpg|jpeg|svg|webp)", b["logo"]) and (app_dir() / b["logo"]).is_file()):
        b["logo"] = ""
    return b


def on_accent(color):
    """Black or white text, whichever reads better on the brand color."""
    lum = sum(w * (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
              for w, c in zip((0.2126, 0.7152, 0.0722), (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))))
    return "#fff" if lum < 0.18 else "#111"


def render_page():
    b = brand()
    values = {"NAME": html.escape(b["name"]), "TAGLINE": html.escape(b["tagline"]), "ACCENT": b["accent"],
              "ON_ACCENT": on_accent(b["accent"]), "LOGO": '<img src="/logo" alt="">' if b["logo"] else "",
              "DIR": html.escape(str(save_dir()))}
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], PAGE)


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
    return f"{info.get('width')}×{info['height']} video" if fmt in ("mp4", "mkv") and info.get("height") else "audio"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # only our own page may call us: blocks other websites (CSRF) and DNS rebinding
        if self.headers.get("Host") != ORIGIN or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return self.reply(403, "Forbidden")
        u = urlparse(self.path)
        if u.path == "/":
            return self.reply(200, render_page(), "text/html; charset=utf-8")
        if u.path == "/logo" and brand()["logo"]:
            logo = app_dir() / brand()["logo"]
            return self.reply(200, logo.read_bytes(), mimetypes.guess_type(logo.name)[0] or "application/octet-stream")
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
            send(f"Saved {download(url, q, fmt, out, send)} to {out}")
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
        data = body if isinstance(body, bytes) else body.encode()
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
    assert on_accent("#1f5fd1") == "#fff" and on_accent("#ffd400") == "#111" and "{{" not in render_page()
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
        window = webview.create_window(brand()["name"], page, width=640, height=640)
        webview.start()  # returns when the window is closed, which quits the app
