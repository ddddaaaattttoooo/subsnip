<p align="center">
  <img src="https://gitlab.com/ddddaaaattttoooo/subsnip/-/raw/main/assets/logo.png" width="420" alt="subsnip">
</p>

<h3 align="center"><i>Snip it. Keep it.</i></h3>

<p align="center">
Your playlists on any MP3 player: the official recordings, with proper names, album info, cover art and synced lyrics.
</p>

<p align="center">
  <a href="https://gitlab.com/ddddaaaattttoooo/subsnip/-/pipelines"><img src="https://gitlab.com/ddddaaaattttoooo/subsnip/badges/main/pipeline.svg" alt="tests"></a>
  <a href="https://pypi.org/project/subsnip/"><img src="https://img.shields.io/pypi/v/subsnip?cacheSeconds=1800" alt="PyPI"></a>
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license">
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/audio-320k%20MP3-blue" alt="320k MP3">
  <img src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-blue" alt="Linux, macOS, Windows">
</p>

<p align="center">
  <a href="https://ko-fi.com/ddddaaaattttoooo"><img src="https://img.shields.io/badge/Support-on%20Ko--fi-FF5E5B?style=for-the-badge&logo=kofi&logoColor=white" alt="Support subsnip on Ko-fi"></a>
  <a href="https://discord.gg/gr4uwUyYTG"><img alt="Join the Discord" src="https://img.shields.io/badge/Join-on%20Discord-5865F2?style=for-the-badge&logo=discord&logoColor=white" /></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#installation">Installation</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#web-ui">Web UI</a> ·
  <a href="#how-matching-works">How matching works</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

---

<p align="center">
  <img src="https://gitlab.com/ddddaaaattttoooo/subsnip/-/raw/main/assets/subsnip-ad.gif" width="720" alt="subsnip in the terminal and in the browser">
</p>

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

> Inspired by [spotDL](https://github.com/spotDL/spotify-downloader), but strict: if subsnip can't confirm a song is the official release, it skips it instead of guessing.

> **Requires** Python 3.10+, **yt-dlp**, **FFmpeg** and **Node.js**. pip installs yt-dlp for you; FFmpeg and Node.js you install yourself ([how](#installation)).

## Why subsnip

| | | |
|---|---|---|
| **🎯 The real recording**<br>Matched by ISRC, the code for one exact recording. No fan uploads, sped-up edits or live versions. | **🏷️ Complete tags**<br>Title, artists, album, year, track number, ISRC, label, genre and the 640×640 cover. | **🎤 Synced lyrics**<br>A `.lrc` file next to every song, plus lyrics embedded in the MP3. |
| **✅ Checked**<br>Every song's tags and cover are verified right after download. | **🔁 Re-run safe**<br>Songs you already have are skipped. Running it again only adds what's new. | **📻 Any player**<br>320 kbps MP3 and a `.m3u8` playlist in your order. Works on any MP3 player. |

## Quick start

**Step 1: Install subsnip.** Install FFmpeg and Node.js, then run `pip install subsnip`. Full steps in [Installation](#installation).

**Step 2: Get your playlist file, or just copy a link.** For a whole playlist, go to [exportify.net](https://exportify.net) and click **Export** next to it. You get a `.csv` file in your Downloads folder, e.g. `my_playlist.csv`. For an album, EP, single, song or a playlist under 100 songs, copying its Spotify link is enough.

**Step 3: Download the songs.** Open a terminal and type:

```sh
subsnip
```

It asks two things:

```
Paste a Spotify link (album, EP, single, or a playlist under 100 songs),
or your playlist file from exportify.net (opening it in your browser): click Export, then drag the .csv here.
Spotify link or playlist CSV: ~/Downloads/my_playlist.csv

Where should the music go? Type or drag a folder here.
Folder (Enter for /home/you/Music/my_playlist): /run/media/you/PLAYER/MUSIC
```

1. **The playlist:** paste a Spotify link, or click **Export** next to your playlist on Exportify (it opens in your browser), then drag the `.csv` file into the terminal window (or type its path) and press Enter.
2. **The folder:** type or drag any folder, even your MP3 player itself (e.g. `E:\MUSIC` on Windows, `/Volumes/PLAYER/MUSIC` on macOS). Or just press Enter to use `Music/<playlist name>` in your home folder. If the folder doesn't exist yet, subsnip creates it.

Then it downloads everything and opens the folder when it's done.

> **Prefer one line?** `subsnip download my_playlist.csv FOLDER` does the same without asking, e.g. `subsnip download ~/Downloads/my_playlist.csv D:\Music\car` or `subsnip download https://open.spotify.com/album/...`.
>
> **Prefer your browser?** Type `subsnip web`. See [Web UI](#web-ui).

**Step 4: Done.** If the songs went to your computer, copy the folder to your player. Run the same command again any time you add songs to the playlist: only the new ones are downloaded, as long as you use the same folder.

## Installation

### Requirements

| Needs | What it's for | How you get it |
|---|---|---|
| **Python 3.10+** | runs subsnip | [python.org](https://www.python.org/downloads/) (Windows: tick "Add to PATH"), `brew install python`, or your package manager |
| **yt-dlp** | finds and downloads the songs | installed automatically with `pip install subsnip` |
| **mutagen** | writes tags and lyrics | installed automatically with `pip install subsnip` |
| **FFmpeg** | converts audio to MP3, adds the cover | install it yourself, see below |
| **Node.js** | lets yt-dlp read YouTube pages | install it yourself, see below |

subsnip stops with a clear message if FFmpeg or Node.js is missing.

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

Other distros: install the `ffmpeg` and `nodejs` packages from your package manager.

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

`CSV` is your playlist exported with [Exportify](https://exportify.net), or a Spotify link (album, EP, single, song, or a playlist under 100 songs; `download` only). `FOLDER` defaults to `~/Music/<csv, album or playlist name>`.

| Operation | What it does |
|---|---|
| `subsnip` | Asks for your playlist, then where the music should go, downloads it and opens the folder. |
| `subsnip download my_playlist.csv` | Downloads every song, showing the songs in progress, a progress bar and the time left. Skips songs you already have. `--workers N` sets how many at once (default 3), `--bitrate 128\|192\|256\|320` the MP3 quality (default 320), `--no-lyrics` skips lyrics. |
| `subsnip download https://open.spotify.com/album/...` | The same from a Spotify link. No Spotify account or developer key needed. |
| `subsnip web` | Opens subsnip in your browser. See [Web UI](#web-ui). |
| `subsnip status my_playlist.csv` | Shows which songs you have and which are missing. Downloads nothing. Works with Spotify links too. |
| `subsnip check my_playlist.csv` | Compares every song's tags and cover with the playlist. Changes nothing. |
| `subsnip retag my_playlist.csv` | Rewrites tags, cover and lyrics. The audio is untouched. |
| `subsnip clean my_playlist.csv` | Moves songs you removed from the playlist (and their lyrics) to `FOLDER/removed`. |
| `subsnip -h` / `subsnip -V` | Help / version. |

### Output

```
~/Music/my_playlist/
├── Artist - Song.mp3
├── Artist - Song.lrc
├── my_playlist.m3u8   playlist in your order
├── failed.txt         songs with no exact match (only if there are any)
└── skip.txt           your own list of songs to skip (optional)
```

Players with synced lyrics read the `.lrc` files; others show the lyrics embedded in the MP3. Songs are numbered in playlist order, so players that ignore `.m3u8` files still play them in order.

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

subsnip opens in your browser. It runs only on your own computer (at `http://127.0.0.1:47321`), and only the browser it opened can use it: not other websites, other programs or other users on the computer. Closed the tab? Open the same address again in the same browser. Keep the terminal open while it downloads; Ctrl+C quits.

1. **Drop your Exportify CSV or paste a Spotify link**, and choose where the music goes with the built-in folder browser.
2. **Choose the songs.** Every song is listed with its album art. Untick the ones you don't want; songs already in the folder are greyed out. Pick the quality (128 to 320 kbps), how many songs download at once, and whether to get lyrics.
3. **Watch it download.** Songs in progress with their step, a progress bar with the time left, and the finished list. You can stop at any time (finished songs are kept), queue more downloads, and retry the songs that weren't found.

It remembers your folder, settings and recent downloads, and shows a desktop notification when a download finishes in the background. Pick from 34 themes in the corner, from plain Light, Dark and AMOLED to illustrated ones like Frutiger Aero, XP Luna, Aqua Gel, Classic 98, Synthwave and Matrix, plus 15 Nateli Themes with eclipse and space backgrounds (NASA photos redrawn in each theme's colors; NASA does not endorse subsnip).

## How matching works

subsnip tries these in order and stops at the first exact match:

1. **ISRC** on YouTube Music: the code that identifies one exact recording.
2. **Artist and title** on YouTube Music. Artists written in other alphabets (Cyrillic and more) work too.
3. **The artist's own SoundCloud upload.**

Every match must be an official release by the right artist, within 3 seconds of the playlist's length. Songs with no exact match go to `failed.txt`.

Everything is saved as **320 kbps MP3**, about 140 MB per hour of music. Lyrics come from [LRCLIB](https://lrclib.net).

> **Note**
> subsnip is for personal use. It downloads from YouTube Music and SoundCloud through [yt-dlp](https://github.com/yt-dlp/yt-dlp) and never touches Spotify's audio or any DRM-protected stream. Only download music you have the right to, and follow the terms of the services you use.

## Troubleshooting

<details>
<summary><b>A song is in <code>failed.txt</code></b></summary>

No official upload with the same length was found. That's on purpose: subsnip won't guess. Add your own copy and list it in `skip.txt`.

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
<summary><b>Why a CSV and not a link?</b></summary>

A public playlist page only shows the first 100 songs, and reading playlists directly needs a developer key. Exportify gives the full list with ISRCs, genres and labels in one file.

</details>

## Contributing

Found a bug or have an idea? Open an [issue](https://gitlab.com/ddddaaaattttoooo/subsnip/-/issues) or a merge request. Run the tests first:

```sh
python3 test_subsnip.py
```

## Credits

Made by [ddddaaaattttoooo](https://gitlab.com/ddddaaaattttoooo).

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [mutagen](https://github.com/quodlibet/mutagen), [FFmpeg](https://ffmpeg.org), [LRCLIB](https://lrclib.net) and [Exportify](https://exportify.net). Inspired by [spotDL](https://github.com/spotDL/spotify-downloader).

Web UI: brand icons from [Simple Icons](https://simpleicons.org) (CC0); finish sound "Microwave Done SFX" by mrstokes302 on [Pixabay](https://pixabay.com) (Pixabay Content License).

## License

[MIT](LICENSE)
