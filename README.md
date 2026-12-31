# Spotify Playlist Builder

Use this to explore the discographies of artists you want to get to know, and to keep what you liked.

1. **Add an artist** to `docs/artists.txt`, one artist per line.
2. **Tick off the albums as you listen.** A web page shows the albums of every artist on your list as a checklist. You listen on Spotify and like the songs you want to keep.
3. **Get a playlist of what you liked.** The script builds a Spotify playlist of every liked song by your artists, ordered by artist, album release date and track number.

One command, `./run.sh`, does the work. It refreshes the playlist and looks up the albums of every artist you added since the last run.

The project comes with its author's list as a working example: a set of metal bands that builds the playlist "Heavy Rotation Favorites", shown on this [album page](https://michaelglaros.github.io/spotify_playlist_builder/). On your first run you choose whether to keep that list or start your own.

## What it does

- **Takes a plain list of artists.** You write one artist per line in `docs/artists.txt`. The first line names the playlist.
- **Finds each artist's albums for you.** The studio albums and EPs of a new artist come from [MusicBrainz](https://musicbrainz.org), an open music encyclopedia, and are written to `docs/albums.txt`, where you can edit them.
- **Shows the albums as a checklist page.** `docs/index.html` reads the two text files each time it opens, so the page always shows what the files say.
- **Matches artists by Spotify artist ID, not by name.** IDs are learned from your likes the first time an artist appears and saved in `artist_ids.json`, so two artists with the same name do not mix.
- **Collapses re-releases of the same recording.** A remaster, a deluxe or bonus edition, or a single version counts as the same song, and the original album track is kept. Live, demo, acoustic and re-recorded versions stay.
- **Uses few requests.** Liked Songs are cached locally, so a refresh with nothing new costs about three requests to Spotify.
- **Writes only when something changed,** then reads the playlist back to confirm that it matches.
- **Stops instead of guessing.** If the artist list or `artist_ids.json` cannot be used, the run ends with a message and changes nothing.

## Requirements

- macOS or Linux with Bash, Git and Python 3.9 or newer. Check with `python3 --version`. On Debian and Ubuntu, also install the `python3-venv` package.
- A web browser on the same computer, for the one-time Spotify sign-in.
- A Spotify Premium account. In step 2 you create your own Spotify developer app, and Spotify lets an app's owner use the Web API only with Premium. See [Spotify's access tiers](https://developer.spotify.com/documentation/web-api/concepts/access-tiers).

## Setup

You do this once.

1. **Get your own copy.** On this project's GitHub page, click **Use this template** if the button is there, or **Fork**, and create the copy under your own account. Your own copy is what lets you publish your own album page. Then download it, with your user name and the name you gave the copy:

   ```bash
   git clone https://github.com/YOUR-USER/YOUR-COPY.git
   cd YOUR-COPY
   ```

2. **Create a Spotify app.** Open <https://developer.spotify.com/dashboard>, sign in with the Spotify account whose Liked Songs you want to use, and click **Create app**. Fill in the form:
   - **App name** and **App description:** anything you like, for example "Playlist builder".
   - **Redirect URI:** `http://127.0.0.1:8888/callback`, exactly as written here. Spotify does not accept `localhost`.
   - If the form asks which API you plan to use, select **Web API**.
   - Accept the terms and click **Save**.

3. **Find the app's credentials.** The app's page shows the **Client ID**, and **View client secret** shows the **Client Secret**. Keep the secret private, as you would a password.

4. **Run the setup.**

   ```bash
   ./run.sh --dry-run
   ```

   The first run asks three things and sets everything up:
   - **The Client ID and the Client Secret.** Paste each one and press Enter. The secret stays hidden while you paste it. Both are saved in `.env`, which only your user can read and which Git ignores.
   - **Which artist list to use.** Type `1` to start your own list, or `2` to keep the list that came with the project.
   - **A name for your playlist,** if you chose your own list.

   It then creates a Python virtual environment in `.venv` and installs the exact package versions listed in `requirements.txt`. If you started your own list, the list that came with the project moves to a `list-backup-<date>` folder, and the run stops here so that you can add your artists.

5. **List your artists.** Open `docs/artists.txt` in any text editor and add one artist per line, as described under [The two lists](#the-two-lists).

6. **Run a preview.**

   ```bash
   ./run.sh --dry-run
   ```

   The first time, a Spotify page opens in your browser and asks you to approve access. Approve with the same Spotify account that created the app. The browser then shows "Authentication status: successful" and you can close the tab. The login is saved in `.cache`, so later runs skip this step.

   The preview reads your Liked Songs and prints the songs the playlist would contain, the duplicate versions it would leave out, and the artists with no liked songs yet. It changes nothing on Spotify.

7. **Build the playlist.**

   ```bash
   ./run.sh
   ```

   The playlist appears in your Spotify library. It is private unless you add `--public` on this first build. The same run looks up the albums of your artists and writes them to `docs/albums.txt`. If you have not liked a song by any of your artists yet, there is no playlist to build, and the run still adds the albums.

8. **Turn on your album page.** On GitHub, open your copy's **Settings**, then **Pages**. Under **Build and deployment**, choose **Deploy from a branch**, the branch `main` and the folder `/docs`, and save. Then publish your lists:

   ```bash
   ./run.sh --publish
   ```

   About a minute later your page is at `https://YOUR-USER.github.io/YOUR-COPY/`. To look at the page without publishing it, run `./run.sh --preview`.

If a step fails, see [Troubleshooting](#troubleshooting).

## Everyday use

**Add an artist.** Add a line with the artist's name to `docs/artists.txt`, then run:

```bash
./run.sh --publish
```

The run refreshes the playlist, sees that the new artist has no albums yet, looks them up on MusicBrainz, writes them to `docs/albums.txt`, prints what it found, and sends both files to GitHub. The page shows the artist about a minute later.

Each artist is looked up once, when it is new to the list. The lookup can take a minute, because MusicBrainz is often busy. You do not type the albums yourself, and when a draft is wrong or incomplete you correct the artist's block in `docs/albums.txt`, as described under [The two lists](#the-two-lists).

**While you listen.** Tick albums off on the page and like songs on Spotify. Run `./run.sh` whenever you want the playlist brought up to date.

The two commands differ in one thing: only `--publish` changes the page on GitHub. It commits the list files and nothing else, then pushes your branch, so commits of your own that you have not pushed yet go with it.

| Command | Playlist on Spotify | The two lists on this computer | Your page on GitHub |
| --- | --- | --- | --- |
| `./run.sh` | Refreshed | Albums of new artists added | Unchanged |
| `./run.sh --publish` | Refreshed | Albums of new artists added | Updated to match this computer |
| `./run.sh --preview` | Untouched | Untouched | Untouched. Opens the page from this computer in your browser. |

## The two lists

The page and the playlist are driven by two text files in `docs/`. You edit `artists.txt`. The script drafts `albums.txt` from it, and you can edit that too.

### `docs/artists.txt`: your artists

This is the only file you need to edit. It looks like this:

```text
Playlist: Road Trip
Description: Songs for the long drive.

# Rock
Queens of the Stone Age
Kyuss

# Electronic
Boards of Canada
```

- **`Playlist:`** names the playlist. If you change the name later, the next run renames the playlist on Spotify. Change the name on a computer that has already built the playlist: the rename goes by what that computer remembers, and a computer that has never built the playlist creates a second one under the new name.
- **`Description:`** is optional. Spotify shows it under the playlist's name. It is set when the playlist is first created.
- **Each other line is one artist,** spelled as on Spotify. Capital letters, accents and punctuation do not matter.
- **The order of the lines is the order of the artists in the playlist.**
- **A line that starts with `#` is a heading.** The page shows `# Heading` as a section and `## Heading` as a group inside it. The playlist skips headings. Write an artist whose name starts with `#` without it.
- **`Page title:` and `Page note:`** are optional. They set the heading of the page, which is the playlist's name otherwise, and a line of small print at its foot.

An artist enters the playlist once you have liked one of their songs. An artist you remove leaves the playlist and the page on the next run.

### `docs/albums.txt`: their albums

The file holds one block per artist: the artist's name as written in `artists.txt`, then that artist's lines, indented.

```text
Kyuss
  note: Start with Welcome to Sky Valley.
  Sons of Kyuss | 1990 | optional | EP
  Wretch | 1991
  Blues for the Red Sun | 1992 | The breakthrough
```

- **The name connects the two files.** The page shows the artists of `artists.txt`, in that file's order, each with the albums of its block. Capital letters, accents and punctuation in the name do not matter.
- **A run writes the block of every listed artist that has none.** Studio albums go on the list, EPs are marked `optional`, and live albums, compilations and demos are left out. An optional album does not count toward the totals on the page.
- **Each artist is looked up once.** An artist that has a block is never looked up again by `./run.sh`, so a run with no new artist sends nothing to MusicBrainz.
- **The blocks are yours to edit.** Add a line for an album the draft missed, delete a line to drop an album, add or remove `| optional`, correct a year, or add a note after the last `|`. A run only ever adds lines and never changes or removes one of yours. To have a block written afresh, delete it and run again.
- **A name MusicBrainz has nothing for gets a block that says so.** Type the albums into that block, or correct the name in `artists.txt` and delete the block.
- **Three more lines are possible in a block.** `note:` shows a line under the artist's name. `finished` shows an artist without albums as done. `sample first` keeps the artist out of "Up next".
- **A title that starts with `#` or `note:`** takes a `\` in front, as in `\#1 Record | 1972`, so that it is not read as a remark or a note. The script writes such titles that way itself.
- **An album that is not out yet** carries its full date, such as `2027-03-12`. The page lists it under "On the calendar" until that day and as an album from then on.
- **`./run.sh --check-releases`** looks on MusicBrainz for albums that came out since the last look and adds them at the end of their blocks. An album you deleted is not added again. The first check of a block that you typed yourself, as all blocks of the included list were, adds only albums that are not out yet: everything else MusicBrainz lists is taken as already there or left out on purpose. Later checks add whatever is new.
- **A block whose artist you removed from `artists.txt`** stays in the file and is not shown.

When several artists share a name, the run takes the one that has an album your liked songs are on and tells you which one it took. When you have no liked song by the artist yet, it takes the best match by name and lists the others with their MusicBrainz links. If it took the wrong one, put the right artist's link from [musicbrainz.org](https://musicbrainz.org) after the name in `artists.txt`, delete the artist's block in `albums.txt`, and run again:

```text
Attila https://musicbrainz.org/artist/THE-ARTIST-ID
```

## The album page

`docs/index.html` holds no artists or albums of its own. Each time it opens, it reads `artists.txt`, `albums.txt` and `progress.json` from the folder it sits in. Nothing has to be rebuilt after an edit: publish, and reload the page.

- **Ticks are saved in your browser,** on the device you ticked them on. They are not sent anywhere.
- **To carry ticks to another device,** click **Export progress** on the page, then **Import progress** on the other device.
- **To give every new browser your ticks,** save the exported file as `docs/progress.json` and publish. A browser that already has ticks of its own keeps them.
- **A tick belongs to an album's artist, title and year.** Correcting a year, or the accents and punctuation of a name, keeps the tick. After you retitle an album, tick it again.
- **A page opened straight from the file** cannot read the text files, because browsers block that. Use `./run.sh --preview`.

## Usage

| Command | What it does |
| --- | --- |
| `./run.sh` | Builds the playlist, or refreshes it if it exists, and adds the albums of new artists to `docs/albums.txt`. |
| `./run.sh --publish` | Does the same, and sends the lists to GitHub, which updates your page. It first brings in what another computer of yours published. |
| `./run.sh --preview` | Opens the album page from this computer in your browser. Changes nothing. Press Ctrl-C to stop. |
| `./run.sh --check-releases` | A normal run that also looks on MusicBrainz for albums that came out since the last look. It asks about every artist, at one request a second. |
| `./run.sh --dry-run` | Lists the songs it would write, the duplicates it would collapse and the artists whose albums it would look up. Changes nothing and does not contact MusicBrainz. |
| `./run.sh --verify` | Compares the playlist with your likes and lists the differences, up to 25 of each kind. Changes nothing. Exits with code 1 when they differ. |
| `./run.sh --full` | Ignores the local cache: rescans all Liked Songs and looks the playlist up in your library again. It finds the playlist even if you renamed it in the Spotify app, and creates a new one if you deleted it. |
| `./run.sh --public` | Makes the playlist public. It applies only when the playlist is created. |
| `./run.sh --reset` | Asks for your Spotify credentials again, then runs as usual. `--reset` must be the first argument. |

Options combine, as in `./run.sh --publish --check-releases`. A run exits with code 0 on success. Any failure exits with a non-zero code and one line that says what went wrong.

## How songs are chosen

### Artist IDs

`artist_ids.json` maps each listed artist to its Spotify artist ID. An entry is added the first time one of the artist's songs shows up in your likes, by matching the artist name. After that only the ID counts. A song is included when any of its credited artists is on your list, so collaborations are included too.

Edit the file to correct a match, or to cover an artist that Spotify splits across two profiles:

```json
"Some Artist": ["first-artist-id", "second-artist-id"]
```

An artist's ID is the part after `/artist/` in the artist's Spotify link. The script prints a warning when several artists share a listed name, and when another artist with that name has more of your likes than the saved one.

### Duplicate versions

When you like several versions of one song, one of them stays in the playlist:

- A title that ends in an edition tag, such as `- Remastered 2015`, `(Deluxe Edition)`, `[Bonus Track]` or `(Radio Edit)`, is treated as the same song as the plain title. If you like several recordings with that title, the tagged one joins the recording closest to it in length.
- A single or a compilation track with the same title as an album track is treated as another release of that album track.
- Two album tracks with the same title count as the same song when their lengths are within five seconds, which is what a reissue of the same recording looks like. An "Intro" on two different albums, or a re-recording on a later album, stays in as a separate song.
- A tag that names another recording, such as `(Live)`, `- Demo`, `(Acoustic)` or `(Re-Recorded)`, keeps the song separate, even next to an edition word, as in `(Live; 2011 Remaster)`.

Of the versions that collapse, the script keeps an album track over a single, a single over a compilation, and then the earliest release. The result does not depend on the order you liked the songs in. `--dry-run` lists every collapsed pair.

### Order

Artists appear in the order of the list. Within an artist, songs are ordered by album release date, then album name, disc and track number.

## Cache and request use

Spotify limits how many requests an app may make (see [rate limits](https://developer.spotify.com/documentation/web-api/concepts/rate-limits)), so the script keeps a local copy of your Liked Songs in `.playlist_state.json`.

- The first run reads all Liked Songs, 50 per request.
- Later runs read only the songs liked since the previous run.
- A full rescan happens when the number of liked songs shows that something was unliked, once a week, and with `--full`.
- The playlist is rewritten only when its songs changed or someone edited it. A rewrite replaces the whole playlist, 100 songs per request, and reads it back to check.

A brief Spotify server error is retried up to three times. A rate limit is never waited out: the run stops and reports it.

## Troubleshooting

**The browser shows "INVALID_CLIENT: Invalid redirect URI".** The redirect URI saved in your Spotify app differs from `http://127.0.0.1:8888/callback`. Open the app on the dashboard, edit it under Basic Information, and make the two match character for character. Then press Ctrl-C in the terminal and run again.

**The browser shows another Spotify error, the terminal says "Spotify sign-in failed", or you changed the app's credentials.** The saved Client ID or Client Secret is wrong. Press Ctrl-C if the script is still waiting, then run `./run.sh --reset` and enter both again.

**"Spotify sign-in needs the port in http://127.0.0.1:8888/callback, and another program on this computer is using it."** The first sign-in listens on port 8888 for the browser's answer. Jupyter uses the same port by default. `lsof -i :8888` shows which program holds it. Close that program and run again.

**"Spotify returned an error (403)."** Spotify refused the request for this account. A personal app works only while its owner has Premium, and only for the owner and the accounts the owner added under User Management ([access tiers](https://developer.spotify.com/documentation/web-api/concepts/access-tiers)). If the browser was signed in to another Spotify account when you approved access, sign out of Spotify there, delete `.cache` in this folder, and run again.

**"Spotify rate limit reached for this app."** Spotify has paused the app's requests. The message says how long to wait when Spotify provides that. Nothing is lost: if the run stopped while writing, the next successful run rebuilds the playlist.

**An artist's songs are missing.** Every run lists the artists without a matched liked song. Check the spelling first: when a listed name is close to an artist you have liked songs by, the run says so. If the spelling is right and you have liked songs by the artist, the ID saved in `artist_ids.json` probably belongs to another artist with the same name. Replace it with the right ID.

**Another artist's songs appear.** The cause and the fix are the same: correct the artist's entry in `artist_ids.json`.

**"MusicBrainz is not answering right now."** MusicBrainz is a free service and is often busy. The playlist is already done at that point. The albums that were found are saved, and the next run looks up the rest.

**"MusicBrainz has no artist with this name"** or **"lists no studio albums or EPs under this name."** Check the spelling in `docs/artists.txt`. The message lists close names when there are any. After correcting the name, delete the block the run wrote for the old name in `docs/albums.txt`. If the artist is not on MusicBrainz, type its albums into that block yourself.

**An artist's albums are wrong or incomplete.** Edit the artist's block in `docs/albums.txt`: every line is `Title | year`. Your edits stay, because a run only ever adds lines.

**"git could not save the lists"** with "Please tell me who you are" or "no email was given". Git needs a name and an email address for the commit that `--publish` makes. Set them once in your copy with `git config user.name "Your Name"` and `git config user.email "you@example.com"`. GitHub shows an address that keeps yours private under **Settings**, **Emails**.

**An artist shows another artist's albums.** Several artists share that name. Follow [the steps for a shared name](#docsalbumstxt-their-albums): put the right MusicBrainz link after the name, delete the block, and run again.

**The page says it could not read the text files.** You opened `docs/index.html` straight from the folder. Run `./run.sh --preview` instead.

**"--publish sends the lists to your copy of this project on GitHub, and this folder is not a Git copy of one"**, or **"The lists are saved on this computer but could not be sent to GitHub".** Publishing needs a copy of the project under your own GitHub account, downloaded with `git clone`, and a GitHub sign-in on this computer that may write to it. A clone of someone else's repository can build the playlist but cannot publish. See step 1 of [Setup](#setup).

**"The lists were changed on this computer and on GitHub in the same place."** Two computers edited the same lines before either published. Run `git pull --rebase`, open the file git names, keep the lines you want, remove the marker lines git added, then run `git add` on the file, `git rebase --continue` and `./run.sh --publish`.

**"You already have another playlist named ...".** You changed the playlist's name in `docs/artists.txt` to a name that another playlist of yours already has. Rename or delete one of the two in Spotify, or choose a different name.

**You deleted the playlist in Spotify and it does not come back.** Spotify only removes a deleted playlist from your library ([playlists](https://developer.spotify.com/documentation/web-api/concepts/playlists)). It still exists under its ID, and the script keeps updating that hidden copy. Run `./run.sh --full` once to create a new playlist.

**You chose the wrong list during setup.** If you kept the included list and want your own, delete `docs/artists.txt` and run `./run.sh`: it asks for a playlist name and starts an empty list. Git still has the included list. The rest of the old list (its albums and ticks, its artist IDs and what this computer remembers about its playlist) moves to a `list-backup-<date>` folder, and the old playlist stays on Spotify as it is.

If you started your own list by mistake, `cp -R list-backup-<date>/. .` puts the old one back. If you had already built a playlist from the new list, delete `.playlist_state.json` first. Otherwise the next run renames that playlist and fills it from the old list.

**`artist_ids.json` "is not valid JSON".** A hand edit left a syntax error, often a trailing comma. Fix the line the message points to. The script never overwrites a file it cannot read.

## Files

| File | Purpose | In Git |
| --- | --- | --- |
| `docs/artists.txt` | Your playlist's name and your artists. The file you edit. | yes |
| `docs/albums.txt` | The albums of each artist. Drafted by the script, yours to edit. | yes |
| `docs/index.html` | The album page. It reads the two lists and holds no artists or albums itself. | yes |
| `docs/progress.json` | Optional saved ticks that a browser without ticks starts from. | yes |
| `artist_ids.json` | Map from artist to Spotify artist ID. Safe to edit. | yes |
| `album_sources.json` | Which MusicBrainz artist each block came from and which albums were already seen there. Kept by the script. | yes |
| `run.sh` | Sets up credentials, the artist list and the virtual environment, then runs the script. | yes |
| `playlist_builder.py` | The script: the playlist, `--publish` and `--preview`. | yes |
| `albums.py` | The album file and the MusicBrainz lookups. | yes |
| `common.py` | Helpers the two share. | yes |
| `requirements.txt` | Exact version of every Python package the script installs. | yes |
| `tests/` | Test suite. | yes |
| `.env` | Your Spotify Client ID and Secret. | no |
| `.cache` | Your Spotify login token. | no |
| `.playlist_state.json` | Cached Liked Songs and what this computer remembers about the playlist, including its name. Safe to delete, except between a change of the playlist's name and the next run. | no |
| `list-backup-<date>/` | The list you had before you started a new one. Delete the folder when you no longer need it. | no |
| `.venv/` | Python virtual environment. | no |

## Development

The tests run the real script against stand-ins for Spotify and MusicBrainz that live inside the test process, `run.sh` against a stand-in for `python3`, and `--publish` against a folder that plays GitHub. They need no account, make no requests to Spotify, MusicBrainz or GitHub, and install nothing. The tests of the page's own script run it in Node and are skipped where Node is not installed.

If `./run.sh` has not created `.venv` yet, create it first:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Then run the tests:

```bash
.venv/bin/python -m unittest discover -s tests
```

GitHub Actions runs the same command on every push to `main` and on every pull request, on Python 3.9 and 3.14.

`requirements.txt` lists an exact version for every package, including the ones `spotipy` pulls in, so `run.sh` and CI build the same environment on Python 3.9 through 3.14. `run.sh` installs from it on first use and again whenever the file changes.

The script talks to Spotify only through spotipy's public methods, and a test fails if a call to an internal one is added. A group of tests runs the real spotipy client against a local server and checks the exact requests it sends for the script. Run the tests after changing any version: a failure there shows which request the upgrade changed. The file's header says how to refresh the versions.

The page and the script each read the two text files, in JavaScript and in Python. Tests give both the same files and compare what they make of them, so a change to the file format has to be made in both.
