#!/usr/bin/env python3
"""subsnip: Spotify playlist (Exportify CSV) -> 1:1 official 320k MP3s with Spotify tags, cover and lyrics.

Matching, strictest first. Every hit must be an official release (YouTube Music
track metadata) within MAX_DIFF seconds of the Spotify length:
  1. ISRC search on YouTube Music (the recording's own ID, so the exact master)
  2. "artist title" search: artist listed, or exact same title (artist written in another script)
  3. the artist's own SoundCloud upload, same length
No match -> failed.txt. Never fan uploads, never a "close enough" version.

Re-run safe: songs already downloaded are skipped. Writes <csv name>.m3u8 in playlist order.
skip.txt in the music folder: songs to never download (see retag.load_skip).
"""
import argparse, csv, html, json, os, re, shutil, subprocess, sys, tempfile, threading, urllib.error, urllib.parse, urllib.request
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
if os.environ.get("YTDLP_PATH"):  # e.g. the nightly yt-dlp zipapp, when the system package is too old
    sys.path.insert(0, os.environ["YTDLP_PATH"])
import yt_dlp
import subsnip_retag as retag

__version__ = "1.5.0"
BITRATE = "320"  # kbps, max MP3 bitrate, ~140 MB per hour of music
MAX_DIFF = 3  # seconds allowed between Spotify and YouTube Music length
CANDIDATES = 5
BASE = {"quiet": True, "no_warnings": True, "noprogress": True, "js_runtimes": {"node": {}},
        **json.loads(os.environ.get("SUBSNIP_YTDLP_OPTS") or "{}")}  # extra yt-dlp options as JSON


class RateLimited(Exception):
    pass


def stop_if_rate_limited(e):
    # a rate-limited session makes every lookup fail; stop instead of marking the rest as missing
    if "rate-limited" in str(e):
        raise RateLimited()


def safe(s):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s).strip(" .")[:120]


def norm(s):
    return re.sub(r"[\W_]", "", s.casefold())  # unicode-aware, so Cyrillic etc. survive


def is_match(info, artist, title, seconds):
    if not info.get("track"):  # user uploads / music videos have no track metadata
        return False
    names = [norm(a) for a in (info.get("artists") or [])] + [norm(info.get("channel") or "")]
    same_title = norm(title) != "" and norm(info["track"]) == norm(title)  # artist may be spelled in another script
    if not (norm(artist) and norm(artist) in names) and not same_title:  # "!!!" normalises to nothing: title must match
        return False
    return abs((info.get("duration") or 0) - seconds) <= MAX_DIFF


def sc_match(e, artist, seconds):
    """Official SoundCloud upload: posted by the artist's own account, same length."""
    return norm(artist) != "" and norm(e.get("uploader") or "") == norm(artist) and abs((e.get("duration") or 0) - seconds) <= MAX_DIFF


def title_hint(found, title):
    """Search result title looks like the song (ignoring "(feat. ...)", " - Remastered" etc.)."""
    t, f = norm(bare_title(title)), norm(found or "")
    return bool(t) and (t in f or (bool(f) and f in t))


def bare_title(title):
    """Title without "(feat. ...)", "[Remastered]", " - Live" parts, the way YouTube Music often lists it."""
    return re.sub(r"\s+", " ", re.sub(r"\(.*?\)|\[.*?\]| - .*", "", title)).strip()


def ytm_urls(search, isrc, artist, title):
    seen = set()
    queries = ([(isrc, CANDIDATES)] if isrc else []) + [(f"{artist} {title}", CANDIDATES)]
    if bare_title(title) and bare_title(title) != title:  # extra words in the Spotify title can hide the song
        queries.append((f"{artist} {bare_title(title)}", CANDIDATES))
    for q, n in queries:
        res = search.extract_info(f"https://music.youtube.com/search?q={urllib.parse.quote_plus(q)}#songs", download=False)
        entries = (res.get("entries") or [])[:n]
        entries.sort(key=lambda e: not title_hint(e.get("title"), title))  # likely hits first; none dropped
        for e in entries:
            if e["url"] not in seen:
                seen.add(e["url"])
                yield e["url"]


def find(yt, isrc, artist, title, seconds):
    for url in ytm_urls(yt.search, isrc, artist, title):
        try:
            info = yt.fetch.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as err:
            stop_if_rate_limited(err)
            continue
        if is_match(info, artist, title, seconds):
            return info
    res = yt.search.extract_info(f"scsearch{CANDIDATES}:{artist} {title}", download=False)
    for e in res.get("entries") or []:
        if sc_match(e, artist, seconds):
            return {**e, "webpage_url": e["url"]}
    return None


_local = threading.local()
TMP_DIRS = []  # per-thread audio folders, removed when the download ends
CANCEL = threading.Event()  # set to stop a download (web Stop button): queued songs are dropped, running downloads aborted


def _check_cancel(_progress):
    if CANCEL.is_set():
        raise yt_dlp.utils.DownloadCancelled("stopped")


def worker_ytdl():
    """One search + one downloader per thread (YoutubeDL is not thread-safe; setting one up per song is slow)."""
    if not hasattr(_local, "fetch"):
        _local.tmp = tempfile.mkdtemp(prefix="subsnip-")
        TMP_DIRS.append(_local.tmp)
        _local.search = yt_dlp.YoutubeDL({**BASE, "extract_flat": True, "playlistend": CANDIDATES})
        _local.fetch = yt_dlp.YoutubeDL({**BASE, "format": "774/141/bestaudio", "outtmpl": os.path.join(_local.tmp, "a.%(ext)s"),
                                         "progress_hooks": [_check_cancel],
                                         "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                                             "preferredquality": BITRATE}]})  # cover comes from Spotify in retag
    return _local


def song(row, dest, covers, name, track, board):
    """Download one row to dest. Returns (failed.txt line or None, line for the finished list)."""
    if CANCEL.is_set():
        raise yt_dlp.utils.DownloadCancelled("stopped")
    title, artists = retag.row_info(row)
    seconds = int(row["Duration (ms)"]) / 1000
    fail = f"{', '.join(artists)} - {title}  ({int(seconds)//60}:{int(seconds)%60:02d})"
    board.stage(name, "searching")
    yt = worker_ytdl()
    try:
        info = find(yt, row.get("ISRC", "").strip(), artists[0], title, seconds)
        if not info:
            return fail, f"✗ {name}  (no exact match, skipped)"
        for f in os.listdir(yt.tmp):
            os.remove(os.path.join(yt.tmp, f))
        board.stage(name, "downloading")
        yt.fetch.process_ie_result(info, download=True)  # reuse the details find() already read: one YouTube round trip less
    except yt_dlp.utils.DownloadError as e:
        stop_if_rate_limited(e)
        return fail, f"✗ {name}  (error: {e})"
    board.stage(name, "tagging")
    retag.tag(row, os.path.join(yt.tmp, "a.mp3"), dest, covers, track, LYRICS)  # Spotify tags + cover + lyrics
    bad = retag.check(row, dest, covers)
    return None, (f"✓ {name}" if not bad else f"! {name}  (check failed: {'; '.join(bad)})")


class Board:
    """Live view: finished songs scroll up, the songs being worked on and the progress bar stay at the bottom.
    Without a terminal (piped, logged) it prints one line per finished song plus the bar."""
    SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def __init__(self, total):
        self.total, self.done, self.start = total, 0, time.monotonic()
        self.active = {}  # song name -> step
        self.lock = threading.Lock()
        self.live = sys.stdout.isatty()
        self.drawn = 0  # lines of the bottom block currently on screen
        self.tick = 0
        self.stop = threading.Event()
        if self.live:
            threading.Thread(target=self._loop, daemon=True).start()

    def say(self, text):
        with self.lock:  # the live block may already be on screen
            self._clear()
            print(text)
            self._draw()

    def stage(self, name, step):
        with self.lock:
            if step is None:  # cancelled before it finished
                self.active.pop(name, None)
            else:
                self.active[name] = step

    def finish(self, name, line):
        with self.lock:
            self.active.pop(name, None)
            self.done += 1
            self._clear()
            print(line)
            if not self.live:
                print(progress(self.done, self.total, time.monotonic() - self.start))
            self._draw()

    def close(self):
        self.stop.set()
        with self.lock:
            self._clear()
            sys.stdout.flush()

    def _loop(self):
        while not self.stop.wait(0.15):
            with self.lock:
                self.tick += 1
                self._clear()
                self._draw()

    def _clear(self):
        if self.live and self.drawn:
            sys.stdout.write(f"\x1b[{self.drawn}F\x1b[J")  # back to the block's first line, erase to the end
            self.drawn = 0

    def _draw(self):
        if not self.live:
            return sys.stdout.flush()
        width = shutil.get_terminal_size((80, 24)).columns
        spin = self.SPIN[self.tick % len(self.SPIN)]
        lines = [f"  {spin} {step:<11} {name}"[:width - 1] for name, step in self.active.items()]
        lines.append(progress(self.done, self.total, time.monotonic() - self.start)[:width - 1])
        sys.stdout.write("\n".join(lines) + "\n")
        sys.stdout.flush()
        self.drawn = len(lines)


def progress(done, total, elapsed, width=24):
    """Text progress bar with the time left, estimated from the average time per song so far."""
    filled = round(width * done / total)
    left = elapsed / done * (total - done) if done else 0
    eta = ("done" if done == total else "estimating time left" if not done else
           f"about {round(left / 60)} min left" if left >= 90 else f"about {max(round(left), 1)} s left")
    return f"  [{'█' * filled}{'░' * (width - filled)}] {done}/{total} · {eta}"


SPOTIFY = re.compile(r"(?:open\.spotify\.com/(?:intl-[\w-]+/)?|spotify:)(track|album|playlist)[/:]([A-Za-z0-9]{22})")
MAX_LINK_SONGS = 100  # Spotify's embed shows at most 100 songs; bigger playlists need the Exportify CSV


def spotify_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8")


def spotify_embed(kind, sid):
    """The public data of Spotify's embed player (no account or developer key needed)."""
    page = spotify_get(f"https://open.spotify.com/embed/{kind}/{sid}")
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
    if not m:
        raise ValueError("Spotify didn't return the song list; check the link")
    return json.loads(m.group(1))["props"]["pageProps"]["state"]["data"]["entity"]


def spotify_album_name(sid):
    """Album of a track, from its page ("Artist · Album · Song · 2020")."""
    m = re.search(r'<meta property="og:description" content="([^"]*)"', spotify_get(f"https://open.spotify.com/track/{sid}"))
    parts = html.unescape(m.group(1)).split(" · ") if m else []
    return parts[-3] if len(parts) >= 4 else ""


def spotify_rows(link):
    """Spotify track/album/EP/single link, or a playlist under 100 songs -> (name, rows like an Exportify CSV)."""
    kind, sid = SPOTIFY.search(link).groups()
    e = spotify_embed(kind, sid)
    items = [e] if kind == "track" else e.get("trackList") or []
    if kind == "playlist" and len(items) >= MAX_LINK_SONGS:
        raise ValueError(f"this playlist has {MAX_LINK_SONGS} or more songs; export it as a CSV at https://exportify.net")

    album_date = None
    if kind == "album" and items:  # one release date for the whole album: one lookup instead of one per song
        album_date = (spotify_embed("track", items[0]["uri"].split(":")[-1]).get("releaseDate") or {}).get("isoString")

    def row(item):
        tid = item["uri"].split(":")[-1]
        if kind == "track":
            t = e
        elif album_date and ", " not in item.get("subtitle", ""):  # one artist: the album list already has everything
            t = {"name": item["title"], "artists": [{"name": item["subtitle"]}], "releaseDate": {"isoString": album_date},
                 "isExplicit": item.get("isExplicit")}
        else:
            t = spotify_embed("track", tid)  # each track's own page has the separate artist names ("Tyler, The Creator")
        return {"Track URI": item["uri"], "Track Name": t["name"],
                "Artist Name(s)": ";".join(a["name"] for a in t.get("artists") or []),
                "Album Name": e["name"] if kind == "album" else spotify_album_name(tid),
                "Release Date": ((t.get("releaseDate") or {}).get("isoString") or "")[:10],
                "Duration (ms)": str(t.get("duration") or item["duration"]),
                "Explicit": "true" if t.get("isExplicit") else "false"}
    with ThreadPoolExecutor(10) as pool:
        rows = [r for r in pool.map(row, items) if all(retag.row_info(r))]
    return e["name"], rows


def load_rows(src):
    """(name, rows) from an Exportify CSV path or a Spotify link."""
    if SPOTIFY.search(src):
        return spotify_rows(src)
    return (os.path.splitext(os.path.basename(src))[0],
            [r for r in csv.DictReader(open(src, encoding="utf-8-sig")) if all(retag.row_info(r))])


BITRATES = ("128", "192", "256", "320")
LYRICS = True


def dest_path(out, row):
    title, artists = retag.row_info(row)
    return os.path.join(out, safe(f"{artists[0]} - {title}") + ".mp3")


def remove_tmp():
    """After the pool: no thread still writes there."""
    for d in TMP_DIRS:
        shutil.rmtree(d, ignore_errors=True)
    TMP_DIRS.clear()


def download(rows, out, stem, workers, board_cls=None, bitrate=BITRATE, lyrics=True):
    """Download rows into out. Returns (failed lines, rate limited?)."""
    global BITRATE, LYRICS
    BITRATE, LYRICS = bitrate, lyrics  # read by worker_ytdl / song; the pool below starts fresh threads, so every download uses these
    os.makedirs(out, exist_ok=True)
    covers = tempfile.mkdtemp(prefix="subsnip-")  # shared Spotify cover cache, separate from per-thread audio dirs
    TMP_DIRS.append(covers)
    skip = retag.load_skip(out)
    todo, seen = [], set()
    for i, row in enumerate(rows, 1):
        title, artists = retag.row_info(row)
        dest = dest_path(out, row)
        if f"{artists[0]} - {title}" in skip:
            continue
        if not os.path.exists(dest) and dest not in seen:  # skip done songs and playlist duplicates
            seen.add(dest)
            todo.append((row, dest, f"{artists[0]} - {title}", f"{i}/{len(rows)}"))
    board = (board_cls or Board)(len(todo))
    board.say(f"{len(rows) - len(todo)} already downloaded, {len(todo)} to go")
    if todo:
        board.say(f"Downloading {min(len(todo), workers)} at a time. The first song can take a minute.")
    failed, limited = [], False
    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(song, row, dest, covers, name, track, board): name for row, dest, name, track in todo}
        try:
            for fut in as_completed(futures):
                name = futures[fut]
                try:
                    miss, line = fut.result()
                    if miss:
                        failed.append(miss)
                except RateLimited:
                    limited = True
                    pool.shutdown(wait=False, cancel_futures=True)
                    break
                except Exception as e:  # one broken song (cover/lyrics/ffmpeg) must not stop the playlist
                    if CANCEL.is_set():  # stopped on purpose: drop the rest quietly
                        pool.shutdown(wait=False, cancel_futures=True)
                        board.stage(name, None)
                        continue
                    line = f"✗ {name}  (error: {e})"
                    failed.append(f"{name}  (error: {e})")
                board.finish(name, line)
        except KeyboardInterrupt:  # Ctrl+C: without this the pool would first download the whole queue
            CANCEL.set()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        finally:
            board.close()
    remove_tmp()
    write_m3u(os.path.join(out, f"{safe(stem)}.m3u8"), rows, out, skip)
    failed_txt = os.path.join(out, "failed.txt")
    if failed:
        with open(failed_txt, "w", encoding="utf-8") as f:
            f.write("\n".join(failed) + "\n")
    elif not limited and not CANCEL.is_set() and os.path.exists(failed_txt):
        os.remove(failed_txt)  # everything found now: an old list would only mislead
    return failed, limited


def write_m3u(path, rows, out, skip):
    with open(path, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        for row in rows:
            title, artists = retag.row_info(row)
            name = label = f"{artists[0]} - {title}"
            if name in skip:
                if not skip[name]:
                    continue
                name = label = skip[name]  # your own file: show its name, not the playlist's artist
            else:
                label = f"{', '.join(artists)} - {title}"
            name = safe(name) + ".mp3"
            if os.path.exists(os.path.join(out, name)):
                f.write(f"#EXTINF:{int(row['Duration (ms)']) // 1000},{label}\n{name}\n")


REQUIRED = {"Track URI", "Track Name", "Album Name", "Artist Name(s)", "Release Date", "Duration (ms)"}
HELP = """\
subsnip: your playlist as the exact same songs, in 320k MP3.

Just run "subsnip": it asks for your playlist file, then where the music should go,
and opens the folder when it's done.

commands:
  download [CSV|LINK] [FOLDER]
                          download the playlist (skips songs you already have)
  status [CSV|LINK] [FOLDER]
                          show which songs you have and which are missing, download nothing
  check CSV [FOLDER]      compare tags and covers with the playlist, change nothing
  retag CSV [FOLDER]      rewrite tags, cover and lyrics (audio untouched)
  clean CSV [FOLDER]      move songs no longer in the playlist to FOLDER/removed
  web                     open subsnip in your browser

CSV:     your playlist, exported at https://exportify.net
LINK:    a Spotify album, EP, single or song link, or a playlist under 100 songs
FOLDER:  where the music goes (default ~/Music/<csv, album or playlist name>)

examples:
  subsnip download ~/Downloads/my_playlist.csv
  subsnip download my_playlist.csv ~/Music/player
  subsnip download https://open.spotify.com/album/4yP0hdKOZPNshxUOjY0cZj
  subsnip check my_playlist.csv
  subsnip web             the same in your browser

Run "subsnip download -h" for download options.
Songs it can't match exactly go to FOLDER/failed.txt. Never a fake or a fan upload.

made by Dato Datukishvili (ddddaaaattttoooo)
"""


def clean(rows, out, skip):
    """Move songs that are no longer in the playlist (and their .lrc) to out/removed. Returns the moved names."""
    if not rows:  # an empty or broken CSV must not empty the music folder
        return []
    keep = {safe(skip.get(n) or n) + ".mp3" for n in (f"{a[0]} - {t}" for t, a in map(retag.row_info, rows))
            if not (n in skip and not skip[n])}
    gone = sorted(f for f in os.listdir(out) if f.lower().endswith(".mp3") and f not in keep)
    if gone:
        os.makedirs(os.path.join(out, "removed"), exist_ok=True)
    for f in gone:
        for ext in (".mp3", ".lrc"):
            src = os.path.join(out, os.path.splitext(f)[0] + ext)
            if os.path.exists(src):
                os.replace(src, os.path.join(out, "removed", os.path.basename(src)))
    return gone


def status(rows, out, skip):
    """(songs you have, names still missing) for a playlist, without downloading anything."""
    have, missing = 0, []
    for row in rows:
        title, artists = retag.row_info(row)
        name = f"{artists[0]} - {title}"
        if name in skip or os.path.exists(dest_path(out, row)):
            have += 1
        elif name not in missing:
            missing.append(name)
    return have, missing


def clean_path(text):
    """Path as typed or dragged into a terminal: strips quotes, file:// and backslash-escaped spaces."""
    t = text.strip()
    if len(t) > 1 and t[0] == t[-1] and t[0] in "'\"":
        t = t[1:-1]
    elif os.name != "nt":
        t = re.sub(r"\\(.)", r"\1", t)  # "my\ playlist.csv" -> "my playlist.csv"
    if t.startswith("file://"):
        t = urllib.parse.unquote(t[7:])
        if re.match(r"/[A-Za-z]:", t):  # file:///C:/... on Windows
            t = t[1:]
    return os.path.expanduser(t)


def csv_problem(path):
    """Why path can't be used as the playlist, or None if it's a valid Exportify CSV."""
    if not os.path.isfile(path):
        return f"no such file: {path}"
    with open(path, encoding="utf-8-sig") as f:
        missing = REQUIRED - set(next(csv.reader(f), []))
    if missing:
        return f"{path} is not an Exportify CSV (missing: {', '.join(sorted(missing))}). Export it at https://exportify.net"
    return None


def ask_paths():
    """Interactive mode: ask for the playlist CSV first, then where the music should go."""
    print("Paste a Spotify link (album, EP, single, or a playlist under 100 songs),")
    print("or your playlist file from exportify.net (opening it in your browser): click Export, then drag the .csv here.")
    open_folder("https://exportify.net")  # quietly: a browser started from here would print its logs into the prompt
    while True:
        text = input("Spotify link or playlist CSV: ").strip()
        if SPOTIFY.search(text):
            return text, clean_path(input("\nWhere should the music go? Folder (Enter for ~/Music/<album or playlist name>): ")) or None
        path = clean_path(text)
        problem = csv_problem(path) if path else "please give a Spotify link or the .csv file"
        if not problem:
            break
        print(f"  {problem}")
    default = retag.default_dir(path)
    print("\nWhere should the music go? Type or drag a folder here.")
    folder = clean_path(input(f"Folder (Enter for {default}): "))
    return path, folder or None


def open_folder(path):
    """Open a folder (file manager) or URL (browser) with the system default app, silently, best effort."""
    try:
        if os.name == "nt":
            os.startfile(path)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:  # no file manager (server, SSH): the printed path is enough
        pass


def workers_arg(v):
    n = int(v)
    if not 1 <= n <= 10:
        raise argparse.ArgumentTypeError("use 1 to 10")
    return n


def main():
    p = argparse.ArgumentParser(prog="subsnip", usage="subsnip [{download,status,check,retag,clean} [CSV] [FOLDER]] | subsnip web",
                                description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter, add_help=False)
    p.add_argument("-h", "--help", action="help", help=argparse.SUPPRESS)
    p.add_argument("-V", "--version", action="version", version=f"subsnip {__version__}", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", metavar="")
    cmds = {}
    for name, text in [("download", "download the playlist"),
                       ("status", "show which songs you have and which are missing"), ("check", "compare tags and covers with the playlist"),
                       ("retag", "rewrite tags, cover and lyrics"),
                       ("clean", "move songs no longer in the playlist to FOLDER/removed")]:
        c = cmds[name] = sub.add_parser(name, help=text, description=text)
        c.add_argument("csv", nargs="?", help="playlist CSV from exportify.net (asked for if left out)")
        c.add_argument("folder", nargs="?", help="music folder (default ~/Music/<csv name>)")
    sub.add_parser("web", help="open subsnip in your browser", description="open subsnip in your browser")
    d = cmds["download"]
    d.add_argument("--workers", type=workers_arg, default=3, help="songs downloaded at once (default 3; more hits YouTube rate limits sooner)")
    d.add_argument("--bitrate", choices=BITRATES, default="320", help="MP3 quality in kbps (default 320)")
    d.add_argument("--no-lyrics", action="store_true", help="skip lyrics (a bit faster)")
    a = p.parse_args()
    if not a.cmd and sys.stdin.isatty():  # plain "subsnip": guided download
        a = argparse.Namespace(cmd="download", csv=None, folder=None, workers=3, bitrate="320", no_lyrics=False)
    guided = not getattr(a, "csv", None)  # asked interactively: open the folder at the end
    if not a.cmd:
        sys.exit(HELP)
    if a.cmd == "web":
        for tool in ["ffmpeg", "ffprobe", "node"]:
            if not shutil.which(tool):
                sys.exit(f"subsnip: {tool} not found. Install it first (see README, Requirements)")
        import subsnip_web
        return subsnip_web.serve()
    if not a.csv:
        if not sys.stdin.isatty():
            sys.exit("subsnip: give the playlist CSV, e.g. subsnip download my_playlist.csv")
        try:
            a.csv, a.folder = ask_paths()
        except (EOFError, KeyboardInterrupt):
            sys.exit("\ncancelled")
        print()
    elif not SPOTIFY.search(a.csv) and (problem := csv_problem(a.csv)):
        sys.exit(f"subsnip: {problem}")
    for tool in [] if a.cmd == "status" else ["ffmpeg", "ffprobe"] + (["node"] if a.cmd == "download" else []):
        if not shutil.which(tool):
            sys.exit(f"subsnip: {tool} not found. Install it first (see README, Requirements)")
    link = bool(SPOTIFY.search(a.csv))
    if link and a.cmd not in ("download", "status"):
        sys.exit(f"subsnip: {a.cmd} needs the playlist CSV; Spotify links work with download and status")
    out = a.folder or (None if link else retag.default_dir(a.csv))
    if a.cmd == "clean":
        rows = [r for r in csv.DictReader(open(a.csv, encoding="utf-8-sig")) if all(retag.row_info(r))]
        gone = clean(rows, out, retag.load_skip(out)) if os.path.isdir(out) else []
        for f in gone:
            print(f"removed: {f}")
        return print(f"{len(gone)} moved to {os.path.join(out, 'removed')}" if gone else "nothing to clean")
    if a.cmd not in ("download", "status"):
        return retag.run(a.csv, out, a.cmd == "check")
    if link:
        print("Reading the songs from Spotify…", flush=True)
    try:
        stem, rows = load_rows(a.csv)
    except (ValueError, urllib.error.URLError) as e:
        sys.exit(f"subsnip: {e}")
    out = out or os.path.expanduser(f"~/Music/{safe(stem)}")
    if a.cmd == "status":
        have, missing = status(rows, out, retag.load_skip(out))
        print("".join(f"missing: {n}\n" for n in missing) + f"{have} of {len(rows)} in {out}, {len(missing)} missing")
        return
    try:
        failed, limited = download(rows, out, stem, a.workers, bitrate=a.bitrate, lyrics=not a.no_lyrics)
    except KeyboardInterrupt:
        remove_tmp()
        sys.exit("\nstopped; finished songs are kept, run it again to get the rest")
    if failed:
        print(f"{len(failed)} not found, see {out}/failed.txt")
    if limited:
        sys.exit("YouTube rate limit hit; wait an hour and re-run (finished songs are skipped)")
    print(f"done, music is in {out}")
    if guided:
        open_folder(out)


if __name__ == "__main__":
    main()
