"""Build the app for the OS this runs on: pip install -r requirements.txt pyinstaller pillow && python build.py"""
import os
import sys

import deno
import PyInstaller.__main__

PyInstaller.__main__.run([
    "server.py", "--noconfirm", "--windowed", "--name", "YTDownloader",
    "--icon", "icon.png",  # PyInstaller converts it to .ico/.icns using Pillow
    # macOS gets a normal .app folder (fast start); elsewhere one file that is easy to share
    "--onedir" if sys.platform == "darwin" else "--onefile",
    "--collect-all", "yt_dlp_ejs", "--collect-all", "imageio_ffmpeg",
    "--add-binary", f"{deno.find_deno_bin()}{os.pathsep}bin",  # deno.find_deno_bin() looks in <bundle>/bin
    *sys.argv[1:],  # extra PyInstaller options, e.g. --distpath dist-new while the app in dist/ is open
])
