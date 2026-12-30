<p align="center">
  <img src="https://gitlab.com/ddddaaaattttoooo/subsnip/-/raw/main/assets/logo.png" width="420" alt="subsnip">
</p>

<h3 align="center"><i>Snip it. Keep it.</i></h3>

<p align="center">
Turns your Spotify, YouTube Music and SoundCloud playlists into real MP3s you can put on anything.
</p>

<p align="center">
  <a href="https://ko-fi.com/ddddaaaattttoooo"><img src="https://img.shields.io/badge/Support-on%20Ko--fi-FF5E5B?style=for-the-badge&logo=kofi&logoColor=white" alt="Support subsnip on Ko-fi"></a>
  <a href="https://discord.gg/gr4uwUyYTG"><img alt="Join the Discord" src="https://img.shields.io/badge/Join-on%20Discord-5865F2?style=for-the-badge&logo=discord&logoColor=white" /></a>
</p>

<p align="center">
  <img src="https://gitlab.com/ddddaaaattttoooo/subsnip/-/raw/main/assets/subsnip-ad.gif" width="720" alt="Scissors cut a playlist into songs, which then play on an MP3 player, a phone, a boombox and a laptop">
</p>

I like old MP3 players. They still work fine, but you can't put a Spotify playlist on them. So I made subsnip: you give it your playlist, and you get normal MP3 files that play on anything. A Walkman, an iPod, your car, a USB stick, whatever you have.

```
$ subsnip download ~/Downloads/my_playlist.csv
3 already downloaded, 4 to go
Downloading 3 at a time. The first song can take a minute.
✓ Lil Peep - feelz
✓ Poshlaya Molly - ШКОЛЬНИК
  ⠧ downloading Kino - Пачка сигарет
  ⠧ searching   Che - wtf
  [████████████░░░░░░░░░░░░] 2/4 · about 40 s left
```

- **Only the official song.** If it isn't sure it found the right one, it skips it and tells you. No sped-up fan uploads.
- **320 kbps**, with the cover, album, year, track number and synced lyrics.
- **Your order.** You also get a playlist file, and the songs are numbered for old players.
- **Only what's new.** Added songs to your playlist? Run it again and it gets just those.

## Quick start

1. Install FFmpeg and Node.js ([how](#installation)), then run `pip install subsnip`.
2. Go to [exportify.net](https://exportify.net) and click **Export** next to your playlist. For an album, a song or a playlist under 100 songs you can skip this and just copy the Spotify link. YouTube Music and SoundCloud links work too.
3. Run `subsnip`, or `subsnip web` if you prefer your browser.

It asks for your playlist and where to put the music. You can drag both into the terminal, and you can pick your MP3 player as the folder. When it's done, it opens the folder for you.

If you like typing, it's one line:

```sh
subsnip download ~/Downloads/my_playlist.csv D:\Music\car
subsnip download https://open.spotify.com/album/...
subsnip download "https://music.youtube.com/playlist?list=..."
subsnip download https://soundcloud.com/lil_peep/feelz
```

## Installation

You need three things: Python 3.11 or newer ([python.org](https://www.python.org/downloads/), and on Windows tick "Add to PATH"), FFmpeg and Node.js. pip gets the rest.

### 1. FFmpeg and Node.js

| System | Command |
|---|---|
| Windows | `winget install Gyan.FFmpeg` then `winget install OpenJS.NodeJS` |
| macOS | `brew install ffmpeg node` |
| Debian / Ubuntu / Mint | `sudo apt install ffmpeg nodejs` |
| Fedora | `sudo dnf install ffmpeg-free nodejs` |
| Arch / Manjaro / CachyOS | `sudo pacman -S ffmpeg nodejs` |
| Void | `sudo xbps-install ffmpeg nodejs` |
| Alpine | `sudo apk add ffmpeg nodejs` |
| Gentoo | `sudo emerge media-video/ffmpeg net-libs/nodejs` |

Not on the list? Look for `ffmpeg` and `nodejs` in your package manager.

### 2. subsnip

```sh
pip install subsnip
subsnip -h
```

Update with `pip install -U subsnip`. If downloads start failing after a YouTube change, update yt-dlp too: `pip install -U yt-dlp`.

<details>
<summary><b>pip problems?</b></summary>

- **"externally-managed-environment"** (many Linux distros): use `pipx install subsnip` instead.
- **`subsnip` not found:** use `python3 -m subsnip` (Windows: `python -m subsnip`), or add pip's scripts folder to your `PATH`.

</details>

<details>
<summary><b>Install from source</b></summary>

```sh
git clone https://gitlab.com/ddddaaaattttoooo/subsnip
cd subsnip
pip install -r requirements.txt
python3 subsnip.py -h
```

</details>

## Usage

```sh
subsnip                               # asks for the playlist and the folder
subsnip [operation] [CSV] [FOLDER]    # or give them directly
```

`CSV` is your playlist exported with [Exportify](https://exportify.net), or a link (`download` only): Spotify (album, EP, single, song, or a playlist under 100 songs), YouTube Music (song, album or playlist) or SoundCloud (song or set). The playlist has to be public. From YouTube Music you get the official recording, even if you link the music video. From SoundCloud you get exactly the track you linked; songs that only have a 30-second preview are skipped. `FOLDER` defaults to `~/Music/<csv, album or playlist name>`.

| Command | What it does |
|---|---|
| `subsnip` | Asks what to download and where. |
| `subsnip web` | Same thing in your browser. |
| `subsnip download CSV` | Downloads every song you don't have yet. |
| `subsnip status CSV` | Shows what you have and what's missing. |
| `subsnip check CSV` | Compares tags and covers with the playlist. Changes nothing. |
| `subsnip retag CSV` | Rewrites tags, cover and lyrics. Doesn't touch the audio. |
| `subsnip clean CSV` | Moves songs you removed from the playlist to `FOLDER/removed`. |

`download` also takes `--workers N` (songs at once, normally 3), `--bitrate 128|192|256|320` and `--no-lyrics`.

### Output

```
~/Music/my_playlist/
├── Artist - Song.mp3
├── Artist - Song.lrc
├── my_playlist.m3u8   playlist in your order
├── failed.txt         songs with no exact match (only if there are any)
└── skip.txt           your own list of songs to skip (optional)
```

Players with synced lyrics read the `.lrc` files; others show the lyrics embedded in the MP3. Songs are numbered too, so old players that ignore `.m3u8` files still play them in order.

### Skipping songs

Create `skip.txt` in the music folder:

```
# never download this one
Some Artist - Some Song
# use my own file instead (it takes this song's place in the playlist)
Other Artist - Other Song = My Artist - My Version
```

## Web UI

```sh
subsnip web
```

It runs on your own computer at `http://127.0.0.1:47321`, and only the browser it opened can use it. Keep the terminal open while it downloads. Ctrl+C quits.

Drop your CSV or paste a link, untick the songs you don't want, pick the quality and start. You can stop at any time (finished songs stay), queue more, and retry the ones it didn't find.

There are 34 themes in the corner, from plain Dark to Frutiger Aero, XP Luna and Classic 98. 15 of them are Nateli Themes, with eclipse and space backgrounds from [Nateli Linux](https://github.com/ddddaaaattttoooo/nateli). Most of those are NASA photos redrawn in each theme's colors. NASA does not endorse subsnip.

## How matching works

This is the part I care about most. subsnip tries these in order and stops at the first exact match:

1. **ISRC** on YouTube Music: the code that identifies one exact recording.
2. **Artist and title** on YouTube Music. Artists written in other alphabets (Cyrillic and more) work too.
3. **The artist's own SoundCloud upload.**

It has to be an official release by the right artist, and at most 3 seconds longer or shorter than in your playlist. If nothing fits, the song goes to `failed.txt`.

Everything is saved as **320 kbps MP3**, about 140 MB per hour of music. Lyrics come from [LRCLIB](https://lrclib.net).

> subsnip is for personal use. It downloads from YouTube Music and SoundCloud through [yt-dlp](https://github.com/yt-dlp/yt-dlp) and never touches Spotify's audio or any DRM-protected stream. Only download music you have the right to, and follow the terms of the services you use.

## Troubleshooting

<details>
<summary><b>A song is in <code>failed.txt</code></b></summary>

There's no official upload with the same length, and it won't guess. Got your own copy? Put it in the folder and list it in `skip.txt`.

</details>

<details>
<summary><b>"YouTube rate limit hit"</b></summary>

Wait about an hour and run the same command again. Finished songs are skipped.

</details>

<details>
<summary><b>macOS: SSL certificate errors</b></summary>

Run "Install Certificates.command" in your Python folder (python.org installs only).

</details>

<details>
<summary><b>Old yt-dlp</b></summary>

Update with `pip install -U yt-dlp`, or point the `YTDLP_PATH` environment variable at a [nightly build](https://github.com/yt-dlp/yt-dlp-nightly-builds/releases).

</details>

<details>
<summary><b>Why a CSV and not a link for big Spotify playlists?</b></summary>

A public playlist page only shows the first 100 songs, and reading playlists directly needs a developer key. Exportify gives the full list with ISRCs, genres and labels in one file.

</details>

## Bugs and ideas

Something broke, or you have an idea? Open an [issue](https://gitlab.com/ddddaaaattttoooo/subsnip/-/issues) or a merge request. If you change code, run the tests first:

```sh
python3 test_subsnip.py
```

## Credits

Made by Dato Datukishvili ([ddddaaaattttoooo](https://gitlab.com/ddddaaaattttoooo)).

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [mutagen](https://github.com/quodlibet/mutagen), [FFmpeg](https://ffmpeg.org), [LRCLIB](https://lrclib.net) and [Exportify](https://exportify.net). Inspired by [spotDL](https://github.com/spotDL/spotify-downloader).

Web UI: brand icons from [Simple Icons](https://simpleicons.org) (CC0); finish sound "Microwave Done SFX" by mrstokes302 on [Pixabay](https://pixabay.com) (Pixabay Content License).

## License

[MIT](LICENSE)
