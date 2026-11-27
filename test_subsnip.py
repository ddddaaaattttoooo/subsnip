import subsnip as exact, retag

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
