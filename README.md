# subsnip

Spotify playlist → MP3s that are the **exact same recordings**, with Spotify's own tags, cover art and synced lyrics.

Made for MP3 players (Walkman, iPod, Rockbox) where every song has to be right: no fan uploads, no sped-up or live versions, no "close enough" matches. If subsnip can't prove a song is the official recording, it skips it and tells you.

## What makes it different

- **ISRC matching.** Every Spotify track has an ISRC, the recording's own ID. subsnip searches YouTube Music by it first, so it lands on the same master Spotify plays.
- **Official releases only.** A hit must be an official YouTube Music track (not a video or user upload), by the right artist, within 3 seconds of Spotify's length. Fallback: the artist's own SoundCloud upload, same length. Works for artists written in other scripts (Cyrillic, etc.).
- **Spotify metadata.** Title, all artists, album, album artist, year, ISRC, label, genre, explicit flag, and the 640×640 Spotify cover.
- **Lyrics.** Synced `.lrc` file next to each song, plus lyrics embedded in the MP3 (plain and synced), from [LRCLIB](https://lrclib.net).
- **Checked.** After each download the tags and cover are compared with Spotify's. Run `subsnip check` any time to recheck the whole folder.
- **320 kbps MP3**, one bitrate for everything (~140 MB per hour of music).
- **Re-run safe.** Songs you already have are skipped, so re-running only grabs what's new. Parallel downloads, stops cleanly on a YouTube rate limit.
- **Playlist file.** Writes a `.m3u8` in your Spotify order.

## Install

Needs Python 3.8+, [ffmpeg](https://ffmpeg.org), [Node.js](https://nodejs.org) (yt-dlp uses it for YouTube) and:

```sh
pip install -U yt-dlp mutagen
```

If your distro's yt-dlp is old, download the [nightly](https://github.com/yt-dlp/yt-dlp-nightly-builds/releases) `yt-dlp` file and point `YTDLP_PATH` at it.

## Use

1. Export your playlist as CSV at [exportify.net](https://exportify.net).
2. Download it:

```sh
python3 subsnip.py download ~/Downloads/my_playlist.csv                 # -> ~/Music/my_playlist
python3 subsnip.py download ~/Downloads/my_playlist.csv ~/Music/other   # any folder
python3 subsnip.py download my_playlist.csv --cookies-from-browser firefox
```

Tip: `chmod +x subsnip.py` and link it into your `PATH` as `subsnip`.

| Command | What it does |
|---|---|
| `subsnip download CSV [FOLDER]` | Download the playlist, skipping songs you already have |
| `subsnip check CSV [FOLDER]` | Compare every song's tags and cover with Spotify; changes nothing |
| `subsnip retag CSV [FOLDER]` | Rewrite tags, cover and lyrics; audio untouched |
| `subsnip -h` | Help page |

`FOLDER` defaults to `~/Music/<csv name>`.

`--cookies-from-browser` uses your YouTube login from that browser, for age-restricted songs (and Premium audio). Format: `firefox`, `chrome`, or `chromium:/path/to/profile`. `--workers N` sets how many songs download at once (default 3).

Songs that couldn't be matched exactly are listed in `failed.txt`.

### Skipping songs

Put a `skip.txt` in the music folder:

```
# never download this one
Some Artist - Some Song
# use my own file instead (my file.mp3 stays in the playlist)
Other Artist - Other Song = My Artist - My Version
```

## Why a CSV and not a link?

Spotify's public page only shows the first 100 songs of a playlist, and the API needs a developer key. Exportify gives the full list, ISRCs, genres and labels in one file.

## Credits

Made by [ddddaaaattttoooo](https://github.com/ddddaaaattttoooo).

## Note

Downloads audio from YouTube Music and SoundCloud. Only download music you have the right to, and respect those sites' terms. subsnip never touches Spotify audio.
