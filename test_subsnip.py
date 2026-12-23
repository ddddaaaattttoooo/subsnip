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
print("ok names, failures")
