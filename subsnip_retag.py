#!/usr/bin/env python3
"""Rewrite tags + cover of downloaded MP3s from the Exportify CSV and Spotify's own album art.

Used by `subsnip retag` and `subsnip check`.
"""
import csv, json, os, re, shutil, ssl, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
import certifi
from mutagen.id3 import ID3, SYLT, TCON, TPUB, TSRC, TXXX, USLT

# System store can lack the root (Windows fetches roots lazily, macOS python.org has none): add certifi's.
# System store stays loaded so antivirus/proxy roots on Windows keep working.
_ssl = ssl.create_default_context()
_ssl.load_verify_locations(certifi.where())
urllib.request.install_opener(urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ssl)))

_covers = {}  # Spotify image id -> local jpg, so one album is fetched once


def safe(s):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s).strip(" .")[:120]


def load_skip(d):
    """skip.txt in the music folder: "Artist - Title" skips a song; "Artist - Title = Other File" also
    puts Other File.mp3 (your own version) in its place in the playlist. Neither is downloaded or retagged."""
    skip = {}
    p = os.path.join(d, "skip.txt")
    for line in open(p, encoding="utf-8") if os.path.exists(p) else []:
        if line.strip() and not line.startswith("#"):
            name, _, repl = line.partition("=")
            skip[name.strip()] = repl.strip() or None
    return skip


def row_info(row):
    artists = [a.strip() for a in row["Artist Name(s)"].split(";") if a.strip()]
    return row["Track Name"].strip(), artists


def length(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                capture_output=True, text=True, check=True).stdout)


def trusted(url, *hosts):
    """https and on one of these sites. Playlist files come from anywhere: their links must not reach other addresses or files."""
    if not re.fullmatch(r"https://[!-\[\]-~]+", url or ""):  # no line breaks, spaces or backslashes: parsers disagree about them
        return False
    u = urllib.parse.urlsplit(url)
    return any(u.hostname == h or (u.hostname or "").endswith("." + h) for h in hosts)


COVER_HOSTS = "ytimg.com", "yt3.ggpht.com", "yt3.googleusercontent.com", "lh3.googleusercontent.com", "sndcdn.com"


def open_on(url, *hosts):
    """Open url, following redirects only while they stay on these sites."""
    class SameSites(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not trusted(newurl, *hosts):
                raise urllib.error.URLError(f"redirected to another site: {newurl}")
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    if not trusted(url, *hosts):
        raise urllib.error.URLError(f"not an allowed site: {url}")
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ssl), SameSites)
    return opener.open(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20)


def linked_cover(url, tmpdir):
    """Cover of a YouTube Music or SoundCloud song as a square JPG (YouTube's have bars left and right); None if it has none."""
    if not trusted(url, *COVER_HOSTS):
        return None
    if not os.path.exists(_covers.get(url, "")):
        fd, part = tempfile.mkstemp(suffix=".jpg", dir=tmpdir)
        os.close(fd)
        with open_on(url, *COVER_HOSTS) as r, open(part + ".in", "wb") as f:
            shutil.copyfileobj(r, f)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", part + ".in", "-frames:v", "1", "-q:v", "2", "-vf",
                        "crop='min(iw,ih)':'min(iw,ih)',scale='min(iw,1000)':-1", part], check=True, timeout=60)
        _covers[url] = part
    return _covers[url]


def row_cover(row, tmpdir):
    return cover(row["Track URI"], tmpdir) if row["Track URI"].startswith("spotify:") else linked_cover(row.get("Cover"), tmpdir)


def cover(track_uri, tmpdir):
    tid = track_uri.split(":")[-1]
    url = f"https://open.spotify.com/oembed?url=https://open.spotify.com/track/{tid}"
    with urllib.request.urlopen(url, timeout=20) as r:
        thumb = json.load(r)["thumbnail_url"]
    img = thumb.rsplit("/", 1)[1]
    img = "ab67616d0000b273" + img[16:] if img.startswith("ab67616d") else img  # 300px id -> 640px id
    if not os.path.exists(_covers.get(img, "")):  # cache can point into an already-deleted tmpdir
        path = os.path.join(tmpdir, img + ".jpg")
        fd, part = tempfile.mkstemp(dir=tmpdir)  # two songs of one album can get here at once: never show a half-written cover
        os.close(fd)
        urllib.request.urlretrieve(f"https://i.scdn.co/image/{img}", part)
        os.replace(part, path)
        _covers[img] = path
        time.sleep(0.2)
    return _covers[img]


def lyrics(row):
    """(synced, plain) lyrics from LRCLIB matched on artist/title/album/length; (None, None) if not found."""
    title, artists = row_info(row)
    q = urllib.parse.urlencode({"artist_name": artists[0], "track_name": title, "album_name": row["Album Name"].strip(),
                                "duration": round(int(row["Duration (ms)"]) / 1000)})
    req = urllib.request.Request(f"https://lrclib.net/api/get?{q}", headers={"User-Agent": "subsnip/1.0 (https://gitlab.com/ddddaaaattttoooo/subsnip)"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        d = search_lyrics(artists[0], title, int(row["Duration (ms)"]) / 1000)
    return d.get("syncedLyrics"), d.get("plainLyrics")


def norm(s):
    return re.sub(r"[\W_]", "", s.casefold())  # unicode-aware: Cyrillic or Georgian must not become "" and match anything


def search_lyrics(artist, title, seconds):
    """Looser LRCLIB search for when titles differ ("feat." etc); same artist, title and length within 3 s."""
    q = urllib.parse.urlencode({"q": f"{artist} {title}"})
    req = urllib.request.Request(f"https://lrclib.net/api/search?{q}", headers={"User-Agent": "subsnip/1.0 (https://gitlab.com/ddddaaaattttoooo/subsnip)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        hits = json.load(r)
    a, t = norm(artist), norm(re.sub(r"\(.*?\)|\[.*?\]| - .*", "", title))
    ok = [h for h in hits if a and t and a in norm(h.get("artistName") or "") and t in norm(h.get("trackName") or "")
          and abs((h.get("duration") or 0) - seconds) <= 3 and not h.get("instrumental")]
    ok.sort(key=lambda h: not h.get("syncedLyrics"))  # prefer synced
    return ok[0] if ok else {}


def lrc_lines(synced):
    """[mm:ss.xx]text lines -> [(text, ms)] for the embedded SYLT frame."""
    return [(t.strip(), round((int(m) * 60 + float(sec)) * 1000))
            for m, sec, t in re.findall(r"^\[(\d+):(\d+(?:\.\d+)?)\](.*)$", synced, re.M)]


def add_lyrics(row, path, fetch=True):
    """ISRC/label/genre/explicit tags, plain lyrics (players without synced lyrics),
    embedded synced lyrics (SYLT) and a synced .lrc next to the MP3 (most players with synced lyrics)."""
    synced = plain = None
    if fetch:  # fetch=False: tags only, no lyrics lookup
        try:
            synced, plain = lyrics(row)
        except (OSError, ValueError):  # LRCLIB down: the song is fine, keep its other tags; retag adds lyrics later
            pass
    tags = ID3(path)
    for frame, value in [(TSRC, row.get("ISRC")), (TPUB, row.get("Record Label")), (TCON, row.get("Genres"))]:
        if (value or "").strip():
            tags.setall(frame.__name__, [frame(encoding=3, text=[v.strip() for v in (value.split(",") if frame is TCON else [value])])])
    if row.get("Explicit") == "true":
        tags.setall("TXXX:ITUNESADVISORY", [TXXX(encoding=3, desc="ITUNESADVISORY", text="1")])
    if synced:
        with open(os.path.splitext(path)[0] + ".lrc", "w", encoding="utf-8") as f:
            f.write(synced + "\n")
        tags.setall("SYLT", [SYLT(encoding=3, lang="eng", format=2, type=1, desc="", text=lrc_lines(synced))])
    if plain or synced:
        text = plain or re.sub(r"^\[[^\]]*\] ?", "", synced, flags=re.M)
        tags.setall("USLT", [USLT(encoding=3, lang="eng", desc="", text=text)])
    tags.save(v2_version=3)
    return bool(synced), bool(plain or synced)


def tag(row, src, dest, tmpdir, track=None, with_lyrics=True):
    """Write src audio to dest with Spotify tags and album cover (src may equal dest).
    track: "n/total", the song's place in the playlist, so players that ignore .m3u8 still play in order."""
    title, artists = row_info(row)
    art = row_cover(row, tmpdir)
    out = dest + ".tmp.mp3"
    try:
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-y", "-i", src, *(["-i", art] if art else []),
            "-map", "0:a", *(["-map", "1"] if art else []), "-c", "copy", "-map_metadata", "-1", "-id3v2_version", "3",
            "-metadata", f"title={title}", "-metadata", f"artist={', '.join(artists)}",
            "-metadata", f"album_artist={artists[0]}", "-metadata", f"album={row['Album Name'].strip()}",
            "-metadata", f"date={row['Release Date'][:4]}",
            *(["-metadata", f"track={track}"] if track else []),
            *(["-metadata:s:v", "title=Album cover", "-metadata:s:v", "comment=Cover (front)"] if art else []),
            out,
        ], check=True)
    except BaseException:
        if os.path.exists(out):  # half-written
            os.remove(out)
        raise
    os.replace(out, dest)
    return add_lyrics(row, dest, with_lyrics)


def check(row, path, tmpdir):
    """Return list of problems: tags differ from CSV or cover differs from Spotify's image."""
    title, artists = row_info(row)
    want = {"title": title, "artist": ", ".join(artists), "album_artist": artists[0],
            "album": row["Album Name"].strip(), "date": row["Release Date"][:4]}
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json", path],
                                      capture_output=True, text=True, check=True).stdout)
    have = {k.lower(): v for k, v in probe.get("format", {}).get("tags", {}).items()}
    bad = [f"{k}: {have.get(k)!r} != {v!r}" for k, v in want.items() if (have.get(k) or "") != v]
    embedded = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-map", "0:v", "-c", "copy", "-f", "image2pipe", "-"],
                              capture_output=True).stdout
    art = row_cover(row, tmpdir)
    if art and embedded != open(art, "rb").read():
        bad.append("cover differs from the original")
    return bad


def default_dir(csv_path):
    return os.path.expanduser(f"~/Music/{os.path.splitext(os.path.basename(csv_path))[0]}")


def run(csv_path, d, checking):
    """Retag (or with checking, only verify) every downloaded song of the CSV in folder d."""
    done, seen = 0, set()
    skip = load_skip(d)
    rows = [r for r in csv.DictReader(open(csv_path, encoding="utf-8-sig")) if all(row_info(r))]
    with tempfile.TemporaryDirectory() as tmp:
        for i, row in enumerate(rows, 1):
            title, artists = row_info(row)
            if f"{artists[0]} - {title}" in skip:
                continue
            p = os.path.join(d, safe(f"{artists[0]} - {title}") + ".mp3")
            if not os.path.exists(p) or p in seen:  # playlist duplicates keep their first position
                continue
            seen.add(p)
            try:
                if checking:
                    for b in check(row, p, tmp):
                        print(f"BAD {os.path.basename(p)}: {b}", flush=True)
                else:
                    synced, any_ = tag(row, p, p, tmp, f"{i}/{len(rows)}")
                    if not any_:
                        print(f"no lyrics: {os.path.basename(p)}", flush=True)
                    elif not synced:
                        print(f"plain lyrics only: {os.path.basename(p)}", flush=True)
                done += 1
            except Exception as e:  # keep going; the file is untouched if ffmpeg/cover failed
                print(f"failed: {p}: {e}", flush=True)
    print(f"{'checked' if checking else 'retagged'} {done}")


if __name__ == "__main__":
    checking = sys.argv[1] == "--check"
    if checking:
        sys.argv.pop(1)
    run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else default_dir(sys.argv[1]), checking)
