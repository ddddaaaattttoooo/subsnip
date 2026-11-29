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
