import os, re, shutil, tempfile
from urllib.parse import urlparse, unquote
from flask import Flask, request, jsonify, send_file, render_template, Response, stream_with_context
import requests
import yt_dlp

app = Flask(__name__)
HAS_FFMPEG = shutil.which("ffmpeg") is not None
UA = {"User-Agent": "Mozilla/5.0"}


def valid(url):
    p = urlparse(url)
    return p.scheme in ("http", "https") and bool(p.netloc)


def file_name(url, resp):
    cd = resp.headers.get("Content-Disposition", "")
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', cd)
    name = unquote(m.group(1)) if m else os.path.basename(urlparse(url).path)
    return name or "dosya"


@app.get("/")
def index():
    return render_template("index.html", ffmpeg=HAS_FFMPEG)


@app.post("/api/info")
def info():
    url = (request.get_json(silent=True) or {}).get("url", "").strip()
    if not valid(url):
        return jsonify(error="Geçerli bir http(s) bağlantısı gir."), 400
    # 1) video / ses sitesi mi?
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "noplaylist": True}) as y:
            d = y.extract_info(url, download=False)
        heights = sorted({f["height"] for f in d.get("formats", [])
                          if f.get("height") and f.get("vcodec") not in (None, "none")}, reverse=True)
        return jsonify(kind="media", title=d.get("title"), thumb=d.get("thumbnail"),
                       duration=d.get("duration"), heights=heights)
    except Exception:
        pass
    # 2) düz dosya bağlantısı mı?
    try:
        r = requests.get(url, headers=UA, stream=True, timeout=10, allow_redirects=True)
        r.close()
        if r.status_code >= 400:
            raise ValueError
        if "text/html" in r.headers.get("Content-Type", ""):
            return jsonify(error="Bu bir video ya da dosya değil, normal bir web sayfası. "
                                 "Gizli/korumalı hesaplar, giriş gerektiren veya silinmiş içerikler indirilemez."), 422
        return jsonify(kind="file", title=file_name(url, r),
                       size=int(r.headers.get("Content-Length", 0)) or None,
                       type=r.headers.get("Content-Type", ""))
    except Exception:
        return jsonify(error="Bu bağlantıdan indirilebilir bir şey bulunamadı."), 422


@app.get("/api/download")
def download():
    url = request.args.get("url", "")
    mode = request.args.get("mode", "file")
    height = request.args.get("height", "")
    if not valid(url):
        return "Geçersiz bağlantı", 400

    if mode == "file":
        r = requests.get(url, headers=UA, stream=True, timeout=15, allow_redirects=True)
        if "text/html" in r.headers.get("Content-Type", ""):
            r.close()
            return "Bu bağlantı bir dosya değil, bir web sayfası.", 400
        name = file_name(url, r)
        headers = {"Content-Disposition": f'attachment; filename*=UTF-8\'\'{requests.utils.quote(name)}'}
        if r.headers.get("Content-Length"):
            headers["Content-Length"] = r.headers["Content-Length"]
        return Response(stream_with_context(r.iter_content(65536)),
                        content_type=r.headers.get("Content-Type", "application/octet-stream"),
                        headers=headers)

    tmp = tempfile.mkdtemp()
    opts = {"quiet": True, "noplaylist": True, "outtmpl": os.path.join(tmp, "%(title).150B.%(ext)s")}
    if mode == "audio":
        opts["format"] = "bestaudio/best"
        if HAS_FFMPEG:
            opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
    else:
        h = f"[height<={height}]" if height.isdigit() else ""
        opts["format"] = (f"bestvideo{h}+bestaudio/best{h}" if HAS_FFMPEG else f"best{h}/best")
        if HAS_FFMPEG:
            opts["merge_output_format"] = "mp4"
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            y.extract_info(url, download=True)
        path = os.path.join(tmp, os.listdir(tmp)[0])
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return f"İndirme başarısız: {e}", 500
    resp = send_file(path, as_attachment=True)
    resp.call_on_close(lambda: shutil.rmtree(tmp, ignore_errors=True))
    return resp


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=True)
