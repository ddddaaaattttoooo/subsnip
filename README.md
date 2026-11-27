# subsnip

Put your playlists on an MP3 player the right way: the official recordings, with proper names, album info, cover art and synced lyrics.

Made for people who still listen on a Walkman, iPod, Rockbox player or any other offline music player. Inspired by [spotDL](https://github.com/spotDL/spotify-downloader), but strict: if subsnip can't confirm a song is the official release, it skips it and tells you, instead of grabbing a fan upload, a sped-up edit or a live version.

```
$ subsnip download ~/Downloads/my_playlist.csv
3 already downloaded, 4 to go
[2/7] Lil Peep - feelz  ok
[3/7] Poshlaya Molly - ШКОЛЬНИК  ok
[5/7] Kino - Пачка сигарет  ok
[4/7] Che - wtf  ok
done
```

## Features

- **The right recording.** Songs are matched by ISRC (the code that identifies one exact recording), then by artist, title and length.
- **Official sources only.** A match must be an official YouTube Music release by the right artist, within 3 seconds of the playlist's length. Fallback: the artist's own SoundCloud upload. Works with artists written in other alphabets (Cyrillic and more).
- **Complete tags.** Title, all artists, album, album artist, year, ISRC, label, genre, explicit flag, and the 640×640 album cover.
- **Lyrics.** A synced `.lrc` file next to each song, plus lyrics embedded in the MP3, from [LRCLIB](https://lrclib.net).
- **Verified.** Every song's tags and cover are checked right after download. `subsnip check` rechecks a whole folder any time.
- **One quality.** 320 kbps MP3 for everything, about 140 MB per hour of music.
- **Re-run safe.** Songs you already have are skipped, so running it again only adds what's new.
- **Playlist file.** Writes a `.m3u8` in your playlist's order.

## Requirements

| | Linux | macOS | Windows |
|---|---|---|---|
| Python 3.8+ | package manager | [python.org](https://www.python.org/downloads/) or `brew install python` | [python.org](https://www.python.org/downloads/) (tick "Add to PATH") |
| ffmpeg | package manager | `brew install ffmpeg` | `winget install Gyan.FFmpeg` |
| Node.js | package manager | `brew install node` | `winget install OpenJS.NodeJS` |

Then install the Python packages:

```sh
pip install -r requirements.txt
```

## Install

```sh
git clone https://github.com/ddddaaaattttoooo/subsnip
cd subsnip
pip install -r requirements.txt
python3 subsnip.py -h
```

On Windows use `python` instead of `python3`.

Optional, Linux and macOS: run it as just `subsnip`:

```sh
chmod +x subsnip.py
ln -s "$PWD/subsnip.py" ~/.local/bin/subsnip
```

## Usage

1. Open [exportify.net](https://exportify.net), log in, and export your playlist as CSV.
2. Download it:

```sh
subsnip download ~/Downloads/my_playlist.csv
```

Music goes to `~/Music/my_playlist` (named after the CSV). Pick another folder by adding it at the end.

| Command | What it does |
|---|---|
| `subsnip download CSV [FOLDER]` | Download the playlist, skipping songs you already have |
| `subsnip check CSV [FOLDER]` | Compare every song's tags and cover with the playlist; changes nothing |
| `subsnip retag CSV [FOLDER]` | Rewrite tags, cover and lyrics; audio untouched |
| `subsnip -h` | Help |
| `subsnip -V` | Version |

### Download options

| Option | |
|---|---|
| `--cookies-from-browser BROWSER[:PROFILE]` | Use your YouTube login from a browser, needed for age-restricted songs. Examples: `firefox`, `chrome`, `chromium:~/.config/chromium/Default` |
| `--workers N` | Songs downloaded at once (default 3) |

### Output

```
~/Music/my_playlist/
├── Artist - Song.mp3
├── Artist - Song.lrc
├── my_playlist.m3u8
├── failed.txt      songs with no exact match (only if there are any)
└── skip.txt        your own list of songs to skip (optional)
```

Copy the folder to your player. Walkman and Rockbox read the `.lrc` files; iPods show the embedded lyrics.

### Skipping songs

Create `skip.txt` in the music folder:

```
# never download this one
Some Artist - Some Song
# use my own file instead (it takes this song's place in the playlist)
Other Artist - Other Song = My Artist - My Version
```

## Troubleshooting

- **A song is in `failed.txt`.** No official upload with the same length was found. That's on purpose: subsnip won't guess. Add your own copy and list it in `skip.txt`.
- **"YouTube rate limit hit".** Wait about an hour and run the same command again. Finished songs are skipped.
- **Age-restricted songs fail.** Use `--cookies-from-browser` with a browser where you're logged in to YouTube.
- **Windows: Chrome cookies don't work.** Recent Chrome versions lock their cookies on Windows. Use Firefox instead.
- **macOS: SSL certificate errors.** Run "Install Certificates.command" in your Python folder (python.org installs only).
- **Old yt-dlp.** Update with `pip install -U yt-dlp`, or point the `YTDLP_PATH` environment variable at a [nightly build](https://github.com/yt-dlp/yt-dlp-nightly-builds/releases).

## Why a CSV and not a link?

A public playlist page only shows the first 100 songs, and reading playlists directly needs a developer key. Exportify gives the full list with ISRCs, genres and labels in one file.

## Tests

```sh
python3 test_subsnip.py
```

## Disclaimer

subsnip is for personal use. It downloads from YouTube Music and SoundCloud through [yt-dlp](https://github.com/yt-dlp/yt-dlp) and never touches Spotify's audio or any DRM-protected stream. Only download music you have the right to, and follow the terms of the services you use.

## Credits

Made by [ddddaaaattttoooo](https://github.com/ddddaaaattttoooo).

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [mutagen](https://github.com/quodlibet/mutagen), [ffmpeg](https://ffmpeg.org), [LRCLIB](https://lrclib.net) and [Exportify](https://exportify.net). Inspired by [spotDL](https://github.com/spotDL/spotify-downloader).

## License

[MIT](LICENSE)
