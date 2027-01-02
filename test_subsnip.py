import subsnip as exact, subsnip_retag as retag

t = lambda **k: {"track": "x", "artists": [], "channel": "", "duration": 100, **k}
assert exact.is_match(t(track="feelz", artists=["Lil Peep"]), "Lil Peep", "feelz", 101)
assert not exact.is_match(t(track="feelz", artists=["Lil Peep"]), "Lil Peep", "feelz", 110)       # wrong length
assert not exact.is_match({**t(artists=["Lil Peep"]), "track": None}, "Lil Peep", "feelz", 100)    # user upload
assert exact.is_match(t(track="ШКОЛЬНИК", artists=["Пошлая Молли"]), "Poshlaya Molly", "ШКОЛЬНИК", 100)  # Cyrillic artist
assert not exact.is_match(t(track="?????", artists=["Other"]), "Che", "?????", 100)                 # empty title never matches
assert exact.sc_match({"uploader": "wifiskeleton", "duration": 106}, "wifiskeleton", 105.9)
assert not exact.sc_match({"uploader": "Jayy!", "duration": 106}, "wifiskeleton", 105.9)           # fan reupload
assert retag.lrc_lines("[00:12.50] hello\n[01:02.00]world\nnot a line") == [("hello", 12500), ("world", 62000)]
print("ok")
import tempfile, os
d = tempfile.mkdtemp(); open(os.path.join(d, "skip.txt"), "w").write("# c\nA - b = C - d\nX - y\n")
assert retag.load_skip(d) == {"A - b": "C - d", "X - y": None}
print("ok skip")
assert exact.title_hint("feelz", "feelz") and exact.title_hint("Nightmare", "Nightmare - Remastered 2020")
assert exact.title_hint("ШКОЛЬНИК", "ШКОЛЬНИК (feat. Молодой Платон)")
assert not exact.title_hint("ghost girl", "feelz") and not exact.title_hint(None, "feelz") and not exact.title_hint("x", "?????")
print("ok hint")
d = tempfile.mkdtemp()
for f in ["A - x.mp3", "A - x.lrc", "Old - y.mp3", "Old - y.lrc", "Mine - z.mp3", "notes.txt"]:
    open(os.path.join(d, f), "w").close()
rows = [{"Track Name": "x", "Artist Name(s)": "A"}, {"Track Name": "z", "Artist Name(s)": "W"}]
assert exact.clean(rows, d, {"W - z": "Mine - z"}) == ["Old - y.mp3"]          # own replacement file is kept
assert sorted(os.listdir(os.path.join(d, "removed"))) == ["Old - y.lrc", "Old - y.mp3"]
assert sorted(os.listdir(d)) == ["A - x.lrc", "A - x.mp3", "Mine - z.mp3", "notes.txt", "removed"]
print("ok clean")
home = os.path.expanduser("~")
assert exact.clean_path("  '/a/my playlist.csv' ") == "/a/my playlist.csv"          # dragged, quoted
assert exact.clean_path("/a/my\\ playlist.csv") == "/a/my playlist.csv"              # dragged, escaped
assert exact.clean_path("file:///a/my%20playlist.csv") == "/a/my playlist.csv"       # dragged from some file managers
assert exact.clean_path("~/Music") == os.path.join(home, "Music") and exact.clean_path("") == ""
assert exact.csv_problem("/nope.csv").startswith("no such file")
print("ok paths")
assert exact.progress(1, 4, 60) == "  [██████░░░░░░░░░░░░░░░░░░] 1/4 · about 3 min left"
assert exact.progress(9, 10, 90).endswith("about 10 s left") and exact.progress(5, 5, 10).endswith("5/5 · done")
print("ok progress")
m = lambda l: exact.SPOTIFY.search(l) and exact.SPOTIFY.search(l).groups()
assert m("https://open.spotify.com/album/4yP0hdKOZPNshxUOjY0cZj?si=abc") == ("album", "4yP0hdKOZPNshxUOjY0cZj")
assert m("https://open.spotify.com/intl-de/track/3QFInJAm9eyaho5vBzxInN") == ("track", "3QFInJAm9eyaho5vBzxInN")
assert m("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M") == ("playlist", "37i9dQZF1DXcBWIGoYBM5M")
assert not m("https://open.spotify.com/artist/1Xyo4u8uXC1ZmMpatF05PJ") and not m("my_playlist.csv")
print("ok links")
import subsnip_web, threading, http.server, urllib.request, json
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), subsnip_web.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
def get(path, token=None, host=None):
    h = {**({"X-Token": token} if token else {}), **({"Host": host} if host else {})}
    try:
        r = urllib.request.urlopen(urllib.request.Request(base + path, headers=h))
        return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, ""
T, K = subsnip_web.TOKEN, subsnip_web.KEY["value"]
assert get("/api/status")[0] == 403 and get("/api/status", "wrong")[0] == 403  # no token: other sites and programs can't use the API
assert get("/api/status", T, host="evil.example:80")[0] == 403                 # DNS rebinding refused
assert T not in get("/")[1] and T not in get("/?k=wrong")[1]                   # the page alone never reveals the token
assert T in get(f"/?k={K}")[1] and T not in get(f"/?k={K}")[1]                 # the launch key hands it over exactly once
assert get("/api/status", T)[0] == 200
fr = urllib.request.urlopen(base + "/").headers
assert fr["X-Frame-Options"] == "DENY" and "frame-ancestors 'none'" in fr["Content-Security-Policy"]  # can't be framed
d = tempfile.mkdtemp(); os.mkdir(os.path.join(d, "Music")); os.mkdir(os.path.join(d, ".hidden"))
assert subsnip_web.list_dirs(d)["dirs"] == ["Music"]
lp = subsnip_web.launch_page("http://127.0.0.1:1/?k=x")
assert lp.startswith("<!doctype html>") and "<html>" in lp and "url=http://127.0.0.1:1/?k=x" in lp  # detected as HTML, not text
srv.shutdown()
print("ok web")
import subsnip_sound
assert subsnip_sound.DONE_MP3[:3] in (b"ID3", b"\xff\xfb", b"\xff\xf3") or subsnip_sound.DONE_MP3[0] == 0xff
print("ok sound")
assert exact.bare_title("ШКОЛЬНИК (feat. Молодой Платон)") == "ШКОЛЬНИК" and exact.bare_title("Nightmare - Remastered 2020") == "Nightmare"
assert exact.bare_title("feelz") == "feelz" and exact.bare_title("(intro)") == ""
class S:
    def __init__(s): s.q = []
    def extract_info(s, url, download=False):
        s.q.append(urllib.parse.unquote_plus(url.split("q=")[1].split("#")[0])); return {"entries": []}
import urllib.parse
s = S(); list(exact.ytm_urls(s, "", "A", "x (feat. B)")); assert s.q == ["A x (feat. B)", "A x"]
s = S(); list(exact.ytm_urls(s, "ISRC1", "A", "x")); assert s.q == ["ISRC1", "A x"]
d = tempfile.mkdtemp(); open(os.path.join(d, "failed.txt"), "w").write("old\n")
exact.download([], d, "p", 1, board_cls=type("B", (), {"__init__": lambda s, n: None, "say": lambda s, t: None, "close": lambda s: None}))
assert not os.path.exists(os.path.join(d, "failed.txt")) and os.path.exists(os.path.join(d, "p.m3u8"))
print("ok search")

# status: counts what's there, lists what isn't; clean never empties the folder for an empty playlist
import os, tempfile, threading, time
import subsnip_web as web
with tempfile.TemporaryDirectory() as d:
    row = lambda n: {"Track Name": n, "Artist Name(s)": "A;B", "Duration (ms)": "1000"}
    open(os.path.join(d, "A - one.mp3"), "w").close()
    assert exact.status([row("one"), row("two"), row("two"), row("mine")], d, {"A - mine": None}) == (2, ["A - two"])
    assert exact.clean([], d, {}) == [] and os.path.exists(os.path.join(d, "A - one.mp3"))

    # Ctrl+C drops the queue instead of downloading all of it first
    ran, real_song, real_done = [], exact.song, exact.as_completed
    def slow(row, *a):
        ran.append(row); time.sleep(0.05); return None, "ok"
    def interrupt(futures):
        raise KeyboardInterrupt
    exact.song, exact.as_completed = slow, interrupt
    try:
        exact.download([row(f"s{i}") for i in range(50)], d, "x", 1)
        raise SystemExit("Ctrl+C was ignored")
    except KeyboardInterrupt:
        assert len(ran) < 5, len(ran)
    finally:
        exact.song, exact.as_completed = real_song, real_done
        exact.CANCEL.clear()

# LRCLIB down: tags are still written, no exception
real = retag.lyrics
def down(row): raise OSError("down")
retag.lyrics = down
with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "a.mp3"); open(p, "wb").write(b"")
    from mutagen.id3 import ID3
    ID3().save(p)
    assert retag.add_lyrics({"ISRC": "X1"}, p) == (False, False) and ID3(p)["TSRC"].text == ["X1"]
retag.lyrics = real
print("ok status, stop, lyrics")

# names made only of symbols, or not in Latin letters, never match everything
assert not exact.is_match(t(track="Other", artists=["Someone"]), "!!!", "Song", 100)
assert exact.is_match(t(track="Song", artists=["!!!"]), "!!!", "Song", 100)
assert not exact.sc_match({"duration": 100}, "!!!", 100)
import io, json
class Reply(io.BytesIO): pass
hit = lambda a, n: {"artistName": a, "trackName": n, "duration": 100, "plainLyrics": n}
real = retag.urllib.request.urlopen
retag.urllib.request.urlopen = lambda *a, **k: Reply(json.dumps([hit("Кино", "Пачка сигарет"), hit("Кино", "Группа крови")]).encode())
assert retag.search_lyrics("Кино", "Группа крови", 100)["plainLyrics"] == "Группа крови"
assert retag.search_lyrics("ДДТ", "Дождь", 100) == {}
retag.urllib.request.urlopen = real
assert exact.clean_path("file:///C:/My%20Music/a.csv") == "C:/My Music/a.csv"

# a song that breaks is listed in failed.txt
with tempfile.TemporaryDirectory() as d:
    def broken(*a): raise RuntimeError("boom")
    real, exact.song = exact.song, broken
    failed, _ = exact.download([row("one")], d, "x", 1)
    exact.song = real
    assert failed == ["A - one  (error: boom)"] and "boom" in open(os.path.join(d, "failed.txt"), encoding="utf-8").read()
assert len(exact.safe("ა" * 130).encode()) <= 240 and exact.safe("a" * 130) == "a" * 120  # fits in 255 bytes
print("ok names, failures")

# YouTube Music and SoundCloud links
Y, C = exact.YTMUSIC.search, exact.SOUNDCLOUD.search
assert Y("https://music.youtube.com/watch?v=oIv_Y2RPQ_A&list=RDAMVM1").group(1) == "oIv_Y2RPQ_A"
assert Y("https://music.youtube.com/playlist?list=OLAK5uy_x-1&si=q").group(2) == "OLAK5uy_x-1" and Y("music.youtube.com/browse/MPREb_XJuq").group(3)
assert not Y("https://music.youtube.com/channel/UCabc") and not Y("https://music.youtube.com/")
assert C("https://soundcloud.com/lil_peep/feelz?si=1") and C("https://m.soundcloud.com/a/sets/b") and C("https://on.soundcloud.com/AbC12") and C("soundcloud.com/a/b")
for bad in ("https://soundcloud.com/lil_peep", "https://soundcloud.com/lil_peep/sets", "https://soundcloud.com/a/likes", "https://soundcloud.com/search?q=x",
            "https://notsoundcloud.com/a/b", "https://soundcloud.com.evil.example/a/b", "my_playlist.csv"):
    assert not exact.is_link(bad), bad
sp = exact.split_title
assert sp("Don Toliver - VOGUE (feat. Tame Impala) [Official Video]", "Don Toliver") == ("Don Toliver", "VOGUE (feat. Tame Impala)")
assert sp("Lil Peep - feelz (lyrics)", "some fan") == ("Lil Peep", "feelz")
assert sp("Nightmare - Remastered 2020", "Avenged Sevenfold") == ("Avenged Sevenfold", "Nightmare - Remastered 2020")
assert sp("feelz", "Lil Peep - Topic") == ("Lil Peep", "feelz")
assert exact.base("VOGUE (feat. Tame Impala)") == exact.base("VOGUE") != exact.base("VOGUE (Sped Up)") and exact.base("x ft. B") == "x"
class YT:
    def __init__(s, pages, hits=()): s.pages, s.hits, s.fetch, s.search = pages, hits, s, s
    def extract_info(s, url, download=False):
        return {"entries": [{"url": h, "title": "VOGUE"} for h in s.hits]} if "search?q=" in url else s.pages[url]
song_ = lambda track, artist, **k: {"track": track, "artists": [artist], "channel": artist, "duration": 200, **k}
V = "https://music.youtube.com/watch?v=aaaaaaaaaaa"
r_ = exact.link_row(V, "VOGUE", ["Don Toliver"], "", 220)
assert exact.find_linked(YT({V: song_("VOGUE", "Don Toliver")}), r_, "Don Toliver", "VOGUE")["track"] == "VOGUE"      # official: that exact one
pages = {V: {"title": "video"}, "fan": song_("VOGUE", "Other"), "fast": song_("VOGUE (Sped Up)", "Don Toliver"), "ok": song_("VOGUE", "Don Toliver", album="A", release_year=2025)}
hit = exact.find_linked(YT(pages, ["fan", "fast", "ok"]), r_, "Don Toliver", "VOGUE")
assert hit is pages["ok"] and exact.find_linked(YT(pages, ["fan", "fast"]), r_, "Don Toliver", "VOGUE") is None       # video: only the official song
tagged = exact.linked_tags(r_, hit)
assert (tagged["Album Name"], tagged["Release Date"], tagged["Duration (ms)"]) == ("A", "2025", "200000") and r_["Album Name"] == ""
SC = "https://soundcloud.com/a/b"
assert exact.find_linked(YT({SC: {"title": "my remix"}}), exact.link_row(SC, "x", ["a"]), "a", "x")["title"] == "my remix"  # SoundCloud: as linked
real_info = exact.link_info
exact.link_info = lambda url, flat: {"title": "Album - HELLBOY", "entries": [{"id": "a8rr4GYCfG4", "title": "hellboy", "channel": "Lil Peep", "duration": 178},
                                                                               {"id": "bbbbbbbbbbb", "title": "[Private video]"}]}
name, rows = exact.load_rows("https://music.youtube.com/browse/MPREb_XJuq")
assert name == "HELLBOY" and len(rows) == 1 and exact.dest_path("m", rows[0]) == os.path.join("m", "Lil Peep - hellboy.mp3")
exact.link_info = real_info
assert exact.base("x feat. B (Sped Up)") == exact.base("x (Sped Up)") != exact.base("x")
assert sp("The Weeknd - Alive", "some fan") == ("The Weeknd", "Alive") and sp("X - Song", "some fan") == ("X", "Song")
assert C("https://soundcloud.com/streamer/song") and C("https://soundcloud.com/searchlight/a") and not C("https://soundcloud.com/you/sets")
# a refused link (403) gets one fresh try; a 30-second preview is never saved as the song
got, waited = [], []
class DL:
    tmp = tempfile.mkdtemp()
    def process_ie_result(s, i, download): raise exact.yt_dlp.utils.DownloadError("HTTP Error 403: Forbidden")
    def extract_info(s, u, download=False): got.append(u); return {"webpage_url": u, "track": "t", "duration": 100}
DL.fetch = DL.search = property(lambda s: s)
keep = exact.worker_ytdl, exact.retag.length, exact.CANCEL.wait
exact.worker_ytdl, exact.retag.length, exact.CANCEL.wait = DL, lambda p: 30, lambda s: waited.append(s)
miss, line = exact.song(exact.link_row(V, "t", ["A"], "", 100), "d", "c", "A - t", "1/1", type("B", (), {"stage": lambda *a: None})())
exact.worker_ytdl, exact.retag.length, exact.CANCEL.wait = keep
assert miss and "preview" in line and len(got) == 2 and waited == [3]
# a tampered playlist file can't make it open other addresses or local files
T = exact.retag.trusted
assert T("https://soundcloud.com/a/b", "soundcloud.com") and T("https://i1.sndcdn.com/x.jpg", "sndcdn.com")
for bad in ("http://soundcloud.com/a/b", "file:///etc/passwd", "https://evil.com/soundcloud.com/a", "https://soundcloud.com@evil.com/a", "https://soundcloud.com.evil.com/a", "https://evilsoundcloud.com/a", "http://192.168.2.1/", ""):
    assert not T(bad, "soundcloud.com"), bad
class No:
    def __getattr__(s, n): raise AssertionError("opened it")
assert exact.find_linked(No(), {"Track URI": "http://127.0.0.1/soundcloud.com/a/b"}, "a", "b") is None
assert exact.retag.linked_cover("file:///etc/passwd", "/nonexistent") is None
# short SoundCloud links are followed, but only to SoundCloud
class Resp:
    def __init__(s, u): s.u = u
    def __enter__(s): return s
    def __exit__(s, *a): pass
    def geturl(s): return s.u
real_opener, seen, opened = exact.retag.open_on, [], []
exact.link_info = lambda url, flat: seen.append(url) or (_ for _ in ()).throw(ValueError("stop"))
exact.retag.open_on = lambda url, *hosts: opened.append(url) or Resp("https://soundcloud.com/lil_peep/feelz?si=1")
for link in ("on.soundcloud.com/abc123", "https://soundcloud.com/a/b//on.evil.com/x"):
    try: exact.soundcloud_rows(link)
    except ValueError: pass
exact.retag.open_on, exact.link_info = real_opener, real_info
assert opened == ["https://on.soundcloud.com/abc123"], opened
assert seen == ["https://soundcloud.com/lil_peep/feelz?si=1", "https://soundcloud.com/a/b//on.evil.com/x"], seen
for bad in ("https://i1.sndcdn.com/a\r\nX: y", "https://evil.com\\@i1.sndcdn.com/", "https://i1.sndcdn.com/a b", None):
    assert not T(bad, "sndcdn.com"), bad
# open_on: the first address and every redirect must be on the allowed sites
handlers, real_build = [], exact.urllib.request.build_opener
exact.urllib.request.build_opener = lambda *h: handlers.append(h[-1]) or type("O", (), {"open": lambda s, r, timeout: None})()
exact.retag.open_on("https://i1.sndcdn.com/a", "sndcdn.com")
exact.urllib.request.build_opener = real_build
hop = lambda to: handlers[0]().redirect_request(exact.urllib.request.Request("https://i1.sndcdn.com/a"), None, 302, "", {}, to)
assert hop("https://i2.sndcdn.com/b").full_url == "https://i2.sndcdn.com/b"
for f in (lambda: hop("http://127.0.0.1/"), lambda: hop("https://evil.com/a"), lambda: exact.retag.open_on("https://evil.com/a", "sndcdn.com")):
    try: f(); raise SystemExit("opened another site")
    except OSError: pass
print("ok other links")
