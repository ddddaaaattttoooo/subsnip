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
import argparse, csv, json, os, re, shutil, subprocess, sys, tempfile, threading, urllib.parse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
if os.environ.get("YTDLP_PATH"):  # e.g. the nightly yt-dlp zipapp, when the system package is too old
    sys.path.insert(0, os.environ["YTDLP_PATH"])
import yt_dlp
import subsnip_retag as retag

__version__ = "1.2.1"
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
    return re.sub(r'[\\/:*?"<>|]', "_", s).strip(" .")[:120]


def norm(s):
    return re.sub(r"[\W_]", "", s.casefold())  # unicode-aware, so Cyrillic etc. survive


def is_match(info, artist, title, seconds):
    if not info.get("track"):  # user uploads / music videos have no track metadata
        return False
    names = [norm(a) for a in (info.get("artists") or [])] + [norm(info.get("channel") or "")]
    same_title = norm(title) != "" and norm(info["track"]) == norm(title)  # artist may be spelled in another script
    if norm(artist) not in names and not same_title:
        return False
    return abs((info.get("duration") or 0) - seconds) <= MAX_DIFF


def sc_match(e, artist, seconds):
    """Official SoundCloud upload: posted by the artist's own account, same length."""
    return norm(e.get("uploader") or "") == norm(artist) and abs((e.get("duration") or 0) - seconds) <= MAX_DIFF


def title_hint(found, title):
    """Search result title looks like the song (ignoring "(feat. ...)", " - Remastered" etc.)."""
    t, f = norm(re.sub(r"\(.*?\)|\[.*?\]| - .*", "", title)), norm(found or "")
    return bool(t) and (t in f or (bool(f) and f in t))


def ytm_urls(search, isrc, artist, title):
    seen = set()
    for q, n in ([(isrc, 2)] if isrc else []) + [(f"{artist} {title}", CANDIDATES)]:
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


def worker_ytdl():
    """One search + one downloader per thread (YoutubeDL is not thread-safe; setting one up per song is slow)."""
    if not hasattr(_local, "fetch"):
        _local.tmp = tempfile.mkdtemp()
        _local.search = yt_dlp.YoutubeDL({**BASE, "extract_flat": True, "playlistend": CANDIDATES})
        _local.fetch = yt_dlp.YoutubeDL({**BASE, "format": "774/141/bestaudio", "outtmpl": os.path.join(_local.tmp, "a.%(ext)s"),
                                         "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                                             "preferredquality": BITRATE}]})  # cover comes from Spotify in retag
    return _local


def song(row, dest, covers, name, track, board):
    """Download one row to dest. Returns (failed.txt line or None, line for the finished list)."""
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
    retag.tag(row, os.path.join(yt.tmp, "a.mp3"), dest, covers, track)  # Spotify tags + cover + lyrics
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

    def stage(self, name, step):
        with self.lock:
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
  download [CSV] [FOLDER] download the playlist (skips songs you already have)
  check CSV [FOLDER]      compare tags and covers with the playlist, change nothing
  retag CSV [FOLDER]      rewrite tags, cover and lyrics (audio untouched)
  clean CSV [FOLDER]      move songs no longer in the playlist to FOLDER/removed

CSV:     your playlist, exported at https://exportify.net
FOLDER:  where the music goes (default ~/Music/<csv name>)

examples:
  subsnip download ~/Downloads/my_playlist.csv
  subsnip download my_playlist.csv ~/Music/player
  subsnip check my_playlist.csv

Run "subsnip download -h" for download options.
Songs it can't match exactly go to FOLDER/failed.txt. Never a fake or a fan upload.

made by ddddaaaattttoooo
"""


def clean(rows, out, skip):
    """Move songs that are no longer in the playlist (and their .lrc) to out/removed. Returns the moved names."""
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


def clean_path(text):
    """Path as typed or dragged into a terminal: strips quotes, file:// and backslash-escaped spaces."""
    t = text.strip()
    if len(t) > 1 and t[0] == t[-1] and t[0] in "'\"":
        t = t[1:-1]
    elif os.name != "nt":
        t = re.sub(r"\\(.)", r"\1", t)  # "my\ playlist.csv" -> "my playlist.csv"
    if t.startswith("file://"):
        t = urllib.parse.unquote(t[7:])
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
    print("Your playlist file from exportify.net (opening it in your browser).")
    print("Click Export next to your playlist, then type or drag the .csv here.")
    open_folder("https://exportify.net")  # quietly: a browser started from here would print its logs into the prompt
    while True:
        path = clean_path(input("Playlist CSV: "))
        problem = csv_problem(path) if path else "please give the .csv file"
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


def main():
    p = argparse.ArgumentParser(prog="subsnip", usage="subsnip [{download,check,retag,clean} [CSV] [FOLDER]]",
                                description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter, add_help=False)
    p.add_argument("-h", "--help", action="help", help=argparse.SUPPRESS)
    p.add_argument("-V", "--version", action="version", version=f"subsnip {__version__}", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", metavar="")
    cmds = {}
    for name, text in [("download", "download the playlist"), ("check", "compare tags and covers with the playlist"),
                       ("retag", "rewrite tags, cover and lyrics"),
                       ("clean", "move songs no longer in the playlist to FOLDER/removed")]:
        c = cmds[name] = sub.add_parser(name, help=text, description=text)
        c.add_argument("csv", nargs="?", help="playlist CSV from exportify.net (asked for if left out)")
        c.add_argument("folder", nargs="?", help="music folder (default ~/Music/<csv name>)")
    d = cmds["download"]
    d.add_argument("--workers", type=int, default=3, help="songs downloaded at once (default 3; more hits YouTube rate limits sooner)")
    a = p.parse_args()
    if not a.cmd and sys.stdin.isatty():  # plain "subsnip": guided download
        a = argparse.Namespace(cmd="download", csv=None, folder=None, workers=3)
    guided = not getattr(a, "csv", None)  # asked interactively: open the folder at the end
    if not a.cmd:
        sys.exit(HELP)
    if not a.csv:
        if not sys.stdin.isatty():
            sys.exit("subsnip: give the playlist CSV, e.g. subsnip download my_playlist.csv")
        try:
            a.csv, a.folder = ask_paths()
        except (EOFError, KeyboardInterrupt):
            sys.exit("\ncancelled")
        print()
    elif (problem := csv_problem(a.csv)):
        sys.exit(f"subsnip: {problem}")
    for tool in ["ffmpeg", "ffprobe"] + (["node"] if a.cmd == "download" else []):
        if not shutil.which(tool):
            sys.exit(f"subsnip: {tool} not found. Install it first (see README, Requirements)")
    out = a.folder or retag.default_dir(a.csv)
    if a.cmd == "clean":
        rows = [r for r in csv.DictReader(open(a.csv, encoding="utf-8-sig")) if all(retag.row_info(r))]
        gone = clean(rows, out, retag.load_skip(out)) if os.path.isdir(out) else []
        for f in gone:
            print(f"removed: {f}")
        return print(f"{len(gone)} moved to {os.path.join(out, 'removed')}" if gone else "nothing to clean")
    if a.cmd != "download":
        return retag.run(a.csv, out, a.cmd == "check")
    csv_path = a.csv
    stem = os.path.splitext(os.path.basename(csv_path))[0]
    os.makedirs(out, exist_ok=True)
    rows = [r for r in csv.DictReader(open(csv_path, encoding="utf-8-sig")) if all(retag.row_info(r))]
    covers = tempfile.mkdtemp()  # shared Spotify cover cache, separate from per-thread audio dirs
    skip = retag.load_skip(out)
    todo, seen = [], set()
    for i, row in enumerate(rows, 1):
        title, artists = retag.row_info(row)
        dest = os.path.join(out, safe(f"{artists[0]} - {title}") + ".mp3")
        if f"{artists[0]} - {title}" in skip:
            continue
        if not os.path.exists(dest) and dest not in seen:  # skip done songs and playlist duplicates
            seen.add(dest)
            todo.append((row, dest, f"{artists[0]} - {title}", f"{i}/{len(rows)}"))
    print(f"{len(rows) - len(todo)} already downloaded, {len(todo)} to go", flush=True)
    if todo:
        print(f"Downloading {min(len(todo), a.workers)} at a time. The first song can take a minute.", flush=True)
    failed, limited = [], False
    board = Board(len(todo))
    with ThreadPoolExecutor(a.workers) as pool:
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
                    line = f"✗ {name}  (error: {e})"
                board.finish(name, line)
        finally:
            board.close()
    write_m3u(os.path.join(out, f"{stem}.m3u8"), rows, out, skip)
    if failed:
        with open(os.path.join(out, "failed.txt"), "w") as f:
            f.write("\n".join(failed) + "\n")
        print(f"{len(failed)} not found, see {out}/failed.txt")
    if limited:
        sys.exit("YouTube rate limit hit; wait an hour and re-run (finished songs are skipped)")
    print(f"done, music is in {out}")
    if guided:
        open_folder(out)


if __name__ == "__main__":
    main()
