"""The album lists that the page shows.

docs/albums.txt holds one block per artist: the artist's name, written as in
docs/artists.txt, at the start of a line, then that artist's lines, indented:

    Some Artist
      note: a line about the artist
      First Album | 1999
      An EP | 2001 | optional | EP

An artist in docs/artists.txt without a block gets one drafted from MusicBrainz
(https://musicbrainz.org), the open music encyclopedia: its studio albums, and its EPs
marked optional. Live albums, compilations, demos and the like are left out. An artist
with a block is never looked up by a plain run, so each name is asked about once: a
name MusicBrainz has nothing for gets a block that says so. With --check-releases,
albums that have appeared on MusicBrainz since are added to the blocks that exist.

The file is the person's to edit, so this module only ever adds to it: a block for an
artist that has none, or lines for new albums at the end of a block. It never changes
or removes a line that is there, and it reads the file again right before each change,
because a lookup takes a while and the person may save an edit in that time.
album_sources.json remembers, for each artist, which MusicBrainz artist was used and
which albums were already seen there, so that an album deleted from the file is not
added again.
"""

import json
import re
import time
from datetime import date
from pathlib import Path

import requests

from common import norm, save_json, save_text

ALBUMS_FILE = Path("docs/albums.txt")
SOURCES_FILE = Path("album_sources.json")
API = "https://musicbrainz.org/ws/2/"
ARTIST_PAGE = "https://musicbrainz.org/artist/"
# MusicBrainz asks every program to say what it is and where its author can be reached.
USER_AGENT = "spotify_playlist_builder/1.0 ( https://github.com/michaelglaros/spotify_playlist_builder )"
HEADER = """\
# The albums the page shows for each artist. ./run.sh drafts a block here for every
# artist in artists.txt that has none, once. The blocks are yours to edit: add a line
# for a missing album, delete a line to drop one, add "| optional", fix a year, add a
# note. A run only ever adds lines, and an album you deleted is not added again.
#
#   Artist name, written as in artists.txt
#     note: a line about the artist
#     Album title | year | optional | a note about the album
#
# Two more lines an artist can have: "finished" shows the artist as done without an
# album list, and "sample first" keeps the artist out of "Up next". A title that would
# read as one of these lines, or that starts with #, takes a \\ in front: \\#1 Record | 1972
"""
NOTHING_FOUND = [
    "  # MusicBrainz had no albums under this name when this block was written.",
    "  # Add albums here: Title | year. If the name was misspelled, correct it in artists.txt and delete this block.",
]
MARKER = re.compile(r"finished|sample first|note\s*:.*", re.I)
NOT_A_TITLE = re.compile(r"[#\\]|note\s*:", re.I)    # a title that starts like this is written with a \ in front
DATE = re.compile(r"\d{4}(-\d\d){0,2}")
BRACKETS = re.compile(r"\s*[(\[][^()\[\]]*[)\]]\s*$")
MOST_COMPARED = 5       # of several artists with one name, how many have their albums looked at


# ---------- docs/albums.txt ----------

def blocks_in(lines):
    """Where each artist's block is: {norm(name): (its first line, the line after its last)}.
    A name that has two blocks counts with the first."""
    found, name, start, end = {}, None, 0, 0
    for i, raw in enumerate(lines):
        if not raw.strip():
            continue
        if raw[0] in " \t":
            end = i + 1                              # an indented line belongs to the open block
            continue
        if name is not None:
            found.setdefault(name, (start, end))
        name = None if raw.startswith("#") else norm(raw.strip())
        start, end = i, i + 1
    if name is not None:
        found.setdefault(name, (start, end))
    return found


def albums_in(lines, block):
    """The albums of one block, as (title, year) with '' for a line without a year."""
    found = []
    for raw in lines[block[0] + 1:block[1]]:
        line = raw.strip()
        if line.startswith("\\"):
            line = line[1:]                          # an album whatever it looks like
        elif not line or line.startswith("#") or MARKER.fullmatch(line):
            continue
        fields = [field.strip() for field in line.split("|")]
        rest = [field for field in fields[1:] if field]
        if fields[0]:
            found.append((fields[0], rest[0][:4] if rest and DATE.fullmatch(rest[0]) else ""))
    return found


def with_block(lines, listed, name, body):
    """The lines with a block added for the artist, where the artist stands in the list:
    under the block of the nearest artist listed above it that has one, or above the first
    block when none has."""
    blocks = blocks_in(lines)
    block = [name, *body]
    for above in reversed(listed[:listed.index(name)]):
        if norm(above) in blocks:
            at = blocks[norm(above)][1]
            return lines[:at] + ["", *block] + lines[at:]
    if blocks:
        at = min(start for start, _ in blocks.values())
        return lines[:at] + [*block, ""] + lines[at:]
    return lines + ([""] if lines and lines[-1].strip() else []) + block


def is_future(day, today):
    """Whether a release date (a year, a year and month, or a full day) lies after today."""
    return day > today[:len(day)]


def album_line(album, today, eps_optional=True):
    """One line of a block. An album that is not out yet keeps its full date, which is
    how the page knows to show it under "On the calendar" until that day."""
    out = is_future(album["date"], today)
    title = " ".join(album["title"].replace("|", "/").split())
    if NOT_A_TITLE.match(title):
        title = "\\" + title
    fields = [title, album["date"] if out else album["date"][:4]]
    return "  " + " | ".join(fields + (["optional"] if album["ep"] and eps_optional else [])
                              + (["EP"] if album["ep"] else []))


def album_key(title):
    """A title for comparison: 'Nothing (Remastered)' and 'Nothing' are one album."""
    return norm(BRACKETS.sub("", title)) or norm(title)


def read_lines(say):
    """docs/albums.txt as (its lines, how it was saved), or None when the file can't be
    read. Without a file: the header alone. A line ends at a line feed and nowhere else,
    which is how the page reads the file too. How it was saved is the mark Windows Notepad
    puts at the start and the line ending, and a save keeps both."""
    try:
        text = ALBUMS_FILE.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return HEADER.splitlines(), ("", "\n")
    except UnicodeDecodeError:
        say(f"{ALBUMS_FILE} can't be read as text, so no albums were looked up. Save it as UTF-8.")
        return None
    mark = "\ufeff" if text.startswith("\ufeff") else ""
    lines = [line[:-1] if line.endswith("\r") else line for line in text[len(mark):].split("\n")]
    if lines and not lines[-1]:
        lines.pop()                                  # what follows the last line end is not a line
    return lines, (mark, "\r\n" if "\r\n" in text else "\n")


def write_lines(lines, saved_as):
    mark, ending = saved_as
    save_text(ALBUMS_FILE, mark + ending.join(lines) + ending)


def without_block(listed, say=print):
    """The listed artists that have no block yet."""
    read = read_lines(say)
    return [] if read is None else [name for name in listed if norm(name) not in blocks_in(read[0])]


# ---------- MusicBrainz ----------

class Busy(Exception):
    """MusicBrainz did not answer."""


class MusicBrainz:
    """Reads from the MusicBrainz API: at most one request a second, which its rules ask
    for, and patient tries when the server says it is busy, which it often does: in a
    trial it turned away more than half of all requests, sometimes five in a row."""

    def __init__(self, pause=1.1, waits=(2, 4, 8, 16, 30, 30)):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.pause, self.waits, self.last = pause, waits, None

    def get(self, path, **params):
        """The answer to one request, or None when MusicBrainz has no such thing."""
        for wait in (*self.waits, None):
            if self.last is not None:
                time.sleep(max(0.0, self.last + self.pause - time.monotonic()))
            try:
                answer = self.session.get(API + path, params={**params, "fmt": "json"}, timeout=20)
                self.last = time.monotonic()
                if answer.status_code == 200:
                    return answer.json()
                if answer.status_code in (400, 404):
                    return None
            except (requests.RequestException, ValueError):
                self.last = time.monotonic()
            if wait is None:
                raise Busy()
            time.sleep(wait)


def release_groups(mb, artist_id):
    """The artist's studio albums and EPs that have a release date, oldest first; None
    when MusicBrainz has no such artist. An entry without a date is left for a later
    look: it is an announcement, and it gets its date once the release is known."""
    albums, offset = [], 0
    while True:
        page = mb.get("release-group", artist=artist_id, type="album|ep", limit=100, offset=offset,
                      **{"release-group-status": "website-default"})
        if page is None:
            return None
        groups = page.get("release-groups") or []
        for g in groups:
            day = g.get("first-release-date") or ""
            if not g.get("secondary-types") and day:
                albums.append({"id": g["id"], "title": g["title"], "date": day, "ep": g.get("primary-type") == "EP"})
        offset += len(groups)
        if not groups or offset >= page.get("release-group-count", 0):
            return sorted(albums, key=lambda a: (a["date"], a["title"]))


def candidates(mb, name, spotify_ids):
    """The MusicBrainz artists that may be the listed one, likeliest first. An artist's
    Spotify page is the surest way in: many MusicBrainz artists link to theirs. Without
    it the name decides."""
    linked = {}
    for spotify_id in spotify_ids:
        page = mb.get("url", resource=f"https://open.spotify.com/artist/{spotify_id}", inc="artist-rels") or {}
        for relation in page.get("relations") or []:
            if relation.get("artist"):
                linked.setdefault(relation["artist"]["id"], relation["artist"])
    if linked:
        return list(linked.values())
    # The search finds every artist whose name contains the words, best match first. A
    # common name has many (16 artists are called exactly "Attila"), hence the long page.
    phrase = name.replace("\\", "\\\\").replace('"', '\\"')
    hits = (mb.get("artist", query=f'artist:"{phrase}"', limit=100) or {}).get("artists") or []
    return [a for a in hits if norm(a["name"]) == norm(name)]


def close_names(mb, name):
    """' Close names: Metallica.' for a name that may be misspelled, or '' when nothing comes close."""
    words = re.findall(r"\w+", name)
    hits = mb.get("artist", query=" AND ".join(f"artist:{word}~" for word in words), limit=4) if words else None
    names = [a["name"] for a in (hits or {}).get("artists") or [] if norm(a["name"]) != norm(name)][:3]
    return f" Close names: {', '.join(names)}." if names else ""


def count(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def describe(artist):
    """'Attila (US metalcore band)': the name with what MusicBrainz says to tell it apart."""
    detail = artist.get("disambiguation") or ", ".join(x for x in (artist.get("type"), artist.get("country")) if x)
    return f"{artist['name']} ({detail})" if detail else artist["name"]


def find(mb, name, link, chosen, spotify_ids, evidence, evidence_is, artists_file, say):
    """The MusicBrainz artist for a listed name: (its ID, its albums); (None, []) when
    MusicBrainz has no artist of that name; None when the link in the list leads nowhere,
    which is for the person to put right. `link` is the ID the list links to, `chosen` the
    one an earlier run took. `evidence` is album titles known to be this artist's, and
    `evidence_is` says in words what they are. Among several artists of one name, the
    likeliest one that has one of those albums is taken, and without such an album the
    likeliest by name."""
    for known in filter(None, (link, chosen)):
        albums = release_groups(mb, known)
        if albums is not None:
            return known, albums
        if known == link:
            say(f"  {name}: {ARTIST_PAGE}{known} is not an artist on MusicBrainz. Check the link in {artists_file}.")
            return None
        # The artist an earlier run took is gone from MusicBrainz: look for it again.
    options = candidates(mb, name, spotify_ids)
    if not options:
        say(f"  {name}: MusicBrainz has no artist with this name.{close_names(mb, name)} Check the spelling in "
            f"{artists_file}, or add the albums to {ALBUMS_FILE} yourself.")
        return None, []
    # One request per artist looked at, so stop at the first that fits, and look at one
    # only when there is nothing to tell them apart by.
    wanted = {album_key(title) for title in evidence}
    best = None
    for artist in options[:MOST_COMPARED if wanted else 1]:
        albums = release_groups(mb, artist["id"]) or []
        shared = len(wanted & {album_key(a["title"]) for a in albums})
        best = best or (artist, albums)
        if shared:
            break
    else:
        (artist, albums), shared = best, 0
    if len(options) > 1 and shared:
        say(f"  {name}: {len(options)} artists on MusicBrainz have this name. Took {describe(artist)}, which has "
            f"{count(shared, 'album')} {evidence_is}.")
    elif len(options) > 1:
        say(f"  {name}: {len(options)} artists on MusicBrainz have this name. Took {describe(artist)}, the best "
            f"match by name. If it is another one, put that artist's link after the name in {artists_file}, "
            f"delete the artist's block in {ALBUMS_FILE} and run again:")
        for other in options[1:MOST_COMPARED]:
            say(f"      {describe(other)}  {ARTIST_PAGE}{other['id']}")
    return artist["id"], albums


# ---------- drafting and checking ----------


def update(listed, links, spotify_ids, liked_albums, artists_file, check=False, today=None, say=print):
    """Draft a block for each listed artist that has none. With check, also add to the
    blocks that exist the albums MusicBrainz has gained since the last look.

    links: {name: MusicBrainz artist ID} for the artists the list links to.
    spotify_ids: {name: [Spotify artist IDs]}.  liked_albums: {name: album titles}.
    MusicBrainz is contacted only when there is an artist to look up, and a run stopped
    by a busy MusicBrainz keeps what it has done so far."""
    read = read_lines(say)
    if read is None:
        return
    today = today or date.today().isoformat()
    blocks = blocks_in(read[0])
    drafts = [name for name in listed if norm(name) not in blocks]
    checks = [name for name in listed if norm(name) in blocks] if check else []
    if not drafts and not checks:
        return
    try:
        sources = json.loads(SOURCES_FILE.read_text(encoding="utf-8")) if SOURCES_FILE.exists() else {}
    except ValueError:
        sources = None
    if not isinstance(sources, dict):
        # It says which albums were seen before. Starting it over would hide new releases.
        say(f"{SOURCES_FILE} is not valid JSON, so no albums were looked up. Fix the file, or delete it "
            f"and run again.")
        return
    mb = MusicBrainz()
    saved_as = {norm(key): key for key in sources}
    was = dict(sources)

    def source(name):
        entry = sources.get(saved_as.get(norm(name)))
        return entry if isinstance(entry, dict) else {}

    def remember(name, artist_id, seen):
        sources.pop(saved_as.get(norm(name)), None)
        sources[name] = {"musicbrainz": artist_id, "seen": sorted(seen)}
        saved_as[norm(name)] = name

    def look_up(name, evidence, evidence_is):
        return find(mb, name, links.get(name), source(name).get("musicbrainz"), spotify_ids.get(name) or [],
                    evidence, evidence_is, artists_file, say)

    def change(edit):
        """Make one change to the album file as it is now, not as it was when the run began:
        the lookups take a while, and the person may have saved an edit of their own since."""
        now = read_lines(say)
        if now is not None:
            changed = edit(now[0])
            if changed is not None:
                write_lines(changed, now[1])

    todo = drafts + checks
    say(f"Looking up albums on MusicBrainz for {count(len(todo), 'artist')}. It allows one request a second "
        f"and is often busy, so an artist can take a minute.")
    added = 0
    try:
        for name in drafts:
            found = look_up(name, liked_albums.get(name) or (), "your liked songs are on")
            todo.remove(name)
            if found is None:
                continue
            artist_id, albums = found
            eps = sum(a["ep"] for a in albums)
            if albums:
                # An artist with EPs alone has them as its albums: marked optional, none would count.
                body = [album_line(a, today, eps_optional=eps < len(albums)) for a in albums]
                waiting = sum(is_future(a["date"], today) for a in albums)
                say(f"  {name}: {count(len(albums) - eps, 'album')}"
                    + (f", {count(eps, 'EP')}{' marked optional' if eps < len(albums) else ''}" if eps else "")
                    + (f", {waiting} of them not out yet" if waiting else "") + ".")
            else:
                # A block all the same, so that the runs after this one do not ask again.
                body = NOTHING_FOUND
                if artist_id:     # a misspelled name can be the name of an artist without albums: "Metalica" is one
                    say(f"  {name}: MusicBrainz lists no studio albums or EPs under this name."
                        f"{close_names(mb, name)} If the name is right, add the albums to its block in {ALBUMS_FILE}.")
            change(lambda lines: None if norm(name) in blocks_in(lines) else with_block(lines, listed, name, body))
            remember(name, artist_id, (a["id"] for a in albums))
        for name in checks:
            read = read_lines(say)
            block = read and blocks_in(read[0]).get(norm(name))
            if not block:
                todo.remove(name)                    # its block went while the others were looked up
                continue
            titles = [title for title, _ in albums_in(read[0], block)]
            found = look_up(name, titles or liked_albums.get(name) or (),
                            "its block lists" if titles else "your liked songs are on")
            todo.remove(name)
            if found is None or found[0] is None:
                continue
            artist_id, albums = found
            seen = source(name).get("seen")
            if seen is None:
                # The first look at a block that was written by hand: what MusicBrainz has
                # today was left out on purpose or is already there, except what is not out yet.
                new = [a for a in albums if is_future(a["date"], today)]
            else:
                new = [a for a in albums if a["id"] not in seen]
            lines_added = []

            def add(lines):
                block = blocks_in(lines).get(norm(name))
                if block is None:
                    return None
                # Not what the block already holds: the same title with the same year, or with no year.
                have = {(album_key(title), year) for title, year in albums_in(lines, block)}
                for a in new:
                    if not {(album_key(a["title"]), a["date"][:4]), (album_key(a["title"]), "")} & have:
                        lines_added.append(a)
                return lines[:block[1]] + [album_line(a, today) for a in lines_added] + lines[block[1]:]

            change(add)
            remember(name, artist_id, {*(seen or ()), *(a["id"] for a in albums)})
            for a in lines_added:
                added += 1
                say(f"  {name}: added {a['title']} ({a['date']}" + (", not out yet)." if is_future(a["date"], today) else ")."))
        if checks and not added:
            say("  No new albums.")
    except Busy:
        again = "Run ./run.sh --check-releases again to finish." if check else "The next run tries again."
        say(f"MusicBrainz is not answering right now. Not looked up: {', '.join(todo)}. {again}")
    finally:
        if sources != was:
            save_json(SOURCES_FILE, sources, sort=True)
