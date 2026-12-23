"""subsnip web: the same downloads in your browser. Runs a small server on this computer only (127.0.0.1)."""
import http.server, json, os, secrets, tempfile, threading, time, urllib.parse, urllib.request
import subsnip

# the one-time KEY (in a private launch file) opens the page once; only that page load gets TOKEN, which the page keeps
# in this address's own browser storage and sends with every API call. No cookies: other local users, programs or
# sites on other ports have no way to get TOKEN.
TOKEN = secrets.token_urlsafe(16)
KEY = {"value": secrets.token_urlsafe(16), "used": False}
JOB = {"state": "idle"}
PREVIEW = {}  # read playlists: id -> (name, rows), so the song picker, the download and "try again" use the same list
QUEUE = []  # downloads waiting their turn: dicts of run_job arguments
COVERS = {}  # Spotify track URI -> small cover URL
PORT = 47321  # fixed, so the browser keeps the theme, settings and history between runs (they're stored per address)
LOCK = threading.Lock()


class WebBoard:
    """Same interface as subsnip.Board, but keeps the state for the page to poll."""

    def __init__(self, total):
        with LOCK:
            JOB.update(total=total, done=0, active={}, finished=[], start=time.monotonic())

    def say(self, text):
        with LOCK:
            JOB["message"] = text

    def stage(self, name, step):
        with LOCK:
            if step is None:  # cancelled before it finished
                JOB["active"].pop(name, None)
            else:
                JOB["active"][name] = step

    def finish(self, name, line):
        with LOCK:
            JOB["active"].pop(name, None)
            JOB["done"] += 1
            JOB["finished"].insert(0, line)

    def close(self):
        pass


def out_dir(name, folder, own_folder):
    return os.path.join(folder, subsnip.safe(name)) if own_folder else folder


def run_queue():
    """Runs queued downloads one after another (one thread at a time)."""
    while True:
        with LOCK:
            if not QUEUE:
                JOB["busy"] = False
                return
            job = QUEUE.pop(0)
            JOB["pid"] = job["pid"]
            JOB["queue"] = [j["name"] for j in QUEUE]
        run_job(**job)
        with LOCK:
            if JOB["state"] == "stopped" and not QUEUE:
                JOB["busy"] = False
                return


def run_job(pid, name, idx, folder, own_folder, workers, bitrate, lyrics):
    subsnip.CANCEL.clear()
    out = out_dir(name, folder, own_folder)
    try:
        rows = [PREVIEW[pid][1][i] for i in idx]
        with LOCK:
            JOB.update(state="running", message="Starting…", finished=[], active={}, done=0, total=len(rows),
                       start=time.monotonic(), out=out, name=name, retry=None)
        failed, limited = subsnip.download(rows, out, name, workers, WebBoard, bitrate, lyrics)
        missing = [i for i in idx if not os.path.exists(subsnip.dest_path(out, PREVIEW[pid][1][i]))]
        skip = subsnip.retag.load_skip(out)
        missing = [i for i in missing if "{} - {}".format(subsnip.retag.row_info(PREVIEW[pid][1][i])[1][0],
                                                          subsnip.retag.row_info(PREVIEW[pid][1][i])[0]) not in skip]
        with LOCK:
            JOB["retry"] = {"id": pid, "songs": missing, "folder": folder, "own_folder": own_folder} if missing else None
        if subsnip.CANCEL.is_set():
            with LOCK:
                return JOB.update(state="stopped", active={},
                                  message=f"Stopped. {JOB['done']} songs finished and kept; start the same download again to get the rest.")
        msg = ("YouTube rate limit hit. Wait an hour and start again; finished songs are kept." if limited else
               f"{len(failed)} not found exactly, listed in failed.txt." if failed else "All songs downloaded.")
        with LOCK:
            JOB.update(state="done", message=msg)
    except Exception as e:  # shown on the page instead of killing the server
        with LOCK:
            JOB.update(state="error", message=str(e))


def list_dirs(path):
    path = os.path.abspath(os.path.expanduser(path or "~"))
    try:
        dirs = sorted((d for d in os.listdir(path) if not d.startswith(".") and os.path.isdir(os.path.join(path, d))), key=str.casefold)
    except OSError as e:
        return {"error": e.strerror or str(e), "path": path}
    return {"path": path, "parent": os.path.dirname(path) if path != os.path.dirname(path) else None, "dirs": dirs}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype="application/json", code=200):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        if ctype == "text/html":  # never inside someone else's frame (clickjacking)
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def key_ok(self):
        k = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("k", [""])[0]
        return not KEY["used"] and secrets.compare_digest(k, KEY["value"])

    def allowed(self):
        # Host check stops DNS rebinding; API calls need TOKEN, which only the page opened with the one-time key received
        if not self.path.startswith("/") or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return False
        if urllib.parse.urlparse(self.path).path.startswith("/api/"):
            return secrets.compare_digest(self.headers.get("X-Token") or "", TOKEN)
        return True  # the page, sound and covers hold no secrets

    def do_GET(self):
        if not self.allowed():
            return self.send({"error": "forbidden"}, code=403)
        url = urllib.parse.urlparse(self.path)
        if url.path == "/":
            token = ""
            if self.key_ok():  # the one launch: hand over TOKEN once
                KEY["used"] = True
                token = TOKEN
            return self.send(PAGE.replace("__TOKEN__", token).replace("__HOME__", json.dumps(os.path.expanduser("~/Music"))), "text/html")
        if url.path == "/done.mp3":
            import subsnip_sound
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            return self.wfile.write(subsnip_sound.DONE_MP3)
        if url.path == "/cover":  # small Spotify cover for the song list (an <img> can't send the token; it only redirects)
            uri = urllib.parse.parse_qs(url.query).get("uri", [""])[0]
            if not subsnip.SPOTIFY.search(uri.replace("spotify:track:", "https://open.spotify.com/track/")):
                return self.send({"error": "bad uri"}, code=400)
            if uri not in COVERS:
                tid = uri.split(":")[-1]
                try:
                    with urllib.request.urlopen(f"https://open.spotify.com/oembed?url=https://open.spotify.com/track/{tid}", timeout=15) as r:
                        COVERS[uri] = json.load(r)["thumbnail_url"]
                except Exception:
                    return self.send({"error": "no cover"}, code=404)
            self.send_response(302)
            self.send_header("Location", COVERS[uri])
            self.send_header("Cache-Control", "max-age=86400")
            return self.end_headers()
        if url.path == "/api/dirs":
            return self.send(list_dirs(urllib.parse.parse_qs(url.query).get("path", [""])[0]))
        if url.path == "/api/status":
            with LOCK:
                j = dict(JOB, active=list(JOB.get("active", {}).items()), finished=JOB.get("finished", [])[:300])
                j["elapsed"] = time.monotonic() - j.pop("start", time.monotonic())
            return self.send(j)
        self.send({"error": "not found"}, code=404)

    def do_POST(self):
        if not self.allowed():
            return self.send({"error": "forbidden"}, code=403)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "{}")
        if self.path == "/api/mkdir":
            target = os.path.join(body["path"], subsnip.safe(body.get("name", "")))
            try:
                os.makedirs(target)
            except OSError as e:
                return self.send({"error": e.strerror or str(e)})
            return self.send(list_dirs(target))
        if self.path == "/api/stop":
            subsnip.CANCEL.set()
            with LOCK:
                QUEUE.clear()
                JOB["queue"] = []
                if JOB["state"] == "running":
                    JOB.update(state="stopping", message="Stopping… songs in progress are being cancelled.")
            return self.send({})
        if self.path == "/api/open":
            path = os.path.expanduser(body.get("path") or JOB.get("out") or "")
            if os.path.isdir(path):
                subsnip.open_folder(path)
                return self.send({})
            return self.send({"error": "that folder isn't there anymore"})
        if self.path == "/api/preview":
            src = (body.get("link") or "").strip()
            if src and not subsnip.SPOTIFY.search(src):
                return self.send({"error": "that isn't a Spotify album, song or playlist link"})
            if not src:
                if not body.get("csv"):
                    return self.send({"error": "drop a playlist CSV or paste a Spotify link"})
                src = os.path.join(tempfile.mkdtemp(), subsnip.safe(body.get("csv_name") or "playlist.csv"))
                with open(src, "w", encoding="utf-8") as f:
                    f.write(body["csv"])
                if (problem := subsnip.csv_problem(src)):
                    return self.send({"error": problem.replace(src, body.get("csv_name") or "the file")})
            try:
                name, rows = subsnip.load_rows(src)
            except Exception as e:
                return self.send({"error": str(e)})
            if not rows:
                return self.send({"error": "no songs found"})
            pid = secrets.token_hex(8)
            with LOCK:  # keep the latest lists, but never one a queued download or "try again" still needs
                needed = {j["pid"] for j in QUEUE} | {(JOB.get("retry") or {}).get("id"), JOB.get("pid")}
                for old in [k for k in PREVIEW if k not in needed][:max(0, len(PREVIEW) - 19)]:
                    PREVIEW.pop(old)
            PREVIEW[pid] = (name, rows)
            out = out_dir(name, os.path.expanduser(body.get("folder") or "~/Music"), body.get("own_folder", True))
            skip = subsnip.retag.load_skip(out) if os.path.isdir(out) else {}
            songs = []
            for r in rows:
                title, artists = subsnip.retag.row_info(r)
                sec = int(r["Duration (ms)"]) // 1000
                have = os.path.exists(subsnip.dest_path(out, r)) or f"{artists[0]} - {title}" in skip
                songs.append({"title": title, "artists": ", ".join(artists), "length": f"{sec // 60}:{sec % 60:02d}",
                              "uri": r["Track URI"], "have": have})
            return self.send({"id": pid, "name": name, "songs": songs})
        if self.path == "/api/start":
            if body.get("id") not in PREVIEW:
                return self.send({"error": "read the songs again (the list expired)"})
            folder = os.path.expanduser(body.get("folder") or "")
            if not os.path.isdir(folder):
                return self.send({"error": "choose a folder that exists"})
            name, rows = PREVIEW[body["id"]]
            picked = [i for i in sorted(set(body.get("songs") or [])) if isinstance(i, int) and 0 <= i < len(rows)]
            if not picked:
                return self.send({"error": "pick at least one song"})
            bitrate = str(body.get("bitrate") or "320")
            workers = body.get("workers") if body.get("workers") in (1, 2, 3, 4, 5) else 3
            if bitrate not in subsnip.BITRATES:
                return self.send({"error": "unknown quality"})
            job = dict(pid=body["id"], name=name, idx=picked, folder=folder, own_folder=body.get("own_folder", True),
                       workers=workers, bitrate=bitrate, lyrics=body.get("lyrics", True) is not False)
            with LOCK:
                busy = JOB.get("busy", False)  # not the state: that is "done" for a moment between two downloads
                JOB["busy"] = True
                QUEUE.append(job)
                JOB["queue"] = [j["name"] for j in QUEUE]
            if not busy:
                threading.Thread(target=run_queue, daemon=True).start()
            return self.send({"queued": busy, "out": out_dir(name, folder, job["own_folder"])})
        self.send({"error": "not found"}, code=404)


def launch_page(target):
    # a full document, so file managers detect HTML (a bare <meta> line is read as text/plain and opens in a text app)
    return (f'<!doctype html>\n<html><head><meta charset="utf-8"><title>subsnip</title>'
            f'<meta http-equiv="refresh" content="0;url={target}"></head><body><a href="{target}">Open subsnip</a></body></html>\n')


def serve(open_browser=True):
    try:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:  # already running, or the port is taken: any free port (settings then start fresh)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{srv.server_port}/"
    print(f"subsnip is open in your browser: {url}\nClosed the tab? Open that address again in the same browser. "
          "Keep this window open while it downloads. Ctrl+C to quit.", flush=True)
    if open_browser:
        # the key goes through a file only you can read, not the command line other users can see
        fd, launch = tempfile.mkstemp(suffix=".html", prefix="subsnip-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(launch_page(f"{url}?k={KEY['value']}"))
        threading.Timer(0.3, subsnip.open_folder, [launch]).start()  # quietly, like the guided mode
        threading.Timer(60, lambda: os.path.exists(launch) and os.remove(launch)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print()


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>subsnip - Web UI</title>
<style>
  :root, [data-theme=light] {
    color-scheme: light;
    --bg: #f5f6f8; --surface: #fff; --text: #1d2125; --muted: #687078; --line: #e2e5e9;
    --accent: #2b74d4; --accent-text: #fff; --ok: #2a8a4a; --warn: #b5651d;
  }
  @media (prefers-color-scheme: dark) {
    :root:not([data-theme]) { color-scheme: dark; --bg: #15171a; --surface: #1d2024; --text: #e6e8eb; --muted: #9aa1a9; --line: #2d3238;
      --accent: #5b9cf0; --accent-text: #0d1726; --ok: #5cc27e; --warn: #e0a060; }
  }
  [data-theme=dark] { color-scheme: dark; --bg: #15171a; --surface: #1d2024; --text: #e6e8eb; --muted: #9aa1a9; --line: #2d3238;
    --accent: #5b9cf0; --accent-text: #0d1726; --ok: #5cc27e; --warn: #e0a060; }
  [data-theme=amoled] { color-scheme: dark; --bg: #000; --surface: #000; --text: #f2f2f2; --muted: #8a8a8a; --line: #262626;
    --accent: #6ea8ff; --accent-text: #000; --ok: #5cc27e; --warn: #e0a060; }
  /* Frutiger Aero: sky, grass, glass, glossy green */
  [data-theme=aero] { color-scheme: light; --bg: #dff3ff; --surface: #fff; --text: #17405e; --muted: #4f7590; --line: rgba(255,255,255,.9);
    --accent: #3dbb5a; --accent-text: #fff; --ok: #2a8a3a; --warn: #b5651d; --radius: 20px; --r: 99px; --r-sm: 99px;
    --font: "Segoe UI", Frutiger, "Frutiger Linotype", "Noto Sans", sans-serif;
    --bg-image: radial-gradient(ellipse 120% 55% at 50% 118%, #9be38a 0 38%, transparent 39%),
      radial-gradient(ellipse 140% 65% at 15% 125%, #6fcf6a 0 40%, transparent 41%), linear-gradient(180deg, #8fd3f7, #e4f6ff 70%);
    --panel: rgba(255,255,255,.58); --blur: blur(18px) saturate(1.3); --shadow: 0 20px 50px rgba(23,64,94,.18), inset 0 1px 0 #fff;
    --btn: linear-gradient(180deg, #fff 0 50%, #e6f3fb 51%);
    --primary-bg: linear-gradient(180deg, #8ee59b 0%, #4cc767 49%, #34ad50 50%, #3dbb5a 100%);
    --primary-shadow: 0 6px 16px rgba(47,168,74,.35), inset 0 1px 0 rgba(255,255,255,.7); --primary-text-shadow: 0 1px 1px rgba(0,70,20,.45); }
  /* Dark Aero: night glass with an aqua glow */
  [data-theme=darkaero] { color-scheme: dark; --bg: #07131f; --surface: #0e2133; --text: #e3f4ff; --muted: #8fb3c9; --line: rgba(160,220,255,.18);
    --accent: #2fc4ff; --accent-text: #00121f; --ok: #5be08a; --warn: #ffb35c; --radius: 20px; --r: 99px; --r-sm: 99px;
    --font: "Segoe UI", Frutiger, "Frutiger Linotype", "Noto Sans", sans-serif;
    --bg-image: radial-gradient(ellipse 80% 50% at 20% 0%, rgba(47,196,255,.25), transparent 60%),
      radial-gradient(ellipse 70% 50% at 90% 100%, rgba(40,220,170,.18), transparent 60%), linear-gradient(180deg, #0a2236, #04090f);
    --panel: rgba(14,33,51,.55); --blur: blur(18px) saturate(1.4); --shadow: 0 20px 60px rgba(0,0,0,.5), inset 0 1px 0 rgba(255,255,255,.12);
    --btn: linear-gradient(180deg, rgba(255,255,255,.12) 0 50%, rgba(255,255,255,.04) 51%);
    --primary-bg: linear-gradient(180deg, #8be3ff 0%, #36c8ff 49%, #129fe0 50%, #2fc4ff 100%);
    --primary-shadow: 0 0 22px rgba(47,196,255,.45), inset 0 1px 0 rgba(255,255,255,.6); }
  /* Frutiger Eco: leaves, water, soft daylight */
  [data-theme=eco] { color-scheme: light; --bg: #eaf7ec; --surface: #fff; --text: #1f3d2b; --muted: #5a7a64; --line: rgba(255,255,255,.85);
    --accent: #1f9e8f; --accent-text: #fff; --ok: #2f8a3e; --warn: #b5651d; --radius: 22px; --r: 99px; --r-sm: 99px;
    --font: "Segoe UI", Frutiger, "Frutiger Linotype", "Noto Sans", sans-serif;
    --bg-image: radial-gradient(circle at 85% 10%, rgba(255,250,200,.9), transparent 30%),
      radial-gradient(ellipse 90% 60% at 0% 100%, #a8e6b0 0 35%, transparent 36%), linear-gradient(180deg, #c8f0e8, #f1fbf2 75%);
    --panel: rgba(255,255,255,.62); --blur: blur(14px); --shadow: 0 16px 40px rgba(31,90,60,.15);
    --primary-bg: linear-gradient(180deg, #5fd6c4, #1f9e8f); --primary-shadow: 0 6px 16px rgba(31,158,143,.3), inset 0 1px 0 rgba(255,255,255,.5); }
  /* Frutiger Metro: flat, square, one strong colour */
  [data-theme=metro] { color-scheme: dark; --bg: #1d1d1d; --surface: #262626; --text: #fff; --muted: #a6a6a6; --line: #3a3a3a;
    --accent: #0078d7; --accent-text: #fff; --ok: #60c050; --warn: #f7a035; --radius: 0; --r: 0; --r-sm: 0;
    --font: "Segoe UI", "Selawik", "Noto Sans", sans-serif; }
  [data-theme=metro] h1 { font-weight: 200; font-size: 46px; letter-spacing: -.02em; text-transform: lowercase; line-height: 1.1; }
  [data-theme=metro] h1 span { font-weight: 200; }
  [data-theme=metro] header p { font-weight: 300; font-size: 17px; }
  [data-theme=metro] .panel { border: 0; background: transparent; padding: 0; }
  [data-theme=metro] label.step, [data-theme=metro] h2, [data-theme=metro] .pick-head b, [data-theme=metro] .status b {
    font-weight: 300; font-size: 22px; text-transform: lowercase; }
  [data-theme=metro] .drop, [data-theme=metro] .where, [data-theme=metro] .songs { border: 2px solid #3a3a3a; background: #262626; }
  [data-theme=metro] input[type=text], [data-theme=metro] select { background: #fff; color: #000; border: 2px solid #fff; }
  [data-theme=metro] input[type=text]::placeholder { color: #707070; }
  [data-theme=metro] input[type=text]:focus { outline: 2px solid var(--accent); outline-offset: 0; }
  [data-theme=metro] .btn { background: transparent; border: 2px solid #fff; font-weight: 600; }
  [data-theme=metro] .btn:hover { background: #fff; color: #000; }
  [data-theme=metro] .primary { text-align: left; padding: 22px 18px 12px; font-size: 20px; font-weight: 300; text-transform: lowercase; }
  [data-theme=metro] .primary:hover { filter: none; outline: 3px solid #fff; outline-offset: -3px; }
  [data-theme=metro] .bar { height: 4px; border-radius: 0; background: #3a3a3a; }
  [data-theme=metro] .fill { border-radius: 0; }
  [data-theme=metro] .drop, [data-theme=metro] .where, [data-theme=metro] .songs, [data-theme=metro] input[type=text],
  [data-theme=metro] select, [data-theme=metro] .links a, [data-theme=metro] .theme-list, [data-theme=metro] dialog { border-radius: 0; }
  [data-theme=metro] body::before { content: ""; position: fixed; left: 0; right: 0; top: 0; height: 6px; background: var(--accent); }
  /* Terminal: green phosphor on black */
  [data-theme=terminal] { color-scheme: dark; --bg: #000; --surface: #050805; --text: #33ff66; --muted: #1fa84a; --line: #134d26;
    --accent: #33ff66; --accent-text: #000; --ok: #33ff66; --warn: #ffcc33; --radius: 0; --r: 0; --r-sm: 0;
    --font: ui-monospace, "JetBrains Mono", "DejaVu Sans Mono", monospace; }
  [data-theme=terminal] h1::before { content: "$ "; color: var(--muted); }
  /* Matrix: falling-code green with a glow */
  [data-theme=matrix] { color-scheme: dark; --bg: #000; --surface: rgba(0,12,4,.85); --text: #00ff41; --muted: #00a82b; --line: #0b3d18;
    --accent: #00ff41; --accent-text: #000; --ok: #00ff41; --warn: #d4ff00; --radius: 4px; --r: 4px; --r-sm: 4px;
    --font: ui-monospace, "DejaVu Sans Mono", monospace;
    --bg-image: repeating-linear-gradient(90deg, rgba(0,255,65,.06) 0 2px, transparent 2px 28px),
      linear-gradient(180deg, rgba(0,255,65,.08), transparent 40%);
    --shadow: 0 0 30px rgba(0,255,65,.12); --primary-shadow: 0 0 18px rgba(0,255,65,.5); }
  [data-theme=matrix] body { text-shadow: 0 0 6px rgba(0,255,65,.45); }
  /* Dot Matrix: monochrome, dot grid, one red accent */
  [data-theme=dot] { color-scheme: dark; --bg: #000; --surface: #0b0b0b; --text: #f5f5f5; --muted: #8c8c8c; --line: #2a2a2a;
    --accent: #d71921; --accent-text: #fff; --ok: #f5f5f5; --warn: #d71921; --radius: 18px; --r: 99px; --r-sm: 99px;
    --font: ui-monospace, "JetBrains Mono", "DejaVu Sans Mono", monospace;
    --bg-image: radial-gradient(circle, #262626 1px, transparent 1.4px) 0 0 / 14px 14px; }
  [data-theme=dot] h1 { text-transform: uppercase; letter-spacing: .12em; }
  [data-theme=dot] .finished .ok::first-letter { color: var(--accent); }
  /* XP Luna: blue title bar, beige window, green start button, sky over a green hill */
  [data-theme=xp] { color-scheme: light; --bg: #6b9be0; --surface: #ece9d8; --text: #000; --muted: #4d4d4d; --line: #aca899;
    --accent: #2a8a2a; --accent-text: #fff; --ok: #2a8a2a; --warn: #b5341d; --radius: 8px 8px 0 0; --r: 6px; --r-sm: 3px;
    --font: Tahoma, Verdana, "DejaVu Sans", "Noto Sans", sans-serif;
    --bg-image: radial-gradient(ellipse 140% 55% at 40% 120%, #6fbf3a 0 45%, #4f9a2a 55%, transparent 56%),
      radial-gradient(ellipse 50% 18% at 70% 22%, rgba(255,255,255,.85), transparent 70%),
      radial-gradient(ellipse 35% 12% at 20% 30%, rgba(255,255,255,.7), transparent 70%), linear-gradient(180deg, #3d7bd9, #a9c9f2 70%);
    --btn: linear-gradient(180deg, #fff, #ece9d8 85%, #d6d0bc); --shadow: 3px 3px 10px rgba(0,0,0,.35);
    --primary-bg: linear-gradient(180deg, #5fc35f 0%, #3c9a3c 45%, #2a8a2a 55%, #3fa03f 100%);
    --primary-shadow: inset 0 1px 0 rgba(255,255,255,.5), 1px 1px 2px rgba(0,0,0,.4); --primary-text-shadow: 1px 1px 1px rgba(0,0,0,.5); }
  [data-theme=xp] .panel { position: relative; border: 3px solid #0831d9; border-top: 0; padding-top: 52px; }
  [data-theme=xp] .panel::before { content: "subsnip"; position: absolute; left: -3px; right: -3px; top: 0; height: 30px;
    padding: 0 10px; display: flex; align-items: center; color: #fff; font-weight: 700; font-size: 14px; text-shadow: 1px 1px 1px #0a246a;
    border-radius: 8px 8px 0 0; background: linear-gradient(180deg, #3f8cf3 0%, #0a5ce8 12%, #0050e0 50%, #0040c8 88%, #0a3fb4 100%); }
  [data-theme=xp] .panel::after { content: "✕"; position: absolute; right: 6px; top: 4px; width: 22px; height: 22px; display: grid;
    place-items: center; color: #fff; font-size: 13px; font-weight: 700; border: 1px solid #fff; border-radius: 3px;
    background: linear-gradient(180deg, #e8795a, #c4381c); }
  [data-theme=xp] .btn { border-color: #003c74; }
  [data-theme=xp] input[type=text], [data-theme=xp] select { background: #fff; border-color: #7f9db9; border-radius: 0; }
  [data-theme=xp] h1, [data-theme=xp] header p { color: #fff; text-shadow: 1px 1px 2px rgba(0,0,0,.45); }
  [data-theme=xp] h1 span { color: #dbe8ff; }
  [data-theme=xp] .theme { color: #fff; }
  /* Classic 98: teal desktop, grey bevelled window, navy title bar */
  [data-theme=classic98] { color-scheme: light; --bg: #008080; --surface: #c0c0c0; --text: #000; --muted: #3a3a3a; --line: #808080;
    --accent: #000080; --accent-text: #fff; --ok: #006400; --warn: #800000; --radius: 0; --r: 0; --r-sm: 0;
    --font: "MS Sans Serif", "Microsoft Sans Serif", Tahoma, "DejaVu Sans", sans-serif; }
  [data-theme=classic98] .panel, [data-theme=classic98] .btn, [data-theme=classic98] .primary, [data-theme=classic98] .theme-list {
    border: 0; box-shadow: inset -1px -1px #0a0a0a, inset 1px 1px #fff, inset -2px -2px #808080, inset 2px 2px #dfdfdf; }
  [data-theme=classic98] .primary { background: #c0c0c0; color: #000; font-weight: 700; }
  [data-theme=classic98] .panel { position: relative; padding-top: 48px; }
  [data-theme=classic98] .panel::before { content: "subsnip"; position: absolute; left: 3px; right: 3px; top: 3px; height: 22px; padding: 0 6px;
    display: flex; align-items: center; color: #fff; font-weight: 700; font-size: 13px; background: linear-gradient(90deg, #000080, #1084d0); }
  [data-theme=classic98] input[type=text], [data-theme=classic98] select, [data-theme=classic98] .where, [data-theme=classic98] .songs, [data-theme=classic98] .drop {
    background: #fff; border: 0; box-shadow: inset -1px -1px #fff, inset 1px 1px #808080, inset -2px -2px #dfdfdf, inset 2px 2px #0a0a0a; }
  [data-theme=classic98] h1, [data-theme=classic98] header p, [data-theme=classic98] h1 span { color: #fff; }
  /* Y2K Chrome: brushed silver, holographic shine, bubbly blue */
  [data-theme=y2k] { color-scheme: light; --bg: #dfe6ee; --surface: #f4f7fa; --text: #1b2533; --muted: #5d6b7c; --line: #b8c3cf;
    --accent: #2f7bff; --accent-text: #fff; --ok: #1f9e5a; --warn: #c2561d; --radius: 26px; --r: 99px; --r-sm: 99px;
    --font: "Trebuchet MS", "Verdana", "DejaVu Sans", sans-serif;
    --bg-image: radial-gradient(ellipse 60% 40% at 15% 10%, rgba(255,160,230,.35), transparent 70%),
      radial-gradient(ellipse 60% 40% at 85% 90%, rgba(120,220,255,.4), transparent 70%), linear-gradient(160deg, #eef2f7, #c9d3de 60%, #eef2f7);
    --panel: linear-gradient(180deg, #ffffff, #e3e9f0 50%, #d4dce6 51%, #eef2f7); --shadow: 0 14px 40px rgba(40,60,90,.25), inset 0 1px 0 #fff;
    --btn: linear-gradient(180deg, #fff, #dbe2ea 50%, #cfd8e2 51%, #eef2f7);
    --primary-bg: linear-gradient(180deg, #9cc5ff 0%, #4f93ff 49%, #2f7bff 50%, #5aa0ff 100%);
    --primary-shadow: 0 6px 18px rgba(47,123,255,.4), inset 0 1px 0 rgba(255,255,255,.8); --primary-text-shadow: 0 1px 1px rgba(0,30,90,.45); }
  [data-theme=y2k] h1 { background: linear-gradient(180deg, #8a99ab, #2d3a4b 55%, #6b7a8e); -webkit-background-clip: text; background-clip: text; color: transparent; }
  /* Synthwave: neon sunset over a grid */
  [data-theme=synthwave] { color-scheme: dark; --bg: #140726; --surface: rgba(30,10,55,.82); --text: #ffe9ff; --muted: #c08ee0; --line: #4b2470;
    --accent: #ff3ea5; --accent-text: #fff; --ok: #3ef5d4; --warn: #ffd23e; --radius: 12px; --r: 8px; --r-sm: 6px;
    --bg-image: linear-gradient(transparent 62%, rgba(255,62,165,.0) 62%),
      repeating-linear-gradient(0deg, rgba(255,62,165,.35) 0 1px, transparent 1px 34px) 0 62vh / 100% 38vh no-repeat,
      repeating-linear-gradient(90deg, rgba(255,62,165,.25) 0 1px, transparent 1px 60px) 0 62vh / 100% 38vh no-repeat,
      radial-gradient(circle at 84% 62%, #ffcf4a 0 7%, #ff6b8a 11%, transparent 11.5%),
      linear-gradient(180deg, #140726, #3a0d5c 45%, #8a1f73 62%, #140726 62.2%);
    --shadow: 0 0 40px rgba(255,62,165,.18); --primary-shadow: 0 0 20px rgba(255,62,165,.55);
    --primary-bg: linear-gradient(90deg, #ff3ea5, #b03eff); }
  [data-theme=synthwave] h1 { color: #fff; text-shadow: 0 0 8px #ff3ea5, 0 0 18px #ff3ea5; }
  [data-theme=synthwave] h1 span { color: #7ff3ff; text-shadow: 0 0 8px #3ecbff; }
  /* Click Wheel: white plastic, brushed steel, blue selection bar */
  [data-theme=clickwheel] { color-scheme: light; --bg: #e7e8ea; --surface: #fff; --text: #141414; --muted: #6d6f73; --line: #d6d8db;
    --accent: #2d7be0; --accent-text: #fff; --ok: #2a8a4a; --warn: #b5651d; --radius: 28px; --r: 14px; --r-sm: 12px;
    --font: "Helvetica Neue", Helvetica, Arial, "Noto Sans", sans-serif;
    --bg-image: linear-gradient(180deg, #f7f7f8, #d9dadd);
    --panel: linear-gradient(180deg, #ffffff, #f4f5f6); --shadow: 0 1px 0 #fff inset, 0 18px 40px rgba(0,0,0,.12), 0 0 0 1px rgba(0,0,0,.04);
    --primary-bg: linear-gradient(180deg, #6fb0ff, #2d7be0 55%, #1f66c9); --primary-shadow: inset 0 1px 0 rgba(255,255,255,.5);
    --btn: linear-gradient(180deg, #fff, #eceef0); }
  /* Aqua Gel: pinstripes, striped title bar, window dots, glossy blue gel buttons */
  [data-theme=aqua] { color-scheme: light; --bg: #ececec; --surface: #f6f6f6; --text: #111; --muted: #5c5c5c; --line: #b9b9b9;
    --accent: #2a7fe0; --accent-text: #fff; --ok: #2a8a3a; --warn: #c2412d; --radius: 9px 9px 6px 6px; --r: 99px; --r-sm: 99px;
    --font: "Lucida Grande", "Lucida Sans Unicode", "Helvetica Neue", Helvetica, "DejaVu Sans", sans-serif;
    --bg-image: repeating-linear-gradient(0deg, #f3f3f3 0 2px, #e6e6e6 2px 4px);
    --panel: repeating-linear-gradient(0deg, #fafafa 0 2px, #f0f0f0 2px 4px); --shadow: 0 14px 34px rgba(0,0,0,.35);
    --btn: linear-gradient(180deg, #fff 0%, #f1f1f1 45%, #dcdcdc 55%, #f4f4f4 100%);
    --primary-bg: linear-gradient(180deg, #b8dcff 0%, #5aa6f2 45%, #2a7fe0 55%, #6ebcff 100%);
    --primary-shadow: 0 2px 4px rgba(0,40,100,.35), inset 0 -2px 4px rgba(150,220,255,.6); --primary-text-shadow: 0 1px 1px rgba(0,30,80,.5); }
  [data-theme=aqua] .panel { position: relative; padding-top: 50px; border-color: #8f8f8f; }
  [data-theme=aqua] .panel::before { content: "subsnip"; position: absolute; left: 0; right: 0; top: 0; height: 24px; display: grid; place-items: center;
    font-size: 13px; color: #222; text-shadow: 0 1px 0 #fff; border-radius: 9px 9px 0 0; border-bottom: 1px solid #8f8f8f;
    background: repeating-linear-gradient(0deg, rgba(255,255,255,.35) 0 1px, transparent 1px 2px), linear-gradient(180deg, #f2f2f2, #cfcfcf); }
  [data-theme=aqua] .panel::after { content: ""; position: absolute; left: 10px; top: 5px; width: 54px; height: 14px; background:
      radial-gradient(circle at 50% 35%, #ffd0c8 0 15%, #ff5f52 35%, #c2291e 60%, transparent 63%) 0 0 / 14px 14px no-repeat,
      radial-gradient(circle at 50% 35%, #fff2c2 0 15%, #ffbf2f 35%, #c98a00 60%, transparent 63%) 20px 0 / 14px 14px no-repeat,
      radial-gradient(circle at 50% 35%, #d6ffd0 0 15%, #3fc94f 35%, #1d8a2a 60%, transparent 63%) 40px 0 / 14px 14px no-repeat; }
  [data-theme=aqua] .primary, [data-theme=aqua] .btn { position: relative; overflow: hidden; }
  [data-theme=aqua] .primary::before { content: ""; position: absolute; left: 10px; right: 10px; top: 2px; height: 45%; border-radius: 99px;
    background: linear-gradient(180deg, rgba(255,255,255,.85), rgba(255,255,255,.15)); pointer-events: none; }
  [data-theme=aqua] .btn { border-color: #8a8a8a; }
  [data-theme=aqua] input[type=text], [data-theme=aqua] select { background: #fff; border-color: #9a9a9a; box-shadow: inset 0 1px 2px rgba(0,0,0,.25); }
  /* Void: near-black with violet */
  [data-theme=void] { color-scheme: dark; --bg: #0a0910; --surface: #121019; --text: #e7e3f3; --muted: #8d86a3; --line: #241f33;
    --accent: #8b5cf6; --accent-text: #fff; --ok: #6fd39a; --warn: #f0a867;
    --bg-image: radial-gradient(ellipse 60% 40% at 50% 0%, rgba(139,92,246,.14), transparent 70%); }
  /* Aero extras: glass bubbles, white swooshes, glossy panel sheen */
  [data-theme=aero] body::before, [data-theme=darkaero] body::before, [data-theme=aero] body::after, [data-theme=darkaero] body::after {
    content: ""; position: fixed; inset: 0; pointer-events: none; z-index: -1; }
  [data-theme=aero] body::before { background:
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(6% + 22px) calc(14% + 19px) / 38px 38px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.08) 55%, rgba(200,240,255,.35) 80%, rgba(255,255,255,.85) 93%, transparent 100%) 6% 14% / 120px 120px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(14% + 13px) calc(62% + 11px) / 22px 22px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.08) 55%, rgba(200,240,255,.35) 80%, rgba(255,255,255,.85) 93%, transparent 100%) 14% 62% / 70px 70px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(88% + 31px) calc(10% + 27px) / 54px 54px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.08) 55%, rgba(200,240,255,.35) 80%, rgba(255,255,255,.85) 93%, transparent 100%) 88% 10% / 170px 170px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(93% + 14px) calc(55% + 13px) / 26px 26px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.08) 55%, rgba(200,240,255,.35) 80%, rgba(255,255,255,.85) 93%, transparent 100%) 93% 55% / 80px 80px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(80% + 8px) calc(78% + 7px) / 15px 15px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.08) 55%, rgba(200,240,255,.35) 80%, rgba(255,255,255,.85) 93%, transparent 100%) 80% 78% / 46px 46px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(4% + 10px) calc(86% + 9px) / 17px 17px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.08) 55%, rgba(200,240,255,.35) 80%, rgba(255,255,255,.85) 93%, transparent 100%) 4% 86% / 54px 54px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(70% + 6px) calc(24% + 6px) / 12px 12px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.08) 55%, rgba(200,240,255,.35) 80%, rgba(255,255,255,.85) 93%, transparent 100%) 70% 24% / 36px 36px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(24% + 7px) calc(30% + 6px) / 13px 13px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.08) 55%, rgba(200,240,255,.35) 80%, rgba(255,255,255,.85) 93%, transparent 100%) 24% 30% / 40px 40px no-repeat; }
  [data-theme=aero] body::after { background:
      radial-gradient(ellipse 90% 40% at 50% 112%, transparent 62%, rgba(255,255,255,.75) 63.5%, transparent 66%),
      radial-gradient(ellipse 110% 50% at 30% 118%, transparent 64%, rgba(255,255,255,.5) 65%, transparent 67.5%),
      radial-gradient(ellipse 60% 40% at 100% 0%, rgba(255,255,255,.65), transparent 60%); }
  [data-theme=aero] { --panel: linear-gradient(180deg, rgba(255,255,255,.85), rgba(255,255,255,.35) 90px, rgba(255,255,255,.55) 91px, rgba(255,255,255,.5)); }
  [data-theme=darkaero] body::before { background:
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(8% + 20px) calc(18% + 18px) / 35px 35px no-repeat,
      radial-gradient(circle closest-side, rgba(80,200,255,.04) 55%, rgba(80,200,255,.18) 80%, rgba(170,235,255,.6) 93%, transparent 100%) 8% 18% / 110px 110px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(90% + 27px) calc(14% + 24px) / 48px 48px no-repeat,
      radial-gradient(circle closest-side, rgba(80,200,255,.04) 55%, rgba(80,200,255,.18) 80%, rgba(170,235,255,.6) 93%, transparent 100%) 90% 14% / 150px 150px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(94% + 13px) calc(64% + 11px) / 22px 22px no-repeat,
      radial-gradient(circle closest-side, rgba(80,200,255,.04) 55%, rgba(80,200,255,.18) 80%, rgba(170,235,255,.6) 93%, transparent 100%) 94% 64% / 70px 70px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(5% + 11px) calc(74% + 10px) / 19px 19px no-repeat,
      radial-gradient(circle closest-side, rgba(80,200,255,.04) 55%, rgba(80,200,255,.18) 80%, rgba(170,235,255,.6) 93%, transparent 100%) 5% 74% / 60px 60px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(76% + 7px) calc(84% + 6px) / 13px 13px no-repeat,
      radial-gradient(circle closest-side, rgba(80,200,255,.04) 55%, rgba(80,200,255,.18) 80%, rgba(170,235,255,.6) 93%, transparent 100%) 76% 84% / 40px 40px no-repeat,
      radial-gradient(circle closest-side, rgba(255,255,255,.95), transparent) calc(22% + 6px) calc(40% + 5px) / 11px 11px no-repeat,
      radial-gradient(circle closest-side, rgba(80,200,255,.04) 55%, rgba(80,200,255,.18) 80%, rgba(170,235,255,.6) 93%, transparent 100%) 22% 40% / 34px 34px no-repeat; }
  [data-theme=darkaero] body::after { inset: -20%; filter: blur(60px); opacity: .8; animation: aurora 24s ease-in-out infinite alternate;
    background: radial-gradient(ellipse 40% 18% at 30% 30%, rgba(47,196,255,.55), transparent 70%),
      radial-gradient(ellipse 35% 15% at 70% 45%, rgba(40,230,170,.45), transparent 70%),
      radial-gradient(ellipse 30% 14% at 50% 70%, rgba(110,90,255,.35), transparent 70%); }
  @keyframes aurora { to { transform: translate(6%, -4%) rotate(8deg); } }
  [data-theme=darkaero] { --panel: linear-gradient(180deg, rgba(255,255,255,.14), rgba(255,255,255,.03) 90px, rgba(14,33,51,.55) 91px, rgba(14,33,51,.5)); }
  [data-theme=aero] .primary, [data-theme=darkaero] .primary { position: relative; overflow: hidden; }
  [data-theme=aero] .primary::before, [data-theme=darkaero] .primary::before { content: ""; position: absolute; left: 8px; right: 8px; top: 2px;
    height: 46%; border-radius: 99px; background: linear-gradient(180deg, rgba(255,255,255,.7), rgba(255,255,255,.08)); pointer-events: none; }
  #rain { position: fixed; inset: 0; z-index: 0; pointer-events: none; opacity: .35; }
  main { position: relative; z-index: 1; }
  @media (prefers-reduced-motion: reduce) { [data-theme=darkaero] body::after { animation: none; } }
  [data-theme=sepia] { color-scheme: light; --bg: #f3ecdf; --surface: #fbf6ec; --text: #3b3226; --muted: #7d705e; --line: #e2d7c3;
    --accent: #9a5b2e; --accent-text: #fff; --ok: #4f7a3a; --warn: #a3471f; }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg-image, none) var(--bg); background-attachment: fixed; color: var(--text); min-height: 100vh;
    font: 16px/1.5 var(--font, system-ui, -apple-system, "Segoe UI", "Noto Sans", sans-serif); }
  main { width: min(540px, 100% - 32px); margin: 48px auto 64px; }
  header { margin-bottom: 28px; }
  h1 { margin: 0; font-size: 28px; font-weight: 650; letter-spacing: -.02em; }
  h1 span { color: var(--muted); font-weight: 400; }
  header p { margin: 2px 0 0; color: var(--muted); }
  .panel { background: var(--panel, var(--surface)); border: 1px solid var(--line); border-radius: var(--radius, 14px); padding: 22px;
    backdrop-filter: var(--blur, none); -webkit-backdrop-filter: var(--blur, none); box-shadow: var(--shadow, none); }
  label.step { display: block; font-weight: 600; margin: 0 0 8px; }
  label.step:not(:first-child) { margin-top: 22px; }
  .hint { color: var(--muted); font-size: 14px; margin: 6px 0 0; }
  .drop { border: 1.5px dashed var(--line); border-radius: 10px; padding: 16px; text-align: center; color: var(--muted); }
  .drop.over { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 6%, transparent); }
  .drop.ready { border-style: solid; border-color: var(--ok); color: var(--text); }
  .drop p { margin: 0 0 10px; }
  .drop strong { color: var(--text); font-weight: 600; }
  .or { display: flex; align-items: center; gap: 10px; color: var(--muted); font-size: 13px; margin: 14px 0; }
  .or::before, .or::after { content: ""; flex: 1; height: 1px; background: var(--line); }
  input[type=text] { width: 100%; font: inherit; color: var(--text); background: var(--bg);
    padding: 10px 12px; border: 1px solid var(--line); border-radius: 8px; }
  input[type=text]:focus { outline: 2px solid var(--accent); outline-offset: -1px; border-color: transparent; }
  button { font: inherit; color: var(--text); cursor: pointer; }
  .btn { background: var(--btn, var(--surface)); border: 1px solid var(--line); border-radius: var(--r-sm, 8px); padding: 7px 14px; font-size: 15px; }
  .btn:hover { border-color: var(--muted); }
  .primary { display: block; width: 100%; margin-top: 26px; padding: 12px; border: 0; border-radius: var(--r, 10px);
    box-shadow: var(--primary-shadow, none); text-shadow: var(--primary-text-shadow, none);
    background: var(--primary-bg, var(--accent)); color: var(--accent-text); font-size: 17px; font-weight: 600; }
  .primary:hover { filter: brightness(1.07); }
  .primary:disabled { opacity: .5; cursor: default; filter: none; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .where { display: flex; align-items: center; gap: 12px; border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
  .where div { flex: 1; min-width: 0; }
  .where b { display: block; font-weight: 600; }
  .where span { display: block; color: var(--muted); font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .check { display: flex; gap: 8px; align-items: center; margin-top: 10px; font-size: 15px; }
  .check input { accent-color: var(--accent); width: 16px; height: 16px; }
  .error { color: var(--warn); margin: 14px 0 0; }
  .hidden { display: none !important; }

  .status { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; margin-bottom: 10px; }
  .status b { font-size: 19px; font-weight: 600; }
  .status span { color: var(--muted); font-size: 14px; }
  .bar { height: 8px; border-radius: 99px; background: var(--line); overflow: hidden; }
  .fill { height: 100%; width: 0; background: var(--accent); border-radius: 99px; transition: width .4s ease; }
  .pick-head { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
  .pick-head div { flex: 1; min-width: 0; }
  .pick-head b { display: block; font-size: 19px; font-weight: 600; overflow-wrap: anywhere; }
  .pick-head span { color: var(--muted); font-size: 14px; }
  .songs { max-height: 340px; overflow-y: auto; border: 1px solid var(--line); border-radius: 10px; }
  .songs label { display: flex; align-items: center; gap: 10px; padding: 8px 12px; border-bottom: 1px solid var(--line); cursor: pointer; }
  .songs li:last-child label { border-bottom: 0; }
  .songs input { accent-color: var(--accent); width: 16px; height: 16px; flex: none; }
  .songs .t { flex: 1; min-width: 0; }
  .songs .t b { display: block; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .songs .t span { display: block; color: var(--muted); font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .songs .len { color: var(--muted); font-size: 14px; font-variant-numeric: tabular-nums; }
  .settings { display: grid; grid-template-columns: 1fr auto; gap: 12px; margin-top: 18px; }
  .settings label { display: flex; flex-direction: column; gap: 6px; font-weight: 600; font-size: 15px; }
  select { font: inherit; font-weight: 400; color: var(--text); background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; }
  .songs li.have b, .songs li.have .len { color: var(--muted); }
  .songs .tag-have { font-size: 12px; color: var(--muted); border: 1px solid var(--line); border-radius: 99px; padding: 0 8px; white-space: nowrap; }
  .songs img { width: 36px; height: 36px; border-radius: 4px; object-fit: cover; flex: none; background: var(--line); }
  .running { margin: 14px 0 0; color: var(--muted); font-size: 14px; text-align: center; }
  .linkish { background: none; border: 0; padding: 0; color: var(--accent); text-decoration: underline; font-size: inherit; }
  .history { margin-top: 18px; }
  .history h2 { margin-top: 0; }
  .history li { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .history li:last-child { border-bottom: 0; }
  .history .t { flex: 1; min-width: 0; }
  .history .t b { display: block; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .history .t span { color: var(--muted); font-size: 13px; }
  .history .btn { font-size: 13px; padding: 4px 10px; }
  .stop { float: right; margin: 10px 0 0 12px; }
  .message { color: var(--muted); font-size: 14px; margin: 10px 0 0; }
  h2 { font-size: 15px; font-weight: 600; margin: 22px 0 6px; }
  ul { list-style: none; margin: 0; padding: 0; }
  .now li { display: flex; gap: 10px; align-items: center; padding: 7px 0; border-bottom: 1px solid var(--line); }
  .now .name { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .now .step { color: var(--muted); font-size: 14px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--accent); animation: blink 1.2s ease-in-out infinite; flex: none; }
  @keyframes blink { 50% { opacity: .25; } }
  .finished { max-height: 260px; overflow-y: auto; }
  .finished li { padding: 5px 0; font-size: 15px; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
  .finished .ok::first-letter { color: var(--ok); }
  .finished .bad { color: var(--muted); }
  .actions { display: flex; gap: 10px; margin-top: 22px; }
  .actions .primary { margin: 0; }
  .actions .btn { flex: none; }

  .theme { position: fixed; top: 16px; right: 20px; display: flex; align-items: center; gap: 8px; font-size: 14px; color: var(--muted); }
  .theme { z-index: 5; flex-direction: column; align-items: flex-end; }
  .theme .btn { font-size: 14px; padding: 5px 12px; }
  .theme-list { list-style: none; margin: 6px 0 0; padding: 6px; max-height: min(70vh, 520px); overflow-y: auto; min-width: 180px;
    background: var(--surface); border: 1px solid var(--line); border-radius: min(var(--r-sm, 8px), 12px); box-shadow: 0 10px 30px rgb(0 0 0 / .25); }
  .theme-list button { width: 100%; text-align: left; background: none; border: 0; border-radius: 6px; padding: 6px 10px; font-size: 14px; color: var(--text); }
  .theme-list button:hover, .theme-list button:focus-visible { background: var(--accent); color: var(--accent-text); outline: none; }
  @media (max-width: 760px) { .theme { position: static; justify-content: flex-end; margin: 12px 16px 0; } }
  .links { display: flex; justify-content: center; flex-wrap: wrap; gap: 6px; font-size: 14px; margin-top: 18px; }
  .links a { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); text-decoration: none; padding: 4px 10px; border: 1px solid var(--line);
    border-radius: 99px; background: var(--surface); }
  .links a:hover { color: var(--text); border-color: var(--muted); }
  dialog { width: min(460px, 100% - 32px); padding: 0; border: 1px solid var(--line); border-radius: 14px;
    background: var(--surface); color: var(--text); }
  dialog::backdrop { background: rgb(0 0 0 / .35); }
  .dlg-head { display: flex; gap: 10px; align-items: center; padding: 12px 14px; border-bottom: 1px solid var(--line); }
  .dlg-head b { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .dirs { height: 300px; overflow-y: auto; padding: 6px; }
  .dirs button { width: 100%; text-align: left; background: none; border: 0; border-radius: 8px; padding: 7px 10px; }
  .dirs button:hover, .dirs button:focus-visible { background: var(--bg); }
  .dirs .empty { color: var(--muted); padding: 10px; }
  .dlg-foot { display: flex; gap: 8px; padding: 12px 14px; border-top: 1px solid var(--line); }
  .dlg-foot .spacer { flex: 1; }
  .dlg-foot .use { background: var(--accent); color: var(--accent-text); border-color: transparent; font-weight: 600; }
  /* finish easter egg: scissors snip a subscription price tag in half */
  .snip { position: relative; height: 120px; margin: 18px 0 4px; display: grid; place-items: center; overflow: hidden; }
  .snip .tag { position: absolute; top: 22px; display: flex; }
  .snip .half { font-weight: 650; font-size: 22px; padding: 10px 0; background: color-mix(in srgb, var(--accent) 12%, var(--surface));
    border: 1.5px solid var(--accent); color: var(--text); white-space: nowrap; }
  .snip .half { width: 104px; } .snip .l { text-align: right; } .snip .l { padding-left: 26px; padding-right: 0; border-right: 0; border-radius: 10px 0 0 10px; position: relative; }
  .snip .l::before { content: ""; position: absolute; left: 9px; top: 50%; width: 9px; height: 9px; margin-top: -4.5px;
    border-radius: 50%; border: 1.5px solid var(--accent); }
  .snip .r { padding-right: 16px; padding-left: 0; border-left: 0; border-radius: 0 10px 10px 0; }
  .snip .cut { position: absolute; top: 18px; left: 50%; color: var(--text); transform: translateX(-50%); opacity: 0; }
  .snip .motto { position: absolute; bottom: 4px; font-weight: 600; opacity: 0; }
  .snip.go .cut { animation: cut 1s ease-in-out .2s forwards; }
  .snip.go .l { animation: fallL 1s ease-in 1.1s forwards; }
  .snip.go .r { animation: fallR 1s ease-in 1.1s forwards; }
  .snip.go .motto { animation: show .5s ease-out 2.4s forwards; }
  .snip .bubble { position: absolute; top: 30px; left: 50%; padding: 8px 16px; border-radius: 16px; font-weight: 650; font-size: 20px;
    background: var(--accent); color: var(--accent-text); transform: translateX(-50%) scale(0); }
  .snip .bubble::after { content: ""; position: absolute; left: 50%; bottom: -7px; margin-left: -7px;
    border: 7px solid transparent; border-bottom: 0; border-top-color: var(--accent); }
  .snip.go .bubble { animation: pop 1.6s ease-out 1.5s forwards; }
  @keyframes pop { 0% { transform: translateX(-50%) scale(0); } 15% { transform: translateX(-50%) scale(1.15); }
    25%, 80% { transform: translateX(-50%) scale(1); opacity: 1; } 100% { transform: translateX(-50%) scale(1); opacity: 0; } }
  @keyframes cut { 0% { opacity: 1; top: -30px; } 80% { opacity: 1; top: 70px; } 100% { opacity: 0; top: 90px; } }
  @keyframes fallL { to { transform: translate(-40px, 120px) rotate(-35deg); opacity: 0; } }
  @keyframes fallR { to { transform: translate(40px, 120px) rotate(35deg); opacity: 0; } }
  @keyframes show { to { opacity: 1; } }
  @media (prefers-reduced-motion: reduce) { .dot { animation: none; } .fill { transition: none; }
    .snip.go * { animation: none !important; } .snip.go .tag, .snip.go .cut, .snip.go .bubble { display: none; } .snip.go .motto { opacity: 1; } }
</style>
</head>
<body>
<main>
  <header>
    <h1>subsnip <span>- Web UI</span></h1>
    <p>Your playlists on any MP3 player, as the official recordings.</p>
  </header>

  <form class="panel" id="start">
    <label class="step" for="link">What do you want to download?</label>
    <div class="drop" id="drop">
      <p id="dropText"><strong>Drop your Exportify CSV here</strong> for a whole playlist</p>
      <button type="button" class="btn" id="chooseFile">Choose file…</button>
      <input type="file" id="file" accept=".csv,text/csv" hidden>
      <div class="or">or</div>
      <input type="text" id="link" placeholder="Paste a Spotify link" autocomplete="off" spellcheck="false">
      <p class="hint">Albums, EPs, singles, or playlists under 100 songs.</p>
    </div>

    <label class="step" id="whereLabel">Where should the music go?</label>
    <div class="where" role="group" aria-labelledby="whereLabel">
      <div><b id="folderName"></b><span id="folderPath"></span></div>
      <button type="button" class="btn" id="chooseFolder">Choose folder…</button>
    </div>
    <label class="check"><input type="checkbox" id="ownFolder" checked> Put it in its own folder, named after the album or playlist</label>

    <p class="error hidden" id="error" role="alert"></p>
    <button class="primary" id="go" type="submit">Next: choose songs</button>
    <p class="running hidden" id="runningBanner">A download is running. <button type="button" class="linkish" id="viewRun">View progress</button></p>
  </form>

  <section class="panel history hidden" id="history">
    <h2>Recent downloads</h2>
    <ul id="historyList"></ul>
  </section>

  <form class="panel hidden" id="pick">
    <div class="pick-head">
      <div><b id="pickName"></b><span id="pickCount"></span></div>
      <button type="button" class="btn" id="all">Select none</button>
    </div>
    <ul class="songs" id="songs"></ul>

    <div class="settings">
      <label>Quality
        <select id="bitrate">
          <option value="320" selected>320 kbps (best, about 140 MB per hour)</option>
          <option value="256">256 kbps (about 115 MB per hour)</option>
          <option value="192">192 kbps (about 85 MB per hour)</option>
          <option value="128">128 kbps (smallest, about 58 MB per hour)</option>
        </select>
      </label>
      <label>Songs at once
        <select id="workers">
          <option>1</option><option>2</option><option selected>3</option><option>4</option><option>5</option>
        </select>
      </label>
    </div>
    <label class="check"><input type="checkbox" id="lyrics" checked> Lyrics (synced when available; off is a bit faster)</label>
    <p class="hint">More songs at once is faster, but YouTube may pause you sooner.</p>

    <p class="error hidden" id="pickError" role="alert"></p>
    <div class="actions">
      <button class="primary" id="dl" type="submit">Download</button>
      <button class="btn" type="button" id="back">Back</button>
    </div>
  </form>

  <section class="panel hidden" id="run" aria-live="polite">
    <div class="status"><b id="count">Starting…</b><span id="eta"></span></div>
    <div class="bar"><div class="fill" id="fill"></div></div>
    <button type="button" class="btn stop" id="stop">Stop</button>
    <p class="message" id="message"></p>
    <div class="snip hidden" id="snip" aria-hidden="true">
      <div class="tag"><span class="half l">$11.99</span><span class="half r">&nbsp;/ month</span></div>
      <svg class="cut" width="34" height="44" viewBox="0 0 34 44" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round">
        <circle cx="9" cy="8" r="6"/><circle cx="25" cy="8" r="6"/><path d="M12 13 L22 42 M22 13 L12 42"/></svg>
      <span class="bubble">All done!</span>
      <span class="motto">Snip it. Keep it.</span>
    </div>
    <p class="message hidden" id="queue"></p>
    <div id="nowBox"><h2>Working on</h2><ul class="now" id="now"></ul></div>
    <h2>Finished</h2>
    <ul class="finished" id="finished"></ul>
    <div class="actions hidden" id="after">
      <button class="primary" type="button" id="open">Open folder</button>
      <button class="btn hidden" type="button" id="retry">Try again</button>
    </div>
    <div class="actions"><button class="btn" type="button" id="again">Download more</button></div>
  </section>
  <nav class="links" aria-label="subsnip links"><!-- brand icons: Simple Icons, CC0 -->
  <a href="https://github.com/ddddaaaattttoooo/subsnip" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/></svg>GitHub</a>
  <a href="https://gitlab.com/ddddaaaattttoooo/subsnip" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="m23.6004 9.5927-.0337-.0862L20.3.9814a.851.851 0 0 0-.3362-.405.8748.8748 0 0 0-.9997.0539.8748.8748 0 0 0-.29.4399l-2.2055 6.748H7.5375l-2.2057-6.748a.8573.8573 0 0 0-.29-.4412.8748.8748 0 0 0-.9997-.0537.8585.8585 0 0 0-.3362.4049L.4332 9.5015l-.0325.0862a6.0657 6.0657 0 0 0 2.0119 7.0105l.0113.0087.03.0213 4.976 3.7264 2.462 1.8633 1.4995 1.1321a1.0085 1.0085 0 0 0 1.2197 0l1.4995-1.1321 2.4619-1.8633 5.006-3.7489.0125-.01a6.0682 6.0682 0 0 0 2.0094-7.003z"/></svg>GitLab</a>
  <a href="https://discord.gg/gr4uwUyYTG" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M20.317 4.3698a19.7913 19.7913 0 00-4.8851-1.5152.0741.0741 0 00-.0785.0371c-.211.3753-.4447.8648-.6083 1.2495-1.8447-.2762-3.68-.2762-5.4868 0-.1636-.3933-.4058-.8742-.6177-1.2495a.077.077 0 00-.0785-.037 19.7363 19.7363 0 00-4.8852 1.515.0699.0699 0 00-.0321.0277C.5334 9.0458-.319 13.5799.0992 18.0578a.0824.0824 0 00.0312.0561c2.0528 1.5076 4.0413 2.4228 5.9929 3.0294a.0777.0777 0 00.0842-.0276c.4616-.6304.8731-1.2952 1.226-1.9942a.076.076 0 00-.0416-.1057c-.6528-.2476-1.2743-.5495-1.8722-.8923a.077.077 0 01-.0076-.1277c.1258-.0943.2517-.1923.3718-.2914a.0743.0743 0 01.0776-.0105c3.9278 1.7933 8.18 1.7933 12.0614 0a.0739.0739 0 01.0785.0095c.1202.099.246.1981.3728.2924a.077.077 0 01-.0066.1276 12.2986 12.2986 0 01-1.873.8914.0766.0766 0 00-.0407.1067c.3604.698.7719 1.3628 1.225 1.9932a.076.076 0 00.0842.0286c1.961-.6067 3.9495-1.5219 6.0023-3.0294a.077.077 0 00.0313-.0552c.5004-5.177-.8382-9.6739-3.5485-13.6604a.061.061 0 00-.0312-.0286zM8.02 15.3312c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9555-2.4189 2.157-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.9555 2.4189-2.1569 2.4189zm7.9748 0c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9554-2.4189 2.1569-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.946 2.4189-2.1568 2.4189Z"/></svg>Discord</a>
  <a href="https://ko-fi.com/ddddaaaattttoooo" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M11.351 2.715c-2.7 0-4.986.025-6.83.26C2.078 3.285 0 5.154 0 8.61c0 3.506.182 6.13 1.585 8.493 1.584 2.701 4.233 4.182 7.662 4.182h.83c4.209 0 6.494-2.234 7.637-4a9.5 9.5 0 0 0 1.091-2.338C21.792 14.688 24 12.22 24 9.208v-.415c0-3.247-2.13-5.507-5.792-5.87-1.558-.156-2.65-.208-6.857-.208m0 1.947c4.208 0 5.09.052 6.571.182 2.624.311 4.13 1.584 4.13 4v.39c0 2.156-1.792 3.844-3.87 3.844h-.935l-.156.649c-.208 1.013-.597 1.818-1.039 2.546-.909 1.428-2.545 3.064-5.922 3.064h-.805c-2.571 0-4.831-.883-6.078-3.195-1.09-2-1.298-4.155-1.298-7.506 0-2.181.857-3.402 3.012-3.714 1.533-.233 3.559-.26 6.39-.26m6.547 2.287c-.416 0-.65.234-.65.546v2.935c0 .311.234.545.65.545 1.324 0 2.051-.754 2.051-2s-.727-2.026-2.052-2.026m-10.39.182c-1.818 0-3.013 1.48-3.013 3.142 0 1.533.858 2.857 1.949 3.897.727.701 1.87 1.429 2.649 1.896a1.47 1.47 0 0 0 1.507 0c.78-.467 1.922-1.195 2.623-1.896 1.117-1.039 1.974-2.364 1.974-3.897 0-1.662-1.247-3.142-3.039-3.142-1.065 0-1.792.545-2.338 1.298-.493-.753-1.246-1.298-2.312-1.298"/></svg>Support on Ko-fi</a>
</nav>
</main>

<div class="theme">
  <button type="button" class="btn" id="themeBtn" aria-haspopup="true" aria-expanded="false">Theme</button>
  <ul class="theme-list" id="themeList" hidden></ul>
</div>


<dialog id="browser" aria-labelledby="dlgPath">
  <div class="dlg-head"><button type="button" class="btn" id="up">Up</button><b id="dlgPath"></b></div>
  <ul class="dirs" id="dirs"></ul>
  <div class="dlg-foot">
    <button type="button" class="btn" id="newFolder">New folder</button>
    <span class="spacer"></span>
    <button type="button" class="btn" id="cancel">Cancel</button>
    <button type="button" class="btn use" id="use">Use this folder</button>
  </div>
</dialog>

<script>
// TOKEN arrives once (the launch link); keep it in this address's own storage so reloads and new tabs keep working
const TOKEN = (() => { const key = "subsnip-token-" + location.port, given = "__TOKEN__";
  if (given) { localStorage.setItem(key, given); history.replaceState(null, "", "/"); return given; }
  return localStorage.getItem(key) || ""; })();
// theme: saved in this browser; empty = follow the system
const applyTheme = t => { t ? document.documentElement.dataset.theme = t : delete document.documentElement.dataset.theme; rain(t === "matrix"); };
// Matrix theme: falling code on a canvas behind the page
let rainTimer = null;
function rain(on) {
  let c = document.getElementById("rain");
  clearInterval(rainTimer); rainTimer = null;
  if (!on || matchMedia("(prefers-reduced-motion: reduce)").matches) return c && c.remove();
  if (!c) { c = document.createElement("canvas"); c.id = "rain"; document.body.prepend(c); }
  const g = c.getContext("2d"), size = 16, chars = "ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉ0123456789ABCDEF";
  let drops = [];
  const fit = () => { c.width = innerWidth; c.height = innerHeight; drops = Array.from({ length: Math.ceil(c.width / size) }, () => Math.random() * c.height / size); };
  fit(); onresize = fit;
  const tick = () => {
    if (document.hidden) return;
    g.fillStyle = "rgba(0,0,0,.08)"; g.fillRect(0, 0, c.width, c.height);
    g.font = `${size}px monospace`;
    drops.forEach((y, i) => {
      g.fillStyle = Math.random() < .03 ? "#d6ffe0" : "#00ff41";
      g.fillText(chars[Math.random() * chars.length | 0], i * size, y * size);
      drops[i] = y * size > c.height && Math.random() > .975 ? 0 : y + 1;
    });
  };
  for (let i = 0; i < 30; i++) tick();  // start with trails already on screen
  rainTimer = setInterval(tick, 55);
}
applyTheme(localStorage.getItem("subsnip-theme") || "");
const $ = id => document.getElementById(id);
const locked = () => { if ($("locked")) return; document.querySelector("main").insertAdjacentHTML("afterbegin",
  '<p class="panel error" id="locked" role="alert">This tab can\'t talk to subsnip. Run <code>subsnip web</code> again; it opens a fresh tab that works.</p>'); };
const api = (path, body) => fetch(path, body === undefined ? { headers: { "X-Token": TOKEN } } :
  { method: "POST", headers: { "X-Token": TOKEN, "Content-Type": "application/json" }, body: JSON.stringify(body) })
  .then(r => { if (r.status === 403) { locked(); throw new Error("locked"); } return r.json(); });
const esc = s => s.replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// theme menu: hover or arrow to a theme to preview it, click to keep it
const THEMES = [["", "System"], ["light", "Light"], ["dark", "Dark"], ["amoled", "AMOLED"], ["sepia", "Sepia"],
  ["aero", "Frutiger Aero"], ["darkaero", "Dark Aero"], ["eco", "Frutiger Eco"], ["metro", "Frutiger Metro"],
  ["xp", "XP Luna"], ["classic98", "Classic 98"], ["y2k", "Y2K Chrome"], ["synthwave", "Synthwave"], ["clickwheel", "Click Wheel"], ["aqua", "Aqua Gel"],
  ["terminal", "Terminal"], ["matrix", "Matrix"], ["void", "Void"], ["dot", "Dot Matrix"]];
const savedTheme = () => localStorage.getItem("subsnip-theme") || "";
const themeName = t => (THEMES.find(x => x[0] === t) || THEMES[0])[1];
$("themeBtn").textContent = `Theme: ${themeName(savedTheme())}`;
$("themeList").innerHTML = THEMES.map(([v, n]) => `<li><button type="button" data-t="${v}">${n}</button></li>`).join("");
const closeThemes = () => { $("themeList").hidden = true; $("themeBtn").setAttribute("aria-expanded", "false"); applyTheme(savedTheme()); };
$("themeBtn").onclick = () => { const open = $("themeList").hidden; if (!open) return closeThemes();
  $("themeList").hidden = false; $("themeBtn").setAttribute("aria-expanded", "true");
  ($("themeList").querySelector(`[data-t="${savedTheme()}"]`) || $("themeList").querySelector("button")).focus(); };
$("themeList").querySelectorAll("button").forEach(b => {
  b.onmouseenter = b.onfocus = () => applyTheme(b.dataset.t);
  b.onclick = () => { localStorage.setItem("subsnip-theme", b.dataset.t); $("themeBtn").textContent = `Theme: ${themeName(b.dataset.t)}`;
    closeThemes(); $("themeBtn").focus(); };
});
$("themeList").onmouseleave = () => { if (!$("themeList").contains(document.activeElement)) applyTheme(savedTheme()); };
$("themeList").onkeydown = e => { const items = [...$("themeList").querySelectorAll("button")], i = items.indexOf(document.activeElement);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus(); }
  if (e.key === "Escape") { closeThemes(); $("themeBtn").focus(); } };
document.addEventListener("click", e => { if (!e.target.closest(".theme") && !$("themeList").hidden) closeThemes(); });
let csv = null, folder = localStorage.getItem("subsnip-folder") || __HOME__;
// remembered settings
const SETTINGS = { ownFolder: "checked", bitrate: "value", workers: "value", lyrics: "checked" };
for (const [id, prop] of Object.entries(SETTINGS)) {
  const saved = localStorage.getItem("subsnip-" + id);
  if (saved !== null) $(id)[prop] = prop === "checked" ? saved === "1" : saved;
  $(id).addEventListener("change", () => localStorage.setItem("subsnip-" + id, prop === "checked" ? ($(id).checked ? "1" : "0") : $(id).value));
}
const showFolder = () => { $("folderName").textContent = folder.split(/[\\/]/).filter(Boolean).pop() || folder; $("folderPath").textContent = folder; };
showFolder();

// what to download
const drop = $("drop");
const takeFile = f => f && f.text().then(text => {
  csv = { name: f.name, text }; $("link").value = "";
  drop.classList.add("ready"); $("dropText").innerHTML = `<strong>${esc(f.name)}</strong> is ready`;
});
$("chooseFile").onclick = () => $("file").click();
$("file").onchange = e => takeFile(e.target.files[0]);
["dragenter", "dragover"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", e => takeFile(e.dataTransfer.files[0]));
$("link").oninput = () => { if ($("link").value.trim() && csv) { csv = null; drop.classList.remove("ready");
  $("dropText").innerHTML = "<strong>Drop your Exportify CSV here</strong> for a whole playlist"; } };

// folder browser
let here = folder;
const browse = path => api(`/api/dirs?path=${encodeURIComponent(path)}`).then(d => {
  if (d.error) { $("dirs").innerHTML = `<li class="empty">${esc(d.error)}</li>`; return; }
  here = d.path; $("dlgPath").textContent = d.path; $("up").disabled = !d.parent; $("up").dataset.to = d.parent || "";
  $("dirs").innerHTML = d.dirs.length ? d.dirs.map(n => `<li><button type="button" data-n="${esc(n)}">${esc(n)}</button></li>`).join("")
    : '<li class="empty">No folders inside. Use this one, or make a new folder.</li>';
  $("dirs").querySelectorAll("button").forEach(b => b.onclick = () => browse(`${here}/${b.dataset.n}`));
});
$("chooseFolder").onclick = () => { browse(folder); $("browser").showModal(); };
$("up").onclick = () => $("up").dataset.to && browse($("up").dataset.to);
$("cancel").onclick = () => $("browser").close();
$("use").onclick = () => { folder = here; localStorage.setItem("subsnip-folder", folder); showFolder(); $("browser").close(); };
$("newFolder").onclick = () => { const name = prompt("Name of the new folder"); if (name)
  api("/api/mkdir", { path: here, name }).then(d => d.error ? alert(d.error) : browse(d.path)); };

// download
const error = msg => { $("error").textContent = msg; $("error").classList.toggle("hidden", !msg); };
// finish sounds: snip-snip (made on the spot), then the microwave "done" sound
const done = new Audio("/done.mp3"); done.volume = .6; done.preload = "auto";
let audio = null;
const snip = t => { const n = audio.createBufferSource(), b = audio.createBuffer(1, audio.sampleRate * .05, audio.sampleRate), g = audio.createGain();
  const d = b.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / d.length) ** 3;
  n.buffer = b; g.gain.value = .5; n.connect(g).connect(audio.destination); n.start(t); };
const finishSound = () => { if (!audio) return; audio.resume(); const t = audio.currentTime;
  snip(t + .75); snip(t + .9); setTimeout(() => done.play().catch(() => {}), 1500); };
let preview = null, previewName = "", source = null;
const songBoxes = () => [...$("songs").querySelectorAll("input")];
const countPicked = () => { const n = songBoxes().filter(b => b.checked).length, all = songBoxes().length;
  $("pickCount").textContent = `${n} of ${all} songs selected`;
  $("dl").textContent = n === 1 ? "Download 1 song" : `Download ${n} songs`; $("dl").disabled = !n;
  $("all").textContent = n === all ? "Select none" : "Select all"; };
$("start").onsubmit = e => {
  e.preventDefault(); error("");
  const link = $("link").value.trim();
  $("go").disabled = true; $("go").textContent = "Reading the songs…";
  source = { link, csv };
  api("/api/preview", { link, csv: csv && csv.text, csv_name: csv && csv.name, folder, own_folder: $("ownFolder").checked }).then(r => {
    $("go").disabled = false; $("go").textContent = "Next: choose songs";
    if (r.error) return error(r.error);
    preview = r.id; previewName = r.name; $("pickName").textContent = r.name;
    $("songs").innerHTML = r.songs.map((x, i) => `<li class="${x.have ? "have" : ""}"><label><input type="checkbox" value="${i}" ${x.have ? "" : "checked"}>
      <img src="/cover?uri=${encodeURIComponent(x.uri)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">
      <span class="t"><b>${esc(x.title)}</b><span>${esc(x.artists)}</span></span>
      ${x.have ? '<span class="tag-have">already in folder</span>' : ""}<span class="len">${x.length}</span></label></li>`).join("");
    songBoxes().forEach(b => b.onchange = countPicked); countPicked();
    $("start").classList.add("hidden"); $("pick").classList.remove("hidden"); $("pickError").classList.add("hidden");
  }, () => { $("go").disabled = false; $("go").textContent = "Next: choose songs"; error("subsnip stopped running; start it again"); });
};
$("all").onclick = () => { const on = songBoxes().some(b => !b.checked); songBoxes().forEach(b => b.checked = on); countPicked(); };
$("back").onclick = () => { $("pick").classList.add("hidden"); $("start").classList.remove("hidden"); };
$("pick").onsubmit = e => {
  e.preventDefault();
  const songs = songBoxes().filter(b => b.checked).map(b => +b.value);
  $("dl").disabled = true;
  audio = audio || new (window.AudioContext || window.webkitAudioContext)();  // made on this click, so the browser allows sound later
  if (window.Notification && Notification.permission === "default") Notification.requestPermission();
  api("/api/start", { id: preview, songs, folder, own_folder: $("ownFolder").checked, lyrics: $("lyrics").checked,
                      bitrate: $("bitrate").value, workers: +$("workers").value }).then(r => {
    $("dl").disabled = false;
    if (r.error) { $("pickError").textContent = r.error; return $("pickError").classList.remove("hidden"); }
    remember({ name: previewName, link: source.link, csv: source.csv, folder, out: r.out, ownFolder: $("ownFolder").checked, songs: songs.length, at: Date.now() });
    $("pick").classList.add("hidden"); showRun();
  });
};
const left = (done, total, elapsed) => { const s = elapsed / done * (total - done);
  return s >= 90 ? `about ${Math.round(s / 60)} min left` : `about ${Math.max(1, Math.round(s))} s left`; };
let lastState = "", polling = false;
const showRun = () => { $("start").classList.add("hidden"); $("history").classList.add("hidden"); $("pick").classList.add("hidden");
  $("run").classList.remove("hidden"); if (!polling) poll(); };
const poll = () => { polling = true; api("/api/status").then(j => {
  const total = j.total || 0, done = j.done || 0, over = ["done", "error", "stopped"].includes(j.state), queue = j.queue || [];
  if (j.state === "running" && lastState !== "running") { delete $("snip").dataset.played; $("snip").className = "snip hidden"; }
  $("count").textContent = j.state === "error" ? "Couldn't download" :
    j.state === "stopped" ? `Stopped at ${done} of ${total} songs` : `${j.name ? j.name + ": " : ""}${done} of ${total} songs`;
  $("stop").classList.toggle("hidden", over);
  $("stop").disabled = j.state === "stopping"; $("stop").textContent = j.state === "stopping" ? "Stopping…" : "Stop";
  $("eta").textContent = over || !total ? "" : done ? left(done, total, j.elapsed) : "estimating time left";
  $("fill").style.width = total ? `${done / total * 100}%` : "0";
  $("message").textContent = j.message || "";
  $("queue").textContent = queue.length ? `Up next: ${queue.join(", ")}` : ""; $("queue").classList.toggle("hidden", !queue.length);
  $("now").innerHTML = (j.active || []).map(([n, s]) => `<li><span class="dot"></span><span class="name">${esc(n)}</span><span class="step">${esc(s)}</span></li>`).join("");
  $("nowBox").classList.toggle("hidden", over || !(j.active || []).length);
  $("finished").innerHTML = (j.finished || []).map(l => `<li class="${l.startsWith("✓") ? "ok" : "bad"}">${esc(l)}</li>`).join("");
  $("after").classList.toggle("hidden", !over);
  $("retry").classList.toggle("hidden", !(over && j.retry)); retryJob = j.retry;
  if (j.retry) $("retry").textContent = `Try again (${j.retry.songs.length})`;
  $("again").textContent = over && !queue.length ? "Download more" : "Add another download";
  if (j.state === "done" && !$("snip").dataset.played && lastState && lastState !== "done") {  // play once per download
    $("snip").dataset.played = 1; $("snip").classList.remove("hidden"); requestAnimationFrame(() => $("snip").classList.add("go"));
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) finishSound();
    if (document.hidden && window.Notification && Notification.permission === "granted")
      new Notification("subsnip: " + (j.name || "download") + " finished", { body: j.message || "" });
  }
  lastState = j.state;
  $("open").classList.toggle("hidden", j.state === "error" || (j.state === "stopped" && !done));
  if (!over || queue.length) setTimeout(poll, 700); else polling = false;
}, () => { polling = false; }); };
let retryJob = null;
$("retry").onclick = () => retryJob && api("/api/start", { id: retryJob.id, songs: retryJob.songs, folder: retryJob.folder, own_folder: retryJob.own_folder,
  lyrics: $("lyrics").checked, bitrate: $("bitrate").value, workers: +$("workers").value }).then(r => { if (!r.error) showRun(); else alert(r.error); });
$("open").onclick = () => api("/api/open", {});
$("stop").onclick = () => { $("stop").disabled = true; $("stop").textContent = "Stopping…"; api("/api/stop", {}); };
$("again").onclick = () => { $("run").classList.add("hidden"); $("start").classList.remove("hidden"); showHistory();
  csv = null; $("link").value = ""; drop.classList.remove("ready");
  $("dropText").innerHTML = "<strong>Drop your Exportify CSV here</strong> for a whole playlist";
  api("/api/status").then(j => $("runningBanner").classList.toggle("hidden", !["running", "stopping"].includes(j.state))); };
$("viewRun").onclick = showRun;

// recent downloads (kept in this browser)
const HISTORY = "subsnip-history";
const pastDownloads = () => JSON.parse(localStorage.getItem(HISTORY) || "[]");
const remember = e => { const h = pastDownloads().filter(x => x.name !== e.name || x.folder !== e.folder); h.unshift(e);
  try { localStorage.setItem(HISTORY, JSON.stringify(h.slice(0, 15))); } catch { localStorage.setItem(HISTORY, JSON.stringify(h.slice(0, 5))); } };
const showHistory = () => {
  const h = pastDownloads(); $("history").classList.toggle("hidden", !h.length);
  $("historyList").innerHTML = h.map((x, i) => `<li><span class="t"><b>${esc(x.name)}</b>
    <span>${x.songs} songs, ${new Date(x.at).toLocaleDateString()}</span></span>
    <button type="button" class="btn" data-again="${i}">Download again</button>
    <button type="button" class="btn" data-open="${i}">Open folder</button></li>`).join("");
  $("historyList").querySelectorAll("[data-again]").forEach(b => b.onclick = () => { const x = pastDownloads()[+b.dataset.again];
    folder = x.folder; showFolder(); $("ownFolder").checked = x.ownFolder;
    if (x.link) { csv = null; $("link").value = x.link; } else { csv = x.csv; $("link").value = "";
      drop.classList.add("ready"); $("dropText").innerHTML = `<strong>${esc(x.csv.name)}</strong> is ready`; }
    $("start").requestSubmit(); });
  $("historyList").querySelectorAll("[data-open]").forEach(b => b.onclick = () => { const x = pastDownloads()[+b.dataset.open];
    api("/api/open", { path: x.out || x.folder }).then(r => r.error && alert(r.error)); });
};
showHistory();
poll_if_running();
function poll_if_running() { api("/api/status").then(j => { if (["running", "stopping"].includes(j.state)) showRun(); }); }
</script>
</body>
</html>
"""
