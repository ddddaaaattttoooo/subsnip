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
COVERS = {}  # track URI -> small cover URL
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
        if url.path.startswith("/art/"):  # backgrounds of the Nateli Themes
            import subsnip_art
            data = subsnip_art.get(url.path[5:].removesuffix(".webp"))
            if not data:
                return self.send({"error": "not found"}, code=404)
            self.send_response(200)
            self.send_header("Content-Type", "image/webp")
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            return self.wfile.write(data)
        if url.path == "/cover":  # small Spotify cover for the song list (an <img> can't send the token; it only redirects)
            uri = urllib.parse.parse_qs(url.query).get("uri", [""])[0]
            if uri not in COVERS and not subsnip.SPOTIFY.search(uri.replace("spotify:track:", "https://open.spotify.com/track/")):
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
            if src and not subsnip.is_link(src):
                return self.send({"error": "that isn't a song, album or playlist link from Spotify, YouTube Music or SoundCloud"})
            if not src:
                if not body.get("csv"):
                    return self.send({"error": "drop a playlist CSV or paste a link"})
                src = os.path.join(tempfile.mkdtemp(), subsnip.safe(body.get("csv_name") or "playlist.csv"))
                with open(src, "w", encoding="utf-8") as f:
                    f.write(body["csv"])
                if (problem := subsnip.csv_problem(src)):
                    return self.send({"error": problem.replace(src, body.get("csv_name") or "the file")})
            try:
                name, rows = subsnip.load_rows(src)
            except subsnip.RateLimited:
                return self.send({"error": "YouTube rate limit hit; wait an hour and try again"})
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
                if subsnip.retag.trusted(r.get("Cover"), *subsnip.retag.COVER_HOSTS):  # goes into a header: never anything else from the file
                    COVERS[r["Track URI"]] = r["Cover"].replace("-original.", "-t200x200.")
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
<title>subsnip</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='-8 -12 64 64'%3E%3Crect x='-8' y='-12' width='64' height='64' rx='14' fill='%231e1e20'/%3E%3Cg fill='none' stroke='%23f5f5f7' stroke-width='5' stroke-linecap='round'%3E%3Cellipse cx='9' cy='9' rx='6' ry='5.5'/%3E%3Cellipse cx='9' cy='31' rx='6' ry='5.5'/%3E%3Cpath d='M14 12.5 45 30M14 27.5 45 10'/%3E%3C/g%3E%3C/svg%3E">
<style>
  :root { --field: color-mix(in srgb, var(--text) 6%, transparent); --edge: color-mix(in srgb, var(--text) 28%, transparent); }
  :root, [data-theme=light] {
    color-scheme: light;
    --bg: #fff; --surface: #fff; --text: #1e1e20; --muted: #5f6068; --line: #dedee3;
    --accent: #1e1e20; --accent-text: #fff; --ok: #1f7a3e; --warn: #a3401a;
  }
  @media (prefers-color-scheme: dark) {
    :root:not([data-theme]) { color-scheme: dark; --bg: #1e1e20; --surface: #1e1e20; --text: #f5f5f7; --muted: #a7a7af; --line: #38383c;
      --accent: #f5f5f7; --accent-text: #1e1e20; --ok: #6ccb8b; --warn: #f0a070; }
  }
  [data-theme=dark] { color-scheme: dark; --bg: #1e1e20; --surface: #1e1e20; --text: #f5f5f7; --muted: #a7a7af; --line: #38383c;
    --accent: #f5f5f7; --accent-text: #1e1e20; --ok: #6ccb8b; --warn: #f0a070; }
  [data-theme=amoled] { color-scheme: dark; --bg: #000; --surface: #000; --text: #f2f2f2; --muted: #8a8a8a; --line: #262626;
    --accent: #f2f2f2; --accent-text: #000; --ok: #5cc27e; --warn: #e0a060; }
  /* Frutiger Aero: sky, grass, glass, glossy green */
  [data-theme=aero] { color-scheme: light; --bg: #dff3ff; --surface: #fff; --text: #17405e; --muted: #4f7590; --line: rgba(255,255,255,.9);
    --accent: #3dbb5a; --accent-text: #fff; --ok: #2a8a3a; --warn: #b5651d; --radius: 20px; --r: 99px; --r-sm: 99px;
    --font: "Segoe UI", Frutiger, "Frutiger Linotype", "Noto Sans", sans-serif;
    --panel: rgba(255,255,255,.58); --blur: blur(18px) saturate(1.3); --shadow: 0 20px 50px rgba(23,64,94,.18), inset 0 1px 0 #fff;
    --btn: linear-gradient(180deg, #fff 0 50%, #e6f3fb 51%);
    --primary-bg: linear-gradient(180deg, #8ee59b 0%, #4cc767 49%, #34ad50 50%, #3dbb5a 100%);
    --primary-shadow: 0 6px 16px rgba(47,168,74,.35), inset 0 1px 0 rgba(255,255,255,.7); --primary-text-shadow: 0 1px 1px rgba(0,70,20,.45); }
  /* Dark Aero: night glass with an aqua glow */
  [data-theme=darkaero] { color-scheme: dark; --bg: #07131f; --surface: #0e2133; --text: #e3f4ff; --muted: #8fb3c9; --line: rgba(160,220,255,.18);
    --accent: #2fc4ff; --accent-text: #00121f; --ok: #5be08a; --warn: #ffb35c; --radius: 20px; --r: 99px; --r-sm: 99px;
    --font: "Segoe UI", Frutiger, "Frutiger Linotype", "Noto Sans", sans-serif;
    --panel: rgba(14,33,51,.55); --blur: blur(18px) saturate(1.4); --shadow: 0 20px 60px rgba(0,0,0,.5), inset 0 1px 0 rgba(255,255,255,.12);
    --btn: linear-gradient(180deg, rgba(255,255,255,.12) 0 50%, rgba(255,255,255,.04) 51%);
    --primary-bg: linear-gradient(180deg, #8be3ff 0%, #36c8ff 49%, #129fe0 50%, #2fc4ff 100%);
    --primary-shadow: 0 4px 12px rgba(0,0,0,.4), inset 0 1px 0 rgba(255,255,255,.6); }
  /* Frutiger Eco: leaves, water, soft daylight */
  [data-theme=eco] { color-scheme: light; --bg: #eaf7ec; --surface: #fff; --text: #1f3d2b; --muted: #5a7a64; --line: rgba(255,255,255,.85);
    --accent: #1f9e8f; --accent-text: #fff; --ok: #2f8a3e; --warn: #b5651d; --radius: 22px; --r: 99px; --r-sm: 99px;
    --font: "Segoe UI", Frutiger, "Frutiger Linotype", "Noto Sans", sans-serif;
    --panel: rgba(255,255,255,.62); --blur: blur(14px); --shadow: 0 16px 40px rgba(31,90,60,.15);
    --primary-bg: linear-gradient(180deg, #5fd6c4, #1f9e8f); --primary-shadow: 0 6px 16px rgba(31,158,143,.3), inset 0 1px 0 rgba(255,255,255,.5); }
  /* Frutiger Metro: flat, square, one strong colour */
  [data-theme=metro] { color-scheme: dark; --bg: #1d1d1d; --surface: #262626; --text: #fff; --muted: #a6a6a6; --line: #3a3a3a;
    --accent: #0078d7; --accent-text: #fff; --ok: #60c050; --warn: #f7a035; --radius: 0; --r: 0; --r-sm: 0;
    --font: "Segoe UI", "Selawik", "Noto Sans", sans-serif; }
  [data-theme=metro] h1 { font-weight: 200; font-size: 46px; letter-spacing: -.02em; text-transform: lowercase; line-height: 1.1; }
  [data-theme=metro] header p { font-weight: 300; font-size: 17px; }
  [data-theme=metro] .panel { border: 0; background: var(--bg); padding: 0 24px 24px 0; }
  [data-theme=metro] label.step, [data-theme=metro] h2, [data-theme=metro] .pick-head b, [data-theme=metro] .status b {
    font-weight: 300; font-size: 22px; text-transform: lowercase; }
  [data-theme=metro] .csv, [data-theme=metro] .where { background: #262626; }
  [data-theme=metro] input[type=text], [data-theme=metro] select { background: #fff; color: #000; border: 2px solid #fff; }
  [data-theme=metro] input[type=text]::placeholder { color: #707070; }
  [data-theme=metro] input[type=text]:focus { outline: 2px solid var(--accent); outline-offset: 0; }
  [data-theme=metro] .btn { background: var(--bg); border: 2px solid #fff; font-weight: 600; }
  [data-theme=metro] .btn:hover { background: #fff; color: #000; }
  [data-theme=metro] .primary { text-align: left; padding: 22px 18px 12px; font-size: 20px; font-weight: 300; text-transform: lowercase; }
  [data-theme=metro] .primary:hover { filter: none; outline: 3px solid #fff; outline-offset: -3px; }
  [data-theme=metro] .csv, [data-theme=metro] .where, [data-theme=metro] input[type=text],
  [data-theme=metro] select, [data-theme=metro] .theme-list, [data-theme=metro] dialog { border-radius: 0; }
  [data-theme=metro] body::before { content: ""; position: fixed; left: 0; right: 0; top: 0; height: 6px; background: var(--accent); }
  /* Terminal: green phosphor on black */
  [data-theme=terminal] { color-scheme: dark; --bg: #000; --surface: #050805; --text: #33ff66; --muted: #1fa84a; --line: #134d26;
    --accent: #33ff66; --accent-text: #000; --ok: #33ff66; --warn: #ffcc33; --radius: 0; --r: 0; --r-sm: 0;
    --font: ui-monospace, "JetBrains Mono", "DejaVu Sans Mono", monospace; }
  [data-theme=terminal] h1::before { content: "$ "; color: var(--muted); }
  /* Matrix: falling-code green with a glow */
  [data-theme=matrix] { color-scheme: dark; --bg: #000; --surface: rgba(0,12,4,.85); --text: #00ff41; --muted: #00a82b; --line: #0b3d18;
    --accent: #00ff41; --accent-text: #000; --ok: #00ff41; --warn: #d4ff00; --radius: 4px; --r: 4px; --r-sm: 4px;
    --font: ui-monospace, "DejaVu Sans Mono", monospace; }
  /* Dot Matrix: monochrome, dot grid, one red accent */
  [data-theme=dot] { color-scheme: dark; --bg: #000; --surface: #0b0b0b; --text: #f5f5f5; --muted: #8c8c8c; --line: #2a2a2a;
    --accent: #d71921; --accent-text: #fff; --ok: #f5f5f5; --warn: #d71921; --radius: 18px; --r: 99px; --r-sm: 99px;
    --font: ui-monospace, "JetBrains Mono", "DejaVu Sans Mono", monospace; }
  [data-theme=dot] h1 { text-transform: uppercase; letter-spacing: .12em; }
  [data-theme=dot] .finished .ok::first-letter { color: var(--accent); }
  /* XP Luna: blue title bar, beige window, green start button, sky over a green hill */
  [data-theme=xp] { color-scheme: light; --bg: #6b9be0; --surface: #ece9d8; --text: #000; --muted: #4d4d4d; --line: #aca899;
    --accent: #2a8a2a; --accent-text: #fff; --ok: #2a8a2a; --warn: #b5341d; --radius: 8px 8px 0 0; --r: 6px; --r-sm: 3px;
    --font: Tahoma, Verdana, "DejaVu Sans", "Noto Sans", sans-serif;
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
  [data-theme=xp] h1, [data-theme=xp] h1 svg, [data-theme=xp] header p { color: #fff; text-shadow: 1px 1px 2px rgba(0,0,0,.45); }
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
  [data-theme=classic98] input[type=text], [data-theme=classic98] select, [data-theme=classic98] .where, [data-theme=classic98] .songs, [data-theme=classic98] .csv {
    background: #fff; border: 0; box-shadow: inset -1px -1px #fff, inset 1px 1px #808080, inset -2px -2px #dfdfdf, inset 2px 2px #0a0a0a; }
  [data-theme=classic98] h1, [data-theme=classic98] h1 svg, [data-theme=classic98] header p { color: #fff; }
  /* Y2K Chrome: brushed silver, holographic shine, bubbly blue */
  [data-theme=y2k] { color-scheme: light; --bg: #dfe6ee; --surface: #f4f7fa; --text: #1b2533; --muted: #5d6b7c; --line: #b8c3cf;
    --accent: #2f7bff; --accent-text: #fff; --ok: #1f9e5a; --warn: #c2561d; --radius: 26px; --r: 99px; --r-sm: 99px;
    --font: "Trebuchet MS", "Verdana", "DejaVu Sans", sans-serif;
    --panel: linear-gradient(180deg, #ffffff, #e3e9f0 50%, #d4dce6 51%, #eef2f7); --shadow: 0 14px 40px rgba(40,60,90,.25), inset 0 1px 0 #fff;
    --btn: linear-gradient(180deg, #fff, #dbe2ea 50%, #cfd8e2 51%, #eef2f7);
    --primary-bg: linear-gradient(180deg, #9cc5ff 0%, #4f93ff 49%, #2f7bff 50%, #5aa0ff 100%);
    --primary-shadow: 0 6px 18px rgba(47,123,255,.4), inset 0 1px 0 rgba(255,255,255,.8); --primary-text-shadow: 0 1px 1px rgba(0,30,90,.45); }
  /* Synthwave: neon sunset over a grid */
  [data-theme=synthwave] { color-scheme: dark; --bg: #140726; --surface: rgba(30,10,55,.82); --text: #ffe9ff; --muted: #c08ee0; --line: #4b2470;
    --accent: #ffc93e; --accent-text: #2a0b3d; --ok: #3ef5d4; --warn: #ffd23e; --radius: 12px; --r: 8px; --r-sm: 6px;
    --primary-bg: #ffc93e; }
  [data-theme=synthwave] h1 svg { color: #7ff3ff; }
  /* Click Wheel: white plastic, brushed steel, blue selection bar */
  [data-theme=clickwheel] { color-scheme: light; --bg: #e7e8ea; --surface: #fff; --text: #141414; --muted: #6d6f73; --line: #d6d8db;
    --accent: #2d7be0; --accent-text: #fff; --ok: #2a8a4a; --warn: #b5651d; --radius: 28px; --r: 14px; --r-sm: 12px;
    --font: "Helvetica Neue", Helvetica, Arial, "Noto Sans", sans-serif;
    --panel: linear-gradient(180deg, #ffffff, #f4f5f6); --shadow: 0 1px 0 #fff inset, 0 18px 40px rgba(0,0,0,.12), 0 0 0 1px rgba(0,0,0,.04);
    --primary-bg: linear-gradient(180deg, #6fb0ff, #2d7be0 55%, #1f66c9); --primary-shadow: inset 0 1px 0 rgba(255,255,255,.5);
    --btn: linear-gradient(180deg, #fff, #eceef0); }
  /* Aqua Gel: pinstripes, striped title bar, window dots, glossy blue gel buttons */
  [data-theme=aqua] { color-scheme: light; --bg: #ececec; --surface: #f6f6f6; --text: #111; --muted: #5c5c5c; --line: #b9b9b9;
    --accent: #2a7fe0; --accent-text: #fff; --ok: #2a8a3a; --warn: #c2412d; --radius: 9px 9px 6px 6px; --r: 99px; --r-sm: 99px;
    --font: "Lucida Grande", "Lucida Sans Unicode", "Helvetica Neue", Helvetica, "DejaVu Sans", sans-serif;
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
    --accent: #8b5cf6; --accent-text: #fff; --ok: #6fd39a; --warn: #f0a867; }
  [data-theme=aero] { --panel: linear-gradient(180deg, rgba(255,255,255,.85), rgba(255,255,255,.35) 90px, rgba(255,255,255,.55) 91px, rgba(255,255,255,.5)); }
  [data-theme=darkaero] { --panel: linear-gradient(180deg, rgba(255,255,255,.14), rgba(255,255,255,.03) 90px, rgba(14,33,51,.55) 91px, rgba(14,33,51,.5)); }
  [data-theme=aero] .primary, [data-theme=darkaero] .primary { position: relative; overflow: hidden; }
  [data-theme=aero] .primary::before, [data-theme=darkaero] .primary::before { content: ""; position: absolute; left: 8px; right: 8px; top: 2px;
    height: 46%; border-radius: 99px; background: linear-gradient(180deg, rgba(255,255,255,.7), rgba(255,255,255,.08)); pointer-events: none; }
  #rain { position: fixed; inset: 0; z-index: 0; pointer-events: none; opacity: .7; }
  main { position: relative; z-index: 1; }
  [data-theme=sepia] { color-scheme: light; --bg: #f3ecdf; --surface: #fbf6ec; --text: #3b3226; --muted: #7d705e; --line: #e2d7c3;
    --accent: #9a5b2e; --accent-text: #fff; --ok: #4f7a3a; --warn: #a3471f; }
  /* themes with a picture (data-art): the page sits on the left, the picture fills the rest */
  [data-art] { --scrim: color-mix(in srgb, var(--bg) 82%, transparent), color-mix(in srgb, var(--bg) 45%, transparent) 42%, transparent 66%;
    --bg-image: linear-gradient(90deg, var(--scrim)), var(--art) 72% 50% / cover no-repeat; }
  :is([data-theme=classic98], [data-theme=metro], [data-theme=clickwheel], [data-theme=sepia], [data-theme=dot]) { --scrim: transparent, transparent; }
  :is([data-theme=aqua], [data-theme=aero], [data-theme=y2k], [data-theme=eco]) { --scrim: rgba(255,255,255,.55), rgba(255,255,255,.25) 40%, transparent 60%; }
  :is([data-theme^=n-], [data-theme=void]) .panel { background: color-mix(in srgb, var(--bg) 74%, transparent); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px); border-radius: 14px; padding: 24px; }
  [data-theme=sepia] { --art: url(/art/retro-sepia.webp); }
  [data-theme=aero] { --art: url(/art/retro-aero.webp); }
  [data-theme=darkaero] { --art: url(/art/retro-darkaero.webp); }
  [data-theme=eco] { --art: url(/art/retro-eco.webp); }
  [data-theme=metro] { --art: url(/art/retro-metro.webp); }
  [data-theme=xp] { --art: url(/art/retro-xp.webp); }
  [data-theme=classic98] { --art: url(/art/retro-classic98.webp); }
  [data-theme=y2k] { --art: url(/art/retro-y2k.webp); }
  [data-theme=synthwave] { --art: url(/art/retro-synthwave.webp); }
  [data-theme=clickwheel] { --art: url(/art/retro-clickwheel.webp); }
  [data-theme=aqua] { --art: url(/art/retro-aqua.webp); }
  [data-theme=terminal] { --art: url(/art/retro-terminal.webp); }
  [data-theme=void] { --art: url(/art/retro-void.webp); }
  [data-theme=dot] { --art: url(/art/retro-dot.webp); }
  [data-theme=xp] { --scrim: rgba(18,58,150,.62), rgba(18,58,150,.4) 35%, transparent 60%; }
  /* printed and terminal themes sit straight on their background, no card */
  :is([data-theme=sepia], [data-theme=terminal], [data-theme=dot]) .panel { background: var(--bg); border: 0; border-radius: 0; padding: 0 24px 24px 0; box-shadow: none; }
  [data-theme=sepia] { --font: Charter, "Bitstream Charter", Georgia, "Noto Serif", serif; }
  @media (min-width: 1000px) { /* the picture fades out beside the form */
    :is([data-theme=sepia], [data-theme=terminal], [data-theme=dot], [data-theme=metro]) body { --edge-at: calc(clamp(32px, 6vw, 120px) + 600px); --bg-image: linear-gradient(90deg, var(--bg) var(--edge-at), transparent calc(var(--edge-at) + 160px)), var(--art) 72% 50% / cover no-repeat; }
    :is([data-theme=sepia], [data-theme=terminal], [data-theme=dot], [data-theme=metro]) body:has(#pick:not(.hidden)) { --edge-at: calc(clamp(32px, 6vw, 120px) + 980px); }
    :is([data-theme=sepia], [data-theme=terminal], [data-theme=dot], [data-theme=metro]) .panel { background: transparent; }
  }
  [data-theme=matrix] { --art: linear-gradient(#000, #000); }
  [data-theme=aero], [data-theme=aqua] { --muted: #35566e; } [data-theme=eco] { --muted: #3f5d49; } [data-theme=sepia] { --muted: #6b5f4e; }
  [data-theme=n-tsa] { color-scheme: dark; --bg: #1f1b2e; --surface: #2a2440; --text: #f3e6dc; --muted: #b0a5b5; --line: #3a3152;
    --accent: #f6a96b; --accent-text: #1f1b2e; --ok: #9ccc8a; --warn: #e79488; --art: url(/art/tsa.webp); }
  [data-theme=n-dusk] { color-scheme: dark; --bg: #0b0f1a; --surface: #131a2a; --text: #e8e3d5; --muted: #94979d; --line: #222b40;
    --accent: #f2b25c; --accent-text: #0b0f1a; --ok: #8fb98b; --warn: #e57962; --art: url(/art/dusk.webp); }
  [data-theme=n-mono] { color-scheme: dark; --bg: #000000; --surface: #1a1a1a; --text: #ffffff; --muted: #909090; --line: #333333;
    --accent: #ffffff; --accent-text: #000000; --ok: #cccccc; --warn: #ff5555; --art: url(/art/mono.webp); }
  [data-theme=n-ayu] { color-scheme: dark; --bg: #0b0e14; --surface: #1a1f29; --text: #bfbdb6; --muted: #919498; --line: #242936;
    --accent: #ffb454; --accent-text: #0b0e14; --ok: #aad94c; --warn: #f07178; --art: url(/art/ayu.webp); }
  [data-theme=n-catppuccin] { color-scheme: dark; --bg: #1e1e2e; --surface: #313244; --text: #cdd6f4; --muted: #a1a8c2; --line: #45475a;
    --accent: #cba6f7; --accent-text: #1e1e2e; --ok: #a6e3a1; --warn: #f38ba8; --art: url(/art/catppuccin.webp); }
  [data-theme=n-rosepine] { color-scheme: dark; --bg: #191724; --surface: #1f1d2e; --text: #e0def4; --muted: #a19eb8; --line: #26233a;
    --accent: #c4a7e7; --accent-text: #191724; --ok: #88a9c2; --warn: #e980a1; --art: url(/art/rosepine.webp); }
  [data-theme=n-dracula] { color-scheme: dark; --bg: #282a36; --surface: #343746; --text: #f8f8f2; --muted: #b7b9c6; --line: #44475a;
    --accent: #bd93f9; --accent-text: #282a36; --ok: #50fa7b; --warn: #fca6a4; --art: url(/art/dracula.webp); }
  [data-theme=n-onedark] { color-scheme: dark; --bg: #282c34; --surface: #30353f; --text: #abb2bf; --muted: #a9b0bd; --line: #3e4451;
    --accent: #61afef; --accent-text: #282c34; --ok: #98c379; --warn: #aeafbb; --art: url(/art/onedark.webp); }
  [data-theme=n-synthwave] { color-scheme: dark; --bg: #241b2f; --surface: #34294f; --text: #f4eeff; --muted: #a6a9d1; --line: #495495;
    --accent: #ff7edb; --accent-text: #241b2f; --ok: #72f1b8; --warn: #fa8896; --art: url(/art/synthwave.webp); }
  [data-theme=n-nightowl] { color-scheme: dark; --bg: #011627; --surface: #0b2942; --text: #d6deeb; --muted: #91a0a5; --line: #1d3b53;
    --accent: #82aaff; --accent-text: #011627; --ok: #22da6e; --warn: #e87d7e; --art: url(/art/nightowl.webp); }
  [data-theme=n-everforest] { color-scheme: dark; --bg: #2d353b; --surface: #343f44; --text: #d3c6aa; --muted: #c6bca2; --line: #475258;
    --accent: #a7c080; --accent-text: #2d353b; --ok: #b2c28a; --warn: #d7b8a2; --art: url(/art/everforest.webp); }
  [data-theme=n-osaka-jade] { color-scheme: dark; --bg: #111c18; --surface: #1d2f28; --text: #c1c497; --muted: #9aa482; --line: #23372b;
    --accent: #71cead; --accent-text: #111c18; --ok: #75a977; --warn: #e3866a; --art: url(/art/osaka-jade.webp); }
  [data-theme=n-miasma] { color-scheme: dark; --bg: #222222; --surface: #2f2f2b; --text: #c2c2b0; --muted: #a8a898; --line: #3d3d36;
    --accent: #c9a554; --accent-text: #222222; --ok: #a8ac8d; --warn: #bda48a; --art: url(/art/miasma.webp); }
  [data-theme=n-tsa-sky] { color-scheme: light; --bg: #eef4fb; --surface: #dde8f5; --text: #1c2b3d; --muted: #4a5b70; --line: #c3d3e6;
    --accent: #2f6fbf; --accent-text: #eef4fb; --ok: #2e6044; --warn: #943c3c; --art: url(/art/tsa-sky.webp); }
  [data-theme=n-flexoki] { color-scheme: light; --bg: #fffcf0; --surface: #f2f0e5; --text: #100f0f; --muted: #5c5b57; --line: #dad8ce;
    --accent: #1f756d; --accent-text: #ffffff; --ok: #50640c; --warn: #a72e28; --art: url(/art/flexoki.webp); }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg-image, none) var(--bg); background-attachment: fixed; color: var(--text); min-height: 100vh;
    font: 16px/1.5 var(--font, system-ui, -apple-system, "Segoe UI", "Noto Sans", sans-serif); }
  main { width: min(600px, 100% - 32px); margin: 40px auto 56px; }
  main:has(#pick:not(.hidden), #run:not(.hidden), #history:not(.hidden)) { width: min(980px, 100% - 32px); }
  header { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 36px; }
  h1 { display: inline-flex; align-items: center; gap: 8px; margin: 0; font-size: 34px; font-weight: 800; letter-spacing: -.03em; line-height: 1.1; }
  h1 svg { width: 34px; height: 27px; flex: none; color: var(--text); }
  header p { margin: 6px 0 0; color: var(--muted); }
  /* the plain themes sit straight on the page; the retro ones keep their window or glass panel */
  :where([data-theme]:not([data-theme^=n-], [data-theme=light], [data-theme=dark], [data-theme=amoled], [data-theme=sepia], [data-theme=void])) .panel {
    background: var(--panel, var(--surface)); border: 1px solid var(--line); border-radius: var(--radius, 14px); padding: 22px;
    backdrop-filter: var(--blur, none); -webkit-backdrop-filter: var(--blur, none); box-shadow: var(--shadow, none); }
  label.step, h2 { display: block; font-size: 18px; font-weight: 700; margin: 0 0 10px; }
  label.step:not(:first-child) { margin-top: 32px; }
  .hint { color: var(--muted); font-size: 14px; margin: 8px 0 0; }
  .hint a { color: var(--text); }
  .drop { border-radius: var(--r-sm, 8px); }
  .csv { display: flex; align-items: center; gap: 14px; margin-bottom: 18px; padding: 16px; border-radius: min(var(--r-sm, 8px), 16px); background: var(--field); }
  .csv p { flex: 1; min-width: 0; margin: 0; overflow-wrap: anywhere; }
  .csv p span { display: block; color: var(--muted); font-size: 14px; }
  .drop.over .csv { outline: 2px solid var(--accent); }
  .drop.ready .csv { box-shadow: inset 4px 0 0 var(--ok); }
  input[type=text] { width: 100%; font: inherit; color: var(--text); background: var(--field);
    padding: 11px 12px; border: 1px solid var(--edge); border-radius: 8px; }
  input[type=text]::placeholder { color: var(--muted); opacity: 1; }
  input[type=text]:focus { outline: 2px solid var(--accent); outline-offset: -1px; border-color: transparent; }
  button { font: inherit; color: var(--text); cursor: pointer; }
  .btn { background: var(--btn, var(--surface)); border: 1px solid var(--edge); border-radius: var(--r-sm, 8px); padding: 7px 14px; font-size: 15px; white-space: nowrap; }
  .btn:hover { border-color: var(--text); }
  .btn:disabled { opacity: .5; cursor: default; }
  .primary { display: block; margin-top: 32px; padding: 12px 26px; border: 0; border-radius: var(--r, 8px);
    box-shadow: var(--primary-shadow, none); text-shadow: var(--primary-text-shadow, none);
    background: var(--primary-bg, var(--accent)); color: var(--accent-text); font-size: 17px; font-weight: 700; }
  .primary:hover { filter: opacity(.86); }
  .primary:disabled { opacity: .5; cursor: default; filter: none; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .where { display: flex; align-items: center; gap: 14px; padding: 12px 16px; border-radius: min(var(--r-sm, 8px), 16px); background: var(--field); }
  .where div { flex: 1; min-width: 0; }
  .where b { display: block; font-weight: 600; overflow-wrap: anywhere; }
  .where span { display: block; color: var(--muted); font-size: 14px; overflow-wrap: anywhere; }
  .check { display: flex; gap: 10px; align-items: flex-start; margin-top: 12px; font-size: 15px; }
  .check input { accent-color: var(--accent); width: 18px; height: 18px; margin: 2px 0 0; flex: none; }
  .error { color: var(--warn); font-weight: 600; margin: 18px 0 0; }
  .hidden { display: none !important; }

  /* song list, with the choices beside it */
  #pick { display: grid; grid-template-columns: minmax(0, 1fr) 280px; column-gap: 48px; align-items: start; }
  .pick-head { display: flex; align-items: flex-end; gap: 12px; margin-bottom: 14px; }
  .pick-head div { flex: 1; min-width: 0; }
  .pick-head b { display: block; font-size: 26px; font-weight: 700; line-height: 1.2; letter-spacing: -.01em; overflow-wrap: anywhere; }
  .pick-head span { color: var(--muted); font-size: 15px; font-variant-numeric: tabular-nums; }
  #filter { margin-bottom: 10px; }
  .songs { max-height: max(320px, 100vh - 270px); overflow-y: auto; }
  .songs label { display: flex; align-items: center; gap: 12px; padding: 7px 10px 7px 4px; cursor: pointer; }
  .songs label:hover { background: var(--field); }
  .songs input { accent-color: var(--accent); width: 18px; height: 18px; flex: none; }
  .songs .t { flex: 1; min-width: 0; }
  .songs .t b { display: block; font-weight: 600; line-height: 1.35; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .songs .t span { display: block; color: var(--muted); font-size: 14px; line-height: 1.35; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .songs .len { color: var(--muted); font-size: 14px; font-variant-numeric: tabular-nums; }
  .songs li.have b { color: var(--muted); }
  .songs .tag-have { font-size: 13px; color: var(--muted); white-space: nowrap; }
  .songs img { width: 48px; height: 48px; border-radius: 3px; object-fit: cover; flex: none; background: var(--line); }
  .songs .none { padding: 14px 4px; color: var(--muted); }
  .settings { display: grid; gap: 18px; }
  .settings label { display: grid; gap: 6px; font-weight: 600; font-size: 15px; }
  select { width: 100%; font: inherit; font-weight: 400; color: var(--text); background: var(--field); border: 1px solid var(--edge); border-radius: 8px; padding: 9px 10px; }
  .side .check { margin-top: 18px; }
  .side .actions { flex-direction: column; }

  /* progress: the scissors cut along the dashed line */
  .status { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 2px 16px; }
  .status b { font-size: 26px; font-weight: 700; line-height: 1.25; letter-spacing: -.01em; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
  .status span { color: var(--muted); font-variant-numeric: tabular-nums; }
  .bar { display: flex; align-items: center; height: 34px; margin: 14px 0 8px; }
  .bar .fill { width: 0; height: 9px; border: solid var(--text); border-width: 2px 0; transition: width .4s ease; }
  .bar svg { width: 38px; height: 30px; flex: none; margin: 0 5px 0 -3px; }
  .bar::after { content: ""; flex: 1; border-top: 2px dashed var(--muted); }
  .bar.full svg, .bar.full::after { display: none; }
  .bar.full .fill { width: 100% !important; }
  .report { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
  .message { color: var(--muted); font-size: 15px; margin: 6px 0 0; }
  .lists { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 28px 48px; margin-top: 28px; }
  .lists > :only-child, .lists > .hidden + * { grid-column: 1 / -1; }
  ul { list-style: none; margin: 0; padding: 0; }
  .now li { display: flex; gap: 12px; align-items: baseline; padding: 5px 0; }
  .now .name { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .now .step { color: var(--muted); font-size: 14px; }
  .finished { max-height: max(260px, 100vh - 430px); overflow-y: auto; }
  .finished li { padding: 5px 0 5px 22px; text-indent: -22px; overflow-wrap: anywhere; }
  .finished li::first-letter { font-weight: 700; }
  .finished .ok::first-letter { color: var(--ok); }
  .finished .bad { color: var(--warn); }
  .actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 26px; }
  .actions .primary { margin: 0; }

  .running { margin: 16px 0 0; }
  .linkish { background: none; border: 0; padding: 0; color: inherit; font-weight: 600; text-decoration: underline; font-size: inherit; }
  main:has(#history:not(.hidden)) { display: grid; grid-template-columns: minmax(0, 6fr) minmax(0, 5fr); column-gap: 64px; align-items: start; }
  main:has(#history:not(.hidden)) > :is(header, nav, #locked) { grid-column: 1 / -1; }
  .history li { padding: 0 0 18px; }
  .history b { display: block; font-weight: 600; overflow-wrap: anywhere; }
  .history .t span { color: var(--muted); font-size: 14px; }
  .history .do { display: flex; flex-wrap: wrap; gap: 4px 18px; margin-top: 2px; font-size: 14px; }
  .history .linkish { padding: 3px 0; }

  .theme { position: relative; z-index: 5; flex: none; font-size: 14px; }
  .theme .btn { font-size: 14px; padding: 5px 12px; }
  .theme-list { position: absolute; right: 0; top: 100%; margin: 6px 0 0; padding: 6px; max-height: min(70vh, 520px); overflow-y: auto; min-width: 180px;
    background: var(--bg); border: 1px solid var(--edge); border-radius: min(var(--r-sm, 8px), 12px); box-shadow: 0 10px 30px rgb(0 0 0 / .25); }
  .theme-list button { width: 100%; text-align: left; background: none; border: 0; border-radius: 6px; padding: 6px 10px; font-size: 14px; color: var(--text); text-shadow: none; }
  .theme-list .group { margin: 6px 0 2px; padding: 10px 10px 4px; border-top: 1px solid var(--edge); color: var(--muted); text-shadow: none; }
  .theme-list button[aria-current=true] { font-weight: 700; }
  .theme-list button:hover, .theme-list button:focus-visible { background: var(--accent); color: var(--accent-text); outline: none; }
  .links { display: flex; flex-wrap: wrap; gap: 6px 22px; font-size: 14px; margin-top: 48px; }
  .links a { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); text-decoration: none; padding: 4px 0; }
  .links a:hover { color: var(--text); text-decoration: underline; }

  dialog { width: min(480px, 100% - 32px); padding: 0; border: 1px solid var(--edge); border-radius: min(var(--radius, 12px), 14px);
    background: var(--bg); color: var(--text); }
  dialog::backdrop { background: rgb(0 0 0 / .45); }
  .dlg-head { display: flex; gap: 12px; align-items: center; padding: 14px; }
  .dlg-head b { min-width: 0; font-weight: 600; overflow-wrap: anywhere; line-height: 1.3; }
  .dirs { height: 300px; overflow-y: auto; padding: 0 6px; }
  .dirs button { width: 100%; text-align: left; background: none; border: 0; border-radius: 6px; padding: 7px 10px; overflow-wrap: anywhere; }
  .dirs button:hover, .dirs button:focus-visible { background: var(--field); }
  .dirs .empty { color: var(--muted); padding: 10px; }
  .mk { display: flex; gap: 8px; padding: 12px 14px 0; }
  .dlg-error { margin: 10px 14px 0; }
  .dlg-foot { display: flex; flex-wrap: wrap; gap: 8px; padding: 14px; }
  .dlg-foot .spacer { flex: 1; }
  .dlg-foot .use { background: var(--accent); color: var(--accent-text); border-color: transparent; font-weight: 600; }
  [data-art] :is(.links a, header p) { color: var(--text); }
  :is([data-theme=xp], [data-theme=classic98]) :is(.links a, header p) { color: #fff; }
  @media (min-width: 1000px) {
    [data-art] main { margin-left: clamp(32px, 6vw, 120px); }
    [data-art] main:has(#run:not(.hidden), #history:not(.hidden)) { display: block; width: 600px; }
    [data-art] .history { margin-top: 20px; }
    [data-art] .lists { grid-template-columns: minmax(0, 1fr); }
  }
  @media (max-width: 999px) { [data-art] { --bg-image: linear-gradient(color-mix(in srgb, var(--bg) 55%, transparent) 0 100%), var(--art) 72% 50% / cover no-repeat; } }
  @media (max-width: 800px) {
    :is([data-theme^=n-], [data-theme=void]) .panel { padding: 16px; }
    main { margin-top: 24px; }
    header { margin-bottom: 28px; }
    header p { font-size: 15px; }
    #pick, .lists, main:has(#history:not(.hidden)) { grid-template-columns: minmax(0, 1fr); }
    .songs { max-height: 52vh; }
    .side, .history { margin-top: 28px; }
    .primary { width: 100%; }
    .csv { flex-wrap: wrap; }
    .csv p { flex-basis: 100%; }
    .songs .tag-have { white-space: normal; max-width: 60px; line-height: 1.2; }
  }
  /* finish easter egg: scissors snip a subscription price tag in half */
  .snip { position: relative; width: 260px; height: 120px; margin: 18px 0 4px; display: grid; place-items: center; overflow: hidden; }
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
  @media (prefers-reduced-motion: reduce) { .bar .fill { transition: none; }
    .snip.go * { animation: none !important; } .snip.go .tag, .snip.go .cut, .snip.go .bubble { display: none; } .snip.go .motto { opacity: 1; } }
</style>
</head>
<body>
<main>
  <header>
    <div>
      <h1>subsnip<svg viewBox="0 0 48 40" fill="none" stroke="currentColor" stroke-width="4.5" stroke-linecap="round" aria-hidden="true"><ellipse cx="9" cy="9" rx="6" ry="5.5"/><ellipse cx="9" cy="31" rx="6" ry="5.5"/><path d="M14 12.5 45 30M14 27.5 45 10"/></svg></h1>
      <p>Your playlists on any MP3 player, as the official recordings.</p>
    </div>
    <div class="theme">
      <button type="button" class="btn" id="themeBtn" aria-haspopup="true" aria-expanded="false">Theme</button>
      <ul class="theme-list" id="themeList" hidden></ul>
    </div>
  </header>

  <form class="panel" id="start">
    <label class="step" for="link">What do you want to download?</label>
    <div class="drop" id="drop">
      <div class="csv">
        <p id="dropText"></p>
        <button type="button" class="btn" id="chooseFile">Choose file…</button>
      </div>
      <input type="file" id="file" accept=".csv,text/csv" hidden>
      <input type="text" id="link" placeholder="Or paste a Spotify, YouTube Music or SoundCloud link" autocomplete="off" spellcheck="false" aria-describedby="linkHint">
      <p class="hint" id="linkHint">Songs, albums and public playlists. Spotify playlists over 100 songs need a file: export the playlist at <a href="https://exportify.net" target="_blank" rel="noopener">exportify.net</a> and drop the CSV here.</p>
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
    <div>
      <div class="pick-head">
        <div><b id="pickName"></b><span id="pickCount"></span></div>
        <button type="button" class="btn" id="all">Select none</button>
      </div>
      <input type="text" id="filter" placeholder="Find a song or artist" aria-label="Find a song or artist" autocomplete="off" spellcheck="false">
      <ul class="songs" id="songs"></ul>
    </div>
    <div class="side">
      <div class="settings">
        <label>Quality
          <select id="bitrate">
            <option value="320" selected>320 kbps, best</option>
            <option value="256">256 kbps</option>
            <option value="192">192 kbps</option>
            <option value="128">128 kbps, smallest</option>
          </select>
        </label>
        <label>Songs at once
          <select id="workers" aria-describedby="workersHint">
            <option>1</option><option>2</option><option selected>3</option><option>4</option><option>5</option>
          </select>
        </label>
      </div>
      <p class="hint" id="workersHint">More is faster, but YouTube may pause you sooner.</p>
      <label class="check"><input type="checkbox" id="lyrics" checked> Add lyrics, synced when available</label>

      <p class="error hidden" id="pickError" role="alert"></p>
      <div class="actions">
        <button class="primary" id="dl" type="submit">Download</button>
        <button class="btn" type="button" id="back">Back</button>
      </div>
    </div>
  </form>

  <section class="panel hidden" id="run">
    <div class="status"><b id="count">Starting…</b><span id="eta"></span></div>
    <div class="bar" id="bar" role="progressbar" aria-label="Songs finished" aria-valuemin="0"><div class="fill" id="fill"></div><svg viewBox="0 0 48 40" fill="none" stroke="currentColor" stroke-width="4.5" stroke-linecap="round" aria-hidden="true"><ellipse cx="9" cy="9" rx="6" ry="5.5"/><ellipse cx="9" cy="31" rx="6" ry="5.5"/><path d="M14 12.5 45 30M14 27.5 45 10"/></svg></div>
    <div class="report">
      <p class="message" id="message" role="status"></p>
      <button type="button" class="btn" id="stop">Stop</button>
    </div>
    <p class="message hidden" id="queue"></p>
    <div class="snip hidden" id="snip" aria-hidden="true">
      <div class="tag"><span class="half l">$11.99</span><span class="half r">&nbsp;/ month</span></div>
      <svg class="cut" width="34" height="44" viewBox="0 0 34 44" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round">
        <circle cx="9" cy="8" r="6"/><circle cx="25" cy="8" r="6"/><path d="M12 13 L22 42 M22 13 L12 42"/></svg>
      <span class="bubble">All done!</span>
      <span class="motto">Snip it. Keep it.</span>
    </div>
    <div class="actions">
      <button class="primary hidden" type="button" id="open">Open folder</button>
      <button class="btn hidden" type="button" id="retry">Try again</button>
      <button class="btn" type="button" id="again">Download more</button>
    </div>
    <p class="error hidden" id="runError" role="alert"></p>
    <div class="lists">
      <div id="nowBox"><h2>Working on</h2><ul class="now" id="now"></ul></div>
      <div id="finishedBox"><h2>Finished</h2><ul class="finished" id="finished"></ul></div>
    </div>
  </section>
  <nav class="links" aria-label="subsnip links"><!-- brand icons: Simple Icons, CC0 -->
  <a href="https://github.com/ddddaaaattttoooo/subsnip" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/></svg>GitHub</a>
  <a href="https://gitlab.com/ddddaaaattttoooo/subsnip" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="m23.6004 9.5927-.0337-.0862L20.3.9814a.851.851 0 0 0-.3362-.405.8748.8748 0 0 0-.9997.0539.8748.8748 0 0 0-.29.4399l-2.2055 6.748H7.5375l-2.2057-6.748a.8573.8573 0 0 0-.29-.4412.8748.8748 0 0 0-.9997-.0537.8585.8585 0 0 0-.3362.4049L.4332 9.5015l-.0325.0862a6.0657 6.0657 0 0 0 2.0119 7.0105l.0113.0087.03.0213 4.976 3.7264 2.462 1.8633 1.4995 1.1321a1.0085 1.0085 0 0 0 1.2197 0l1.4995-1.1321 2.4619-1.8633 5.006-3.7489.0125-.01a6.0682 6.0682 0 0 0 2.0094-7.003z"/></svg>GitLab</a>
  <a href="https://discord.gg/gr4uwUyYTG" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M20.317 4.3698a19.7913 19.7913 0 00-4.8851-1.5152.0741.0741 0 00-.0785.0371c-.211.3753-.4447.8648-.6083 1.2495-1.8447-.2762-3.68-.2762-5.4868 0-.1636-.3933-.4058-.8742-.6177-1.2495a.077.077 0 00-.0785-.037 19.7363 19.7363 0 00-4.8852 1.515.0699.0699 0 00-.0321.0277C.5334 9.0458-.319 13.5799.0992 18.0578a.0824.0824 0 00.0312.0561c2.0528 1.5076 4.0413 2.4228 5.9929 3.0294a.0777.0777 0 00.0842-.0276c.4616-.6304.8731-1.2952 1.226-1.9942a.076.076 0 00-.0416-.1057c-.6528-.2476-1.2743-.5495-1.8722-.8923a.077.077 0 01-.0076-.1277c.1258-.0943.2517-.1923.3718-.2914a.0743.0743 0 01.0776-.0105c3.9278 1.7933 8.18 1.7933 12.0614 0a.0739.0739 0 01.0785.0095c.1202.099.246.1981.3728.2924a.077.077 0 01-.0066.1276 12.2986 12.2986 0 01-1.873.8914.0766.0766 0 00-.0407.1067c.3604.698.7719 1.3628 1.225 1.9932a.076.076 0 00.0842.0286c1.961-.6067 3.9495-1.5219 6.0023-3.0294a.077.077 0 00.0313-.0552c.5004-5.177-.8382-9.6739-3.5485-13.6604a.061.061 0 00-.0312-.0286zM8.02 15.3312c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9555-2.4189 2.157-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.9555 2.4189-2.1569 2.4189zm7.9748 0c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9554-2.4189 2.1569-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.946 2.4189-2.1568 2.4189Z"/></svg>Discord</a>
  <a href="https://ko-fi.com/ddddaaaattttoooo" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M11.351 2.715c-2.7 0-4.986.025-6.83.26C2.078 3.285 0 5.154 0 8.61c0 3.506.182 6.13 1.585 8.493 1.584 2.701 4.233 4.182 7.662 4.182h.83c4.209 0 6.494-2.234 7.637-4a9.5 9.5 0 0 0 1.091-2.338C21.792 14.688 24 12.22 24 9.208v-.415c0-3.247-2.13-5.507-5.792-5.87-1.558-.156-2.65-.208-6.857-.208m0 1.947c4.208 0 5.09.052 6.571.182 2.624.311 4.13 1.584 4.13 4v.39c0 2.156-1.792 3.844-3.87 3.844h-.935l-.156.649c-.208 1.013-.597 1.818-1.039 2.546-.909 1.428-2.545 3.064-5.922 3.064h-.805c-2.571 0-4.831-.883-6.078-3.195-1.09-2-1.298-4.155-1.298-7.506 0-2.181.857-3.402 3.012-3.714 1.533-.233 3.559-.26 6.39-.26m6.547 2.287c-.416 0-.65.234-.65.546v2.935c0 .311.234.545.65.545 1.324 0 2.051-.754 2.051-2s-.727-2.026-2.052-2.026m-10.39.182c-1.818 0-3.013 1.48-3.013 3.142 0 1.533.858 2.857 1.949 3.897.727.701 1.87 1.429 2.649 1.896a1.47 1.47 0 0 0 1.507 0c.78-.467 1.922-1.195 2.623-1.896 1.117-1.039 1.974-2.364 1.974-3.897 0-1.662-1.247-3.142-3.039-3.142-1.065 0-1.792.545-2.338 1.298-.493-.753-1.246-1.298-2.312-1.298"/></svg>Support on Ko-fi</a>
</nav>
</main>

<dialog id="browser" aria-labelledby="dlgPath">
  <div class="dlg-head"><button type="button" class="btn" id="up">Up</button><b id="dlgPath"></b></div>
  <ul class="dirs" id="dirs"></ul>
  <form class="mk hidden" id="mk"><input type="text" id="mkName" aria-label="Name of the new folder" placeholder="Name of the new folder" autocomplete="off"><button class="btn">Create</button></form>
  <p class="error dlg-error hidden" id="dlgError" role="alert"></p>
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
const applyTheme = t => { document.documentElement.toggleAttribute("data-art", !["", "light", "dark", "amoled"].includes(t)); t ? document.documentElement.dataset.theme = t : delete document.documentElement.dataset.theme; rain(t === "matrix"); };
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
const NATELI = [["n-tsa", "Tsa"], ["n-dusk", "Nateli Dusk"], ["n-mono", "Nateli Mono"], ["n-ayu", "Ayu"], ["n-catppuccin", "Catppuccin Mocha"],
  ["n-rosepine", "Rose Pine"], ["n-dracula", "Dracula"], ["n-onedark", "One Dark"], ["n-synthwave", "Nateli Synthwave"], ["n-nightowl", "Night Owl"],
  ["n-everforest", "Everforest"], ["n-osaka-jade", "Osaka Jade"], ["n-miasma", "Miasma"], ["n-tsa-sky", "Tsa Sky"], ["n-flexoki", "Flexoki Light"]];
if (![...THEMES, ...NATELI].some(x => x[0] === (localStorage.getItem("subsnip-theme") || ""))) { localStorage.removeItem("subsnip-theme"); applyTheme(""); }  // a theme that is gone
const savedTheme = () => localStorage.getItem("subsnip-theme") || "";
const themeName = t => ([...THEMES, ...NATELI].find(x => x[0] === t) || THEMES[0])[1];
const markTheme = () => { $("themeBtn").textContent = `Theme: ${themeName(savedTheme())}`;
  $("themeList").querySelectorAll("button").forEach(b => b.setAttribute("aria-current", b.dataset.t === savedTheme())); };
const themeItems = list => list.map(([v, n]) => `<li><button type="button" data-t="${v}">${n}</button></li>`).join("");
$("themeList").innerHTML = themeItems(THEMES) + '<li class="group">Nateli Themes</li>' + themeItems(NATELI);
markTheme();
const closeThemes = () => { $("themeList").hidden = true; $("themeBtn").setAttribute("aria-expanded", "false"); applyTheme(savedTheme()); };
$("themeBtn").onclick = () => { const open = $("themeList").hidden; if (!open) return closeThemes();
  $("themeList").hidden = false; $("themeBtn").setAttribute("aria-expanded", "true");
  ($("themeList").querySelector(`[data-t="${savedTheme()}"]`) || $("themeList").querySelector("button")).focus(); };
$("themeList").querySelectorAll("button").forEach(b => {
  b.onmouseenter = b.onfocus = () => applyTheme(b.dataset.t);
  b.onclick = () => { localStorage.setItem("subsnip-theme", b.dataset.t); markTheme();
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
const say = (id, msg) => { $(id).textContent = msg || ""; $(id).classList.toggle("hidden", !msg); };
const showCsv = name => { drop.classList.toggle("ready", !!name); $("chooseFile").textContent = name ? "Change file…" : "Choose file…";
  $("dropText").innerHTML = name ? `<strong>${esc(name)}</strong><span>Ready to read</span>` : "<strong>Drop a playlist CSV here</strong><span>From Exportify, any size</span>"; };
showCsv();
const takeFile = f => f && f.text().then(text => {
  csv = { name: f.name, text }; $("link").value = "";
  showCsv(f.name);
});
$("chooseFile").onclick = () => $("file").click();
$("file").onchange = e => { takeFile(e.target.files[0]); e.target.value = ""; };
// a file dropped anywhere on the page counts, and never makes the browser leave it
const dropHere = e => !$("start").classList.contains("hidden") && !$("browser").open && [...e.dataTransfer.types].includes("Files");
document.addEventListener("dragover", e => { e.preventDefault(); drop.classList.toggle("over", dropHere(e)); });
document.addEventListener("dragleave", e => { if (!e.relatedTarget) drop.classList.remove("over"); });
document.addEventListener("drop", e => { e.preventDefault(); drop.classList.remove("over"); if (dropHere(e)) takeFile(e.dataTransfer.files[0]); });
$("link").oninput = () => { if ($("link").value.trim() && csv) { csv = null; showCsv(); } };

// folder browser
let here = folder;
const browse = path => api(`/api/dirs?path=${encodeURIComponent(path)}`).then(d => {
  if (d.error) { $("dirs").innerHTML = `<li class="empty">${esc(d.error)}</li>`; return; }
  here = d.path; $("dlgPath").textContent = d.path; $("up").disabled = !d.parent; $("up").dataset.to = d.parent || "";
  $("dirs").innerHTML = d.dirs.length ? d.dirs.map(n => `<li><button type="button" data-n="${esc(n)}">${esc(n)}</button></li>`).join("")
    : '<li class="empty">No folders inside. Use this one, or make a new folder.</li>';
  $("dirs").querySelectorAll("button").forEach(b => b.onclick = () => browse(`${here}/${b.dataset.n}`));
});
$("chooseFolder").onclick = () => { $("mk").classList.add("hidden"); say("dlgError"); browse(folder); $("browser").showModal(); };
$("up").onclick = () => $("up").dataset.to && browse($("up").dataset.to);
$("cancel").onclick = () => $("browser").close();
$("use").onclick = () => { folder = here; localStorage.setItem("subsnip-folder", folder); showFolder(); $("browser").close(); };
$("newFolder").onclick = () => { $("mk").classList.toggle("hidden"); $("mkName").value = ""; $("mkName").focus(); };
$("mk").onsubmit = e => { e.preventDefault(); const name = $("mkName").value.trim(); if (!name) return;
  api("/api/mkdir", { path: here, name }).then(d => { say("dlgError", d.error); if (!d.error) { $("mk").classList.add("hidden"); browse(d.path); } }); };

// download
const error = msg => say("error", msg);
// finish sounds: snip-snip (made on the spot), then the microwave "done" sound
const done = new Audio("/done.mp3"); done.volume = .6; done.preload = "auto";
let audio = null;
const snip = t => { const n = audio.createBufferSource(), b = audio.createBuffer(1, audio.sampleRate * .05, audio.sampleRate), g = audio.createGain();
  const d = b.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / d.length) ** 3;
  n.buffer = b; g.gain.value = .5; n.connect(g).connect(audio.destination); n.start(t); };
const finishSound = () => { if (!audio) return; audio.resume(); const t = audio.currentTime;
  snip(t + .75); snip(t + .9); setTimeout(() => done.play().catch(() => {}), 1500); };
let preview = null, previewName = "", source = null, lengths = [];
const songBoxes = () => [...$("songs").querySelectorAll("input")];
const shownBoxes = () => songBoxes().filter(b => !b.closest("li").hidden);
const howLong = s => { const m = Math.max(1, Math.round(s / 60)); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };
const howBig = mb => mb >= 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${Math.max(1, Math.round(mb))} MB`;
const countPicked = () => { const on = songBoxes().filter(b => b.checked), n = on.length, all = songBoxes().length, shown = shownBoxes();
  const sec = on.reduce((a, b) => a + lengths[+b.value], 0);
  $("pickCount").textContent = `${n} of ${all} songs` + (n ? `, ${howLong(sec)}, about ${howBig(sec * $("bitrate").value / 8000)}` : "");
  $("dl").textContent = n === 1 ? "Download 1 song" : `Download ${n} songs`; $("dl").disabled = !n;
  $("all").disabled = !shown.length; $("all").textContent = shown.length && shown.every(b => b.checked) ? "Select none" : "Select all"; };
$("bitrate").addEventListener("change", countPicked);
const plain = s => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
$("filter").oninput = () => { const q = plain($("filter").value.trim()); let any = false;
  $("songs").querySelectorAll("li:not(.none)").forEach(li => { li.hidden = !plain(li.querySelector(".t").textContent).includes(q); any = any || !li.hidden; });
  $("noMatch").hidden = any; countPicked(); };
$("filter").onkeydown = e => { if (e.key === "Enter") e.preventDefault(); };  // Enter would start the download
// one step at a time; the browser's own Back button works too
const show = step => { for (const id of ["start", "pick", "run"]) $(id).classList.toggle("hidden", id !== step);
  if (step === "start") { showHistory(); api("/api/status").then(j => $("runningBanner").classList.toggle("hidden", !["running", "stopping"].includes(j.state)), () => {}); }
  else $("history").classList.add("hidden");
  scrollTo(0, 0); };
onpopstate = e => { const step = e.state && e.state.step; if (step === "run") showRun(); else show(step === "pick" && preview ? "pick" : "start"); };
$("start").onsubmit = e => {
  e.preventDefault(); error("");
  const link = $("link").value.trim();
  $("go").disabled = true; $("go").textContent = "Reading the songs…";
  source = { link, csv };
  api("/api/preview", { link, csv: csv && csv.text, csv_name: csv && csv.name, folder, own_folder: $("ownFolder").checked }).then(r => {
    $("go").disabled = false; $("go").textContent = "Next: choose songs";
    if (r.error) return error(r.error);
    preview = r.id; previewName = r.name; $("pickName").textContent = r.name;
    lengths = r.songs.map(x => { const [m, s] = x.length.split(":"); return m * 60 + +s; });
    $("filter").value = ""; $("filter").classList.toggle("hidden", r.songs.length < 10);
    $("songs").innerHTML = r.songs.map((x, i) => `<li class="${x.have ? "have" : ""}"><label><input type="checkbox" value="${i}" ${x.have ? "" : "checked"}>
      <img src="/cover?uri=${encodeURIComponent(x.uri)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">
      <span class="t"><b>${esc(x.title)}</b><span>${esc(x.artists)}</span></span>
      ${x.have ? '<span class="tag-have">already in folder</span>' : ""}<span class="len">${x.length}</span></label></li>`).join("") + '<li class="none" id="noMatch" hidden>No song or artist matches that.</li>';
    songBoxes().forEach(b => b.onchange = countPicked); countPicked();
    say("pickError"); history.pushState({ step: "pick" }, ""); show("pick");
  }, () => { $("go").disabled = false; $("go").textContent = "Next: choose songs"; error("Can't reach subsnip. Run subsnip web again, then retry."); });
};
$("all").onclick = () => { const on = shownBoxes().some(b => !b.checked); shownBoxes().forEach(b => b.checked = on); countPicked(); };
$("back").onclick = () => history.back();
$("pick").onsubmit = e => {
  e.preventDefault();
  const songs = songBoxes().filter(b => b.checked).map(b => +b.value);
  $("dl").disabled = true;
  audio = audio || new (window.AudioContext || window.webkitAudioContext)();  // made on this click, so the browser allows sound later
  if (window.Notification && Notification.permission === "default") Notification.requestPermission();
  api("/api/start", { id: preview, songs, folder, own_folder: $("ownFolder").checked, lyrics: $("lyrics").checked,
                      bitrate: $("bitrate").value, workers: +$("workers").value }).then(r => {
    $("dl").disabled = false;
    say("pickError", r.error); if (r.error) return;
    remember({ name: previewName, link: source.link, csv: source.csv, folder, out: r.out, ownFolder: $("ownFolder").checked, songs: songs.length, at: Date.now() });
    history.replaceState({ step: "run" }, ""); showRun();
  }, () => { $("dl").disabled = false; say("pickError", "Can't reach subsnip. Run subsnip web again, then retry."); });
};
const left = (done, total, elapsed) => { const s = elapsed / done * (total - done);
  return s >= 90 ? `about ${Math.round(s / 60)} min left` : `about ${Math.max(1, Math.round(s))} s left`; };
let lastState = "", polling = false;
const showRun = () => { say("runError"); show("run"); if (!polling) poll(); };
const fillList = (id, html) => { if ($(id).dataset.html !== html) { $(id).innerHTML = html; $(id).dataset.html = html; } };  // untouched while nothing changed, so it can be selected and scrolled
const poll = () => { polling = true; api("/api/status").then(j => {
  const total = j.total || 0, done = j.done || 0, over = ["done", "error", "stopped"].includes(j.state), queue = j.queue || [];
  if (j.state === "running" && lastState !== "running") { delete $("snip").dataset.played; $("snip").className = "snip hidden"; }
  $("count").textContent = j.state === "error" ? "Couldn't download" :
    j.state === "stopped" ? `Stopped at ${done} of ${total} songs` : `${j.name ? j.name + ": " : ""}${done} of ${total} songs`;
  $("stop").classList.toggle("hidden", over);
  $("stop").disabled = j.state === "stopping"; $("stop").textContent = j.state === "stopping" ? "Stopping…" : "Stop";
  $("eta").textContent = over || !total ? "" : done ? left(done, total, j.elapsed) : "estimating time left";
  $("fill").style.width = total ? `calc((100% - 40px) * ${done / total})` : "0";
  $("bar").classList.toggle("full", !!total && done === total); $("bar").setAttribute("aria-valuemax", total); $("bar").setAttribute("aria-valuenow", done);
  if ($("message").textContent !== (j.message || "")) $("message").textContent = j.message || "";
  $("queue").textContent = queue.length ? `Up next: ${queue.join(", ")}` : ""; $("queue").classList.toggle("hidden", !queue.length);
  fillList("now", (j.active || []).map(([n, s]) => `<li><span class="name">${esc(n)}</span><span class="step">${esc(s)}</span></li>`).join(""));
  $("nowBox").classList.toggle("hidden", over || !(j.active || []).length);
  $("finishedBox").classList.toggle("hidden", !(j.finished || []).length);
  fillList("finished", (j.finished || []).map(l => `<li class="${l.startsWith("✓") ? "ok" : "bad"}">${esc(l)}</li>`).join(""));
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
  $("open").classList.toggle("hidden", !over || j.state === "error" || (j.state === "stopped" && !done));
  if (!over || queue.length) setTimeout(poll, 700); else polling = false;
}, () => { polling = false; $("eta").textContent = ""; $("message").textContent = "Lost contact with subsnip. If its window was closed, run subsnip web again.";
  if (!$("locked")) { polling = true; setTimeout(poll, 3000); } }); };
let retryJob = null;
$("retry").onclick = () => retryJob && api("/api/start", { id: retryJob.id, songs: retryJob.songs, folder: retryJob.folder, own_folder: retryJob.own_folder,
  lyrics: $("lyrics").checked, bitrate: $("bitrate").value, workers: +$("workers").value }).then(r => { if (!r.error) showRun(); else say("runError", r.error); });
$("open").onclick = () => api("/api/open", {}).then(r => say("runError", r.error));
$("stop").onclick = () => { $("stop").disabled = true; $("stop").textContent = "Stopping…"; api("/api/stop", {}); };
$("again").onclick = () => { csv = null; $("link").value = ""; showCsv(); error(""); show("start"); };
$("viewRun").onclick = showRun;

// recent downloads (kept in this browser)
const HISTORY = "subsnip-history";
const pastDownloads = () => JSON.parse(localStorage.getItem(HISTORY) || "[]");
const remember = e => { const h = pastDownloads().filter(x => x.name !== e.name || x.folder !== e.folder); h.unshift(e);
  try { localStorage.setItem(HISTORY, JSON.stringify(h.slice(0, 15))); } catch { localStorage.setItem(HISTORY, JSON.stringify(h.slice(0, 5))); } };
const showHistory = () => {
  const h = pastDownloads(); $("history").classList.toggle("hidden", !h.length);
  $("historyList").innerHTML = h.map((x, i) => `<li><div class="t"><b>${esc(x.name)}</b>
    <span>${x.songs === 1 ? "1 song" : x.songs + " songs"}, ${new Date(x.at).toLocaleDateString()}</span></div>
    <div class="do"><button type="button" class="linkish" data-again="${i}">Download again</button>
    <button type="button" class="linkish" data-open="${i}">Open folder</button></div></li>`).join("");
  $("historyList").querySelectorAll("[data-again]").forEach(b => b.onclick = () => { const x = pastDownloads()[+b.dataset.again];
    folder = x.folder; showFolder(); $("ownFolder").checked = x.ownFolder;
    if (x.link) { csv = null; $("link").value = x.link; } else { csv = x.csv; $("link").value = ""; }
    showCsv(csv && csv.name);
    $("start").requestSubmit(); });
  $("historyList").querySelectorAll("[data-open]").forEach(b => b.onclick = () => { const x = pastDownloads()[+b.dataset.open];
    api("/api/open", { path: x.out || x.folder }).then(r => error(r.error)); });
};
showHistory();
poll_if_running();
function poll_if_running() { api("/api/status").then(j => { if (["running", "stopping"].includes(j.state)) showRun(); }); }
</script>
</body>
</html>
"""
