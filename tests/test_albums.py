"""Tests for the album page and what feeds it: docs/albums.txt and the MusicBrainz
lookups that draft it (albums.py), the page's own reading of the two text files
(docs/index.html), --publish and --preview.

MusicBrainz is a stand-in inside the test process (tests/fake_musicbrainz.py), or a
server on this computer where the real client is tested. GitHub is a folder on this
computer. The page's script runs in Node, and those tests are skipped where Node is
not installed. Nothing leaves this computer.

Run them with:  python -m unittest discover -s tests
"""

import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import requests

from test_playlist_builder import ALBUMS, ARTISTS, PLAYLIST, ROOT, ScriptCase, no_real_musicbrainz, script, uri
from fake_musicbrainz import album, mbid
from fake_spotify import track

albums = script.albums
RealMusicBrainz = albums.MusicBrainz         # kept before setUpModule puts the guard in its place
PAGE = ROOT / "docs" / "index.html"
NODE = shutil.which("node")
GIT = shutil.which("git")

# Runs the part of the page's script that reads the text files, outside a browser.
PAGE_DRIVER = """
const fs = require("fs");
const html = fs.readFileSync(process.argv[2], "utf8");
const source = html.slice(html.indexOf("<script>") + 8, html.lastIndexOf("</script>"));
const page = { exports: {} };
new Function("module", source)(page);
const asked = JSON.parse(fs.readFileSync(0, "utf8"));
const built = page.exports.buildPage(asked.artists, asked.albums, asked.today);
console.log(JSON.stringify({ page: built, ticks: page.exports.carryOver(asked.ticks, built.artists) }));
"""

# Runs the whole of the page's script against a stand-in for the browser: elements that
# only remember what was put in them, a storage, and the files the page asks for.
BROWSER_DRIVER = """
const fs = require("fs");
const html = fs.readFileSync(process.argv[2], "utf8");
const source = html.slice(html.indexOf("<script>") + 8, html.lastIndexOf("</script>"));
const asked = JSON.parse(fs.readFileSync(0, "utf8"));
const elements = {}, onChange = [], kept = { ...asked.storage };
const element = id => elements[id] || (elements[id] = { id, innerHTML: "", textContent: "", hidden: false, style: {},
  dataset: {}, addEventListener() {}, classList: { add() {}, toggle() {} } });
const browser = {
  document: { title: "", body: { classList: { add() {}, toggle() {} } }, getElementById: element,
    querySelector: () => null, querySelectorAll: () => [], createElement: () => ({ click() {} }),
    addEventListener: (kind, heard) => { if (kind === "change") onChange.push(heard); } },
  location: { pathname: asked.pathname },
  localStorage: { getItem: key => (key in kept ? kept[key] : null), setItem: (key, value) => { kept[key] = String(value); } },
  fetch: async address => { const text = asked.files[address.split("?")[0]];
    return { ok: text != null, text: async () => text || "" }; },
};
new Function(...Object.keys(browser), "module", source)(...Object.values(browser), undefined);
setTimeout(() => {
  for (const key of asked.ticks) onChange.forEach(heard => heard({ target: { id: "", checked: true, dataset: { key } } }));
  console.log(JSON.stringify({ main: element("main").innerHTML, calendar: element("cal").innerHTML,
    title: element("title").textContent, ticked: Number(element("st-albums").textContent), storage: kept }));
}, 100);
"""


def setUpModule():
    no_real_musicbrainz()


def node(driver, asked):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "driver.js"
        path.write_text(driver, encoding="utf-8")
        done = subprocess.run([NODE, str(path), str(PAGE)], input=json.dumps(asked), capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


def opened_in_a_browser(files, storage=None, pathname="/copy/", ticks=()):
    """The page after it was opened and the albums with these keys were ticked: what it shows,
    how many albums count as ticked, and what the browser keeps."""
    return node(BROWSER_DRIVER, {"files": files, "storage": storage or {}, "pathname": pathname, "ticks": list(ticks)})


def read_by_the_page(artists, album_text, today="2026-06-15", ticks=None):
    """What docs/index.html makes of the two text files: (page, ticks after carrying over)."""
    answer = node(PAGE_DRIVER, {"artists": artists, "albums": album_text, "today": today, "ticks": ticks or {}})
    return answer["page"], answer["ticks"]


def shown(artist):
    """An artist's albums as the page lists them: (title, year, optional, note)."""
    return [(a["t"], a["y"], a["opt"], a["n"]) for a in artist["albums"]]


class AlbumCase(ScriptCase):
    def album_text(self):
        return albums.ALBUMS_FILE.read_text(encoding="utf-8")

    def use_albums(self, text):
        albums.ALBUMS_FILE.write_text(text, encoding="utf-8")

    def forget(self, *names):
        """Take the artists' blocks out of the album file, as if they had just been listed."""
        text = ALBUMS
        for name in names:
            start = text.index(name + "\n")
            text = text[:start] + text[text.index("\n\n", start) + 2:] if "\n\n" in text[start:] else text[:start]
        self.use_albums(text)

    def sources(self):
        return json.loads(albums.SOURCES_FILE.read_text(encoding="utf-8"))

    def everyone_on_musicbrainz(self):
        """The four listed artists with the albums their blocks hold. Returns their IDs by name."""
        return {"Alpha": self.mb.add_artist(1, "Alpha", album(11, "First Light", "2000")),
                "Beta": self.mb.add_artist(2, "Beta", album(21, "Old One", "1995")),
                "Gamma": self.mb.add_artist(3, "Gamma", album(31, "Zenith", "2001")),
                "Delta": self.mb.add_artist(4, "Delta", album(41, "Debut", "1999"))}


class Drafting(AlbumCase):
    """An artist in the list without a block in docs/albums.txt gets one from MusicBrainz."""

    def test_new_artist_gets_its_albums_at_its_place_in_the_list(self):
        self.forget("Gamma")
        self.sp.like(track("g1", "Song", "G", "Gamma", album="Zenith"))
        self.mb.add_artist(1, "Gamma", album(17, "Next", "2099-05-01"), album(12, "Short | One", "2003", "EP"),
                           album(13, "Zenith Live", "2004", also=["Live"]), album(14, "Best Of", "2005", also=["Compilation"]),
                           album(15, "Only Announced", ""), album(16, "A Single", "2002", "Single"),
                           album(11, "Zenith", "2001-06-01"), spotify=["G"])
        out = self.run_script()
        # Studio albums, oldest first; EPs optional; live, compilation and undated entries left
        # out; an album that is not out yet keeps its full date; a bar in a title can't stay one.
        self.assertEqual(self.album_text(), ALBUMS.replace(
            "Gamma\n  Zenith | 2001\n", "Gamma\n  Zenith | 2001\n  Short / One | 2003 | optional | EP\n  Next | 2099-05-01\n"))
        self.assertIn("Gamma: 2 albums, 1 EP marked optional, 1 of them not out yet.", out)
        self.assertEqual([path for path, _ in self.mb.calls], ["url", "release-group"])   # found by its Spotify page
        self.assertEqual(self.playlist(), [uri("g1")])

    def test_run_with_every_block_in_place_looks_nothing_up_and_leaves_the_file_alone(self):
        mine = ALBUMS.replace("  Zenith | 2001\n", "  Zenith | 2001 | optional | my favourite\n  # a remark of mine\n")
        self.use_albums(mine)
        self.sp.like(track("a1", "Opener", "A", "Alpha"))
        self.run_script()
        self.run_script("--full")
        self.assertEqual(self.album_text(), mine)
        self.assertEqual(self.mb.calls, [])
        self.assertFalse(albums.SOURCES_FILE.exists())

    def test_artist_you_have_not_listened_to_yet_is_found_by_name(self):
        # What this is for: list an artist to explore, and get the albums to tick off.
        self.forget("Delta")
        self.mb.add_artist(1, "Delta Force", album(11, "Another Band", "1990"))
        self.mb.add_artist(2, "Delta", album(21, "Debut", "1999"))
        out = self.run_script()                              # not one liked song yet
        self.assertIn("the playlist was left as it is", out)
        self.assertIn("Delta\n  Debut | 1999\n", self.album_text())
        self.assertNotIn("Another Band", self.album_text())
        self.assertEqual(self.sp.writes, [])

    def test_of_several_artists_with_one_name_the_one_whose_albums_you_liked_is_used(self):
        self.forget("Gamma")
        self.sp.like(track("g1", "Song", "G", "Gamma", album="Zenith (Deluxe Edition)"))
        other = self.mb.add_artist(1, "Gamma", album(11, "Polka Party", "1975"), about="polka trio")
        meant = self.mb.add_artist(2, "Gamma", album(21, "Zenith", "2001"), about="rock band")
        self.mb.add_artist(3, "Gamma", album(31, "Never Looked At", "1960"))
        out = self.run_script()
        self.assertEqual([path for path, _ in self.mb.calls].count("release-group"), 2)    # stops at the one that fits
        self.assertIn("Gamma\n  Zenith | 2001\n", self.album_text())
        self.assertNotIn("Polka Party", self.album_text())
        self.assertIn("Gamma: 3 artists on MusicBrainz have this name. Took Gamma (rock band), which has "
                      "1 album your liked songs are on.", out)
        self.assertNotIn(other, out)                         # a pick with a reason needs no list of the others
        self.assertEqual(self.sources()["Gamma"]["musicbrainz"], meant)

    def test_wrong_pick_is_put_right_with_a_link_after_the_name(self):
        self.forget("Gamma")
        self.mb.add_artist(1, "Gamma", album(11, "Polka Party", "1975"), about="polka trio")
        meant = self.mb.add_artist(2, "Gamma", album(21, "Zenith", "2001"), about="rock band")
        self.sp.like(track("g1", "Song", "G", "Gamma", album="A Single Nobody Lists"))
        out = self.run_script()                              # nothing to tell the two apart by
        self.assertIn("Took Gamma (polka trio), the best match by name.", out)
        self.assertIn(f"Gamma (rock band)  https://musicbrainz.org/artist/{meant}", out)
        self.assertIn("Polka Party", self.album_text())
        # What the message says to do: the right link after the name, the block deleted.
        self.use_list(ARTISTS.replace("Gamma\n", f"Gamma   https://musicbrainz.org/artist/{meant}\n"))
        self.forget("Gamma")
        self.mb.calls.clear()
        self.run_script()
        self.assertIn("Gamma\n  Zenith | 2001\n", self.album_text())
        self.assertNotIn("Polka Party", self.album_text())
        self.assertEqual([path for path, _ in self.mb.calls], ["release-group"])      # no search needed
        self.assertEqual(self.playlist(), [uri("g1")])                                # the link is not part of the name

    def test_link_that_is_not_a_musicbrainz_artist_link_stops_the_run(self):
        self.use_list(ARTISTS.replace("Gamma\n", "Gamma https://example.com/gamma\n"))
        with self.assertRaises(SystemExit) as stop:
            self.run_script()
        self.assertIn("line 9: the link after 'Gamma' is not a MusicBrainz artist link", str(stop.exception))
        self.assertEqual(self.sp.calls, [])

    def test_link_to_an_artist_musicbrainz_does_not_have_is_reported(self):
        self.use_list(ARTISTS.replace("Gamma\n", f"Gamma https://musicbrainz.org/artist/{mbid(99)}\n"))
        self.forget("Gamma")
        self.assertIn(f"https://musicbrainz.org/artist/{mbid(99)} is not an artist on MusicBrainz", self.run_script())
        self.assertNotIn("Gamma", self.album_text())

    def test_every_saved_spotify_id_of_an_artist_is_looked_up(self):
        # Two Spotify pages saved for one name can be two different artists on MusicBrainz.
        self.forget("Gamma")
        script.save_json(script.ID_FILE, {"Gamma": ["G-old", "G"]})
        self.sp.like(track("g1", "Song", "G", "Gamma", album="Zenith"))
        self.mb.add_artist(1, "Gamma", album(11, "Early Days", "1990"), spotify=["G-old"], about="first line-up")
        self.mb.add_artist(2, "Gamma", album(21, "Zenith", "2001"), spotify=["G"])
        self.run_script()
        self.assertIn("Gamma\n  Zenith | 2001\n", self.album_text())
        self.assertEqual([path for path, _ in self.mb.calls], ["url", "url", "release-group", "release-group"])

    def test_name_musicbrainz_does_not_know_gets_a_spelling_hint_and_is_asked_about_once(self):
        self.use_list(ARTISTS + "Metalica\n")
        self.mb.add_artist(1, "Metallica", album(11, "Kill", "1983"))
        self.mb.add_artist(2, "Metalica Tribute Band", album(21, "Covers", "2010"))    # contains the name: not it
        out = self.run_script()
        self.assertIn("Metalica: MusicBrainz has no artist with this name. "
                      "Close names: Metallica, Metalica Tribute Band.", out)
        self.assertTrue(self.album_text().endswith("\nMetalica\n" + "\n".join(albums.NOTHING_FOUND) + "\n"))
        self.mb.calls.clear()
        self.run_script()                                    # its block says what to do, so not asked again
        self.assertEqual(self.mb.calls, [])

    def test_name_without_albums_on_musicbrainz_gets_a_spelling_hint_and_is_asked_about_once(self):
        # A misspelled name can be the name of an obscure artist: "Metalica" is one.
        self.use_list(ARTISTS + "Metalica\n")
        self.mb.add_artist(1, "Metalica", album(11, "A Live Tape", "1999", also=["Live"]))
        self.mb.add_artist(2, "Metallica", album(21, "Kill", "1983"))
        out = self.run_script()
        self.assertIn("Metalica: MusicBrainz lists no studio albums or EPs under this name. Close names: Metallica. "
                      "If the name is right, add the albums to its block in docs/albums.txt.", out)
        self.assertIn("Metalica\n" + albums.NOTHING_FOUND[0], self.album_text())
        self.mb.calls.clear()
        self.run_script()
        self.assertEqual(self.mb.calls, [])
        self.use_list(ARTISTS + "Metallica\n")               # the spelling put right
        self.run_script()
        self.assertIn("Metallica\n  Kill | 1983\n", self.album_text())

    def test_artist_without_a_liked_song_costs_two_requests_however_many_share_its_name(self):
        self.forget("Delta")
        for n in range(1, 8):
            self.mb.add_artist(n, "Delta", album(10 * n, f"Album {n}", "1999"))
        self.run_script()
        self.assertEqual([path for path, _ in self.mb.calls], ["artist", "release-group"])
        self.assertIn("Delta\n  Album 1 | 1999\n", self.album_text())

    def test_busy_musicbrainz_never_fails_the_run_and_keeps_what_it_found(self):
        self.forget("Gamma", "Delta")
        self.sp.like(track("a1", "Opener", "A", "Alpha"))
        self.mb.add_artist(1, "Gamma", album(11, "Zenith", "2001"))
        self.mb.add_artist(2, "Delta", album(21, "Debut", "1999"))
        self.mb.answers_left = 2                             # Gamma's search and albums, then busy
        out = self.run_script()
        self.assertEqual(self.playlist(), [uri("a1")])
        self.assertIn("MusicBrainz is not answering right now. Not looked up: Delta. The next run tries again.", out)
        self.assertIn("Gamma\n  Zenith | 2001\n", self.album_text())
        self.assertNotIn("Delta", self.album_text())
        self.assertEqual(self.sources()["Gamma"], {"musicbrainz": mbid(1), "seen": [mbid(11)]})   # and which Gamma it was
        self.mb.answers_left = None
        self.mb.calls.clear()
        self.run_script()
        self.assertIn("Delta\n  Debut | 1999\n", self.album_text())
        self.assertEqual(len(self.mb.calls), 2)              # Delta only: Gamma was kept

    def test_dry_run_and_verify_look_nothing_up(self):
        self.sp.like(track("a1", "Opener", "A", "Alpha"))
        self.run_script()
        self.forget("Gamma", "Delta")
        before = self.album_text()
        self.assertIn("Albums would be looked up on MusicBrainz for 2 of your artists: Gamma, Delta.",
                      self.run_script("--dry-run"))
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            script.run(["--verify"])
        self.assertEqual(self.mb.calls, [])
        self.assertEqual(self.album_text(), before)

    def test_modes_that_change_nothing_refuse_the_options_that_do(self):
        for flags in (["--dry-run", "--publish"], ["--verify", "--check-releases"]):
            with self.subTest(flags=flags), self.assertRaises(SystemExit) as stop, \
                    contextlib.redirect_stderr(io.StringIO()):
                script.run(flags)
            self.assertEqual(stop.exception.code, 2)
        self.assertEqual(self.sp.calls, [])

    def test_copy_without_an_album_file_gets_one_that_starts_with_its_instructions(self):
        albums.ALBUMS_FILE.unlink()
        self.use_list(f"Playlist: {PLAYLIST}\nAlpha\n")
        self.mb.add_artist(1, "Alpha", album(11, "First Light", "2000"))
        self.run_script()
        self.assertEqual(self.album_text(), albums.HEADER + "\nAlpha\n  First Light | 2000\n")

    def test_first_artist_of_the_list_goes_above_the_blocks_that_are_there(self):
        self.use_albums("# my own heading\n\nOmega\n  No Longer Listed | 1980\n\n" + ALBUMS.split("\n\n", 1)[1])
        self.mb.add_artist(1, "Alpha", album(11, "First Light", "2000"))
        self.run_script()
        self.assertTrue(self.album_text().startswith(
            "# my own heading\n\nAlpha\n  First Light | 2000\n\nOmega\n  No Longer Listed | 1980\n\nBeta\n"))

    def test_long_discography_is_read_page_by_page(self):
        self.forget("Delta")
        self.mb.add_artist(1, "Delta", *(album(100 + n, f"Volume {n:03d}", str(1900 + n)) for n in range(120)))
        self.run_script()
        self.assertEqual(self.album_text().count("  Volume "), 120)
        self.assertEqual([params["offset"] for path, params in self.mb.calls if path == "release-group"], [0, 100])

    def test_album_file_that_is_not_text_is_left_alone_and_the_playlist_still_built(self):
        albums.ALBUMS_FILE.write_bytes(b"Alpha\n  Caf\xe9 | 2000\n")
        self.sp.like(track("a1", "Opener", "A", "Alpha"))
        self.assertIn("docs/albums.txt can't be read as text", self.run_script())
        self.assertEqual(albums.ALBUMS_FILE.read_bytes(), b"Alpha\n  Caf\xe9 | 2000\n")
        self.assertEqual(self.playlist(), [uri("a1")])
        self.assertEqual(self.mb.calls, [])

    @unittest.skipUnless(NODE, "the page's script needs Node")
    def test_block_the_script_drafts_is_what_the_page_shows(self):
        # Also for titles that, written plainly, would read as a remark, a note or a mark.
        self.forget("Gamma")
        self.mb.add_artist(1, "Gamma", album(11, "Zenith", "2001-06-01"), album(12, "Short One", "2003", "EP"),
                           album(13, "Next", "2099-05-01"), album(14, "#1 Record", "1972"),
                           album(15, "Note: To Self", "1975"), album(16, "Finished", "1980"),
                           album(17, "Two\u2028Lines", "1985"))
        self.run_script()
        self.assertIn("Gamma\n  \\#1 Record | 1972\n  \\Note: To Self | 1975\n  Finished | 1980\n  Two Lines | 1985\n",
                      self.album_text())
        page, _ = read_by_the_page(script.ARTISTS_FILE.read_text(encoding="utf-8"), self.album_text())
        gamma = next(a for a in page["artists"] if a["name"] == "Gamma")
        self.assertEqual(shown(gamma), [("#1 Record", "1972", False, ""), ("Note: To Self", "1975", False, ""),
                                        ("Finished", "1980", False, ""), ("Two Lines", "1985", False, ""),
                                        ("Zenith", "2001", False, ""), ("Short One", "2003", True, "EP")])
        self.assertEqual((gamma["note"], gamma["finished"]), ("", False))
        self.assertEqual([(a["t"], a["date"]) for a in gamma["upcoming"]], [("Next", "2099-05-01")])

    def test_script_and_page_read_an_album_file_alike(self):
        lines = Page.ALBUM_TEXT.splitlines()
        blocks = albums.blocks_in(lines)
        page, _ = read_by_the_page("Playlist: P\nAlpha\nBeta\nGamma\nOmega\n", Page.ALBUM_TEXT, today="2100-01-01")
        for artist in page["artists"]:
            with self.subTest(artist=artist["name"]):
                self.assertEqual(albums.albums_in(lines, blocks[script.norm(artist["name"])]),
                                 [(a["t"], a["y"]) for a in artist["albums"]])

    def test_edit_you_save_while_albums_are_looked_up_is_kept(self):
        # A lookup can take minutes. The file is read again right before it is added to.
        self.forget("Gamma")
        self.mb.add_artist(1, "Gamma", album(11, "Zenith", "2001"))
        answer = self.mb.get

        def edited_meanwhile(path, **params):
            self.use_albums(self.album_text().replace("  First Light | 2000\n",
                                                      "  First Light | 2000 | my note\n  Added By Hand | 2005\n"))
            return answer(path, **params)
        self.mb.get = edited_meanwhile
        self.run_script()
        self.assertIn("Alpha\n  First Light | 2000 | my note\n  Added By Hand | 2005\n", self.album_text())
        self.assertIn("Gamma\n  Zenith | 2001\n", self.album_text())

    def test_file_saved_by_notepad_keeps_its_mark_and_its_line_ends(self):
        # Only a line feed ends a line. The odd separator in the note came with pasted text.
        mine = ALBUMS.replace("Gamma\n  Zenith | 2001\n\n", "").replace(
            "  First Light | 2000\n", "  note: seen live\u2028great show\n  First Light | 2000\n")
        albums.ALBUMS_FILE.write_bytes(("\ufeff" + mine.replace("\n", "\r\n")).encode("utf-8"))
        self.mb.add_artist(1, "Gamma", album(11, "Zenith", "2001"))
        self.run_script()
        saved = albums.ALBUMS_FILE.read_bytes().decode("utf-8")
        self.assertTrue(saved.startswith("\ufeffAlpha\r\n  note: seen live\u2028great show\r\n  First Light | 2000\r\n"))
        self.assertIn("\r\nGamma\r\n  Zenith | 2001\r\n", saved)
        self.assertEqual(saved.count("\n"), saved.count("\r\n"))
        self.assertEqual(saved.replace("\r\n", "\n").replace("Gamma\n  Zenith | 2001\n\n", ""), "\ufeff" + mine)

    def test_artist_with_eps_alone_has_them_as_its_albums(self):
        # Marked optional, none of them would count, and the page would show the artist as done.
        self.forget("Delta")
        self.mb.add_artist(1, "Delta", album(11, "One", "2019", "EP"), album(12, "Two", "2021", "EP"))
        self.assertIn("Delta: 0 albums, 2 EPs.", self.run_script())
        self.assertIn("Delta\n  One | 2019 | EP\n  Two | 2021 | EP\n", self.album_text())

    def test_album_sources_file_that_cannot_be_read_is_left_as_it_is(self):
        self.forget("Gamma")
        self.mb.add_artist(1, "Gamma", album(11, "Zenith", "2001"))
        for broken in ('{"Gamma": {"seen": [', '["not", "a", "table"]'):
            with self.subTest(broken=broken):
                albums.SOURCES_FILE.write_text(broken, encoding="utf-8")
                out = self.run_script()
                self.assertIn("album_sources.json is not valid JSON, so no albums were looked up.", out)
                self.assertEqual(albums.SOURCES_FILE.read_text(encoding="utf-8"), broken)
                self.assertEqual(self.mb.calls, [])
                self.assertNotIn("Gamma", self.album_text())


class CheckingReleases(AlbumCase):
    """--check-releases adds the albums MusicBrainz has gained to the blocks that exist."""

    def test_check_adds_what_came_out_since_and_never_what_you_deleted(self):
        ids = self.everyone_on_musicbrainz()
        self.forget("Gamma")
        self.mb.artists[ids["Gamma"]]["albums"].append(album(32, "Nadir", "2003"))
        self.run_script()                                    # drafts Zenith and Nadir
        self.use_albums(self.album_text().replace("  Zenith | 2001\n  Nadir | 2003\n", "  Zenith | 2001 | my favourite\n"))
        self.mb.artists[ids["Gamma"]]["albums"].append(album(33, "Apex", "2020-01-15"))
        self.mb.calls.clear()
        out = self.run_script("--check-releases")
        self.assertIn("Gamma: added Apex (2020-01-15).", out)
        self.assertNotIn('artist:"Gamma"', [params.get("query") for _, params in self.mb.calls])   # known by its ID
        self.assertIn("Gamma\n  Zenith | 2001 | my favourite\n  Apex | 2020\n\nDelta\n", self.album_text())
        settled = self.album_text()
        self.assertIn("No new albums.", self.run_script("--check-releases"))
        self.assertEqual(self.album_text(), settled)

    def test_first_check_of_a_block_you_wrote_adds_only_what_is_not_out_yet(self):
        # What MusicBrainz lists and the block lacks was left out on purpose.
        ids = self.everyone_on_musicbrainz()
        self.mb.artists[ids["Alpha"]]["albums"] += [album(12, "Left Out On Purpose", "2005"),
                                                   album(13, "Coming", "2099-03-01"),
                                                   album(14, "Typed Already", "2099-06-01")]
        self.mb.artists[ids["Beta"]]["albums"].append(album(22, "Comeback", "2099"))
        self.use_albums(ALBUMS.replace("  First Light | 2000\n", "  First Light | 2000\n  Typed Already | 2099\n"))
        self.run_script("--check-releases")
        self.assertIn("Alpha\n  First Light | 2000\n  Typed Already | 2099\n  Coming | 2099-03-01\n\nBeta\n  finished\n"
                      "  Comeback | 2099\n\nGamma\n  Zenith | 2001\n\nDelta\n  Debut | 1999\n", self.album_text())
        self.mb.artists[ids["Alpha"]]["albums"].append(album(15, "Brand New", "2021-02-02"))
        self.run_script("--check-releases")
        self.assertIn("  Coming | 2099-03-01\n  Brand New | 2021\n", self.album_text())
        self.assertNotIn("Left Out On Purpose", self.album_text())

    def test_artist_marked_finished_is_told_apart_by_your_liked_songs(self):
        # Its block names no album, so the albums of the liked songs say which Beta it is.
        self.mb.add_artist(9, "Beta", album(91, "Not Ours", "2099"))
        ids = self.everyone_on_musicbrainz()
        self.mb.artists[ids["Beta"]]["albums"].append(album(22, "Comeback", "2099"))
        self.sp.like(track("b1", "Song", "B", "Beta", album="Old One"))
        self.run_script("--check-releases")
        self.assertIn("Beta\n  finished\n  Comeback | 2099\n", self.album_text())

    def test_album_is_out_from_its_day_and_an_album_of_this_year_is_out(self):
        for day, out in (("2026", True), ("2026-12", True), ("2026-12-30", True), ("2026-12-31", False), ("2027", False)):
            self.assertEqual(not albums.is_future(day, "2026-12-30"), out, day)

    def test_of_several_artists_with_one_name_the_one_whose_albums_the_block_holds_is_checked(self):
        self.mb.add_artist(9, "Gamma", album(91, "Polka Party", "1975"), album(92, "Polka Again", "2099"))
        self.everyone_on_musicbrainz()                       # the other Gamma comes first in a search
        self.mb.artists[mbid(3)]["albums"].append(album(32, "Soon", "2099-01-01"))
        self.run_script("--check-releases")
        self.assertIn("Gamma\n  Zenith | 2001\n  Soon | 2099-01-01\n", self.album_text())
        self.assertNotIn("Polka", self.album_text())

    def test_check_asks_again_about_a_name_that_had_nothing(self):
        self.use_list(ARTISTS + "Newcomer\n")
        self.run_script()                                    # MusicBrainz does not know the name yet
        self.mb.add_artist(5, "Newcomer", album(51, "Hello", "2024"), album(52, "Again", "2025"))
        out = self.run_script("--check-releases")
        self.assertIn("Newcomer: added Hello (2024).", out)
        self.assertTrue(self.album_text().endswith("  Hello | 2024\n  Again | 2025\n"))
        self.assertEqual(self.sources()["Newcomer"]["musicbrainz"], mbid(5))

    def test_check_adds_a_new_album_with_the_title_of_an_older_one(self):
        # A band's second self-titled album. A title you typed yourself is still not added twice.
        ids = self.everyone_on_musicbrainz()
        self.forget("Gamma")
        self.run_script()
        self.use_albums(self.album_text().replace("  Zenith | 2001\n", "  Zenith | 2001\n  Typed By Hand | 2024\n"))
        self.mb.artists[ids["Gamma"]]["albums"] += [album(32, "Zenith", "2020"), album(33, "Typed by hand", "2024")]
        self.run_script("--check-releases")
        self.assertIn("Gamma\n  Zenith | 2001\n  Typed By Hand | 2024\n  Zenith | 2020\n\nDelta\n", self.album_text())

    def test_edit_you_save_during_a_check_is_kept(self):
        ids = self.everyone_on_musicbrainz()
        self.mb.artists[ids["Delta"]]["albums"].append(album(42, "Soon", "2099-01-01"))
        answer = self.mb.get

        def edited_meanwhile(path, **params):
            self.use_albums(self.album_text().replace("  Debut | 1999\n", "  Debut | 1999 | my note\n"))
            return answer(path, **params)
        self.mb.get = edited_meanwhile
        self.run_script("--check-releases")
        self.assertTrue(self.album_text().endswith("Delta\n  Debut | 1999 | my note\n  Soon | 2099-01-01\n"))

    def test_artist_musicbrainz_no_longer_has_under_its_old_id_is_looked_for_again(self):
        ids = self.everyone_on_musicbrainz()
        albums.SOURCES_FILE.write_text(json.dumps({"Gamma": {"musicbrainz": mbid(99), "seen": [mbid(31)]}}),
                                       encoding="utf-8")
        self.mb.artists[ids["Gamma"]]["albums"].append(album(32, "Nadir", "2003"))
        self.assertIn("Gamma: added Nadir (2003).", self.run_script("--check-releases"))
        self.assertEqual(self.sources()["Gamma"]["musicbrainz"], ids["Gamma"])

    def test_plain_run_does_not_check(self):
        ids = self.everyone_on_musicbrainz()
        self.mb.artists[ids["Alpha"]]["albums"].append(album(13, "Coming", "2099-03-01"))
        self.run_script()
        self.assertEqual(self.mb.calls, [])
        self.assertEqual(self.album_text(), ALBUMS)

    def test_check_stopped_by_a_busy_musicbrainz_says_how_to_finish(self):
        self.everyone_on_musicbrainz()
        self.sp.like(track("a1", "Opener", "A", "Alpha"))
        self.mb.answers_left = 0
        out = self.run_script("--check-releases")
        self.assertIn("Not looked up: Alpha, Beta, Gamma, Delta. Run ./run.sh --check-releases again to finish.", out)
        self.assertEqual(self.playlist(), [uri("a1")])


class MusicBrainzClient(unittest.TestCase):
    """The real client, pointed at a server on this computer."""

    def serve(self, *answers):
        """Answer one request with each (status, body) in turn. Returns what was asked."""
        waiting, asked = list(answers), []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append({"path": self.path, "agent": self.headers.get("User-Agent"), "at": time.monotonic()})
                status, body = waiting.pop(0)
                raw = body.encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        api = mock.patch.object(albums, "API", f"http://127.0.0.1:{server.server_port}/ws/2/")
        api.start()
        self.addCleanup(api.stop)
        return asked

    def client(self, pause=0):
        return RealMusicBrainz(pause=pause, waits=(0, 0))

    def test_request_says_who_is_asking_and_wants_json(self):
        asked = self.serve((200, '{"artists": []}'))
        self.assertEqual(self.client().get("artist", query='artist:"AC/DC"', limit=100), {"artists": []})
        self.assertEqual(asked[0]["path"], "/ws/2/artist?query=artist%3A%22AC%2FDC%22&limit=100&fmt=json")
        self.assertEqual(asked[0]["agent"], albums.USER_AGENT)
        self.assertRegex(albums.USER_AGENT, r"^\S+/\S+ \( https://\S+ \)$")          # the form MusicBrainz asks for

    def test_busy_server_is_asked_again(self):
        asked = self.serve((503, "busy"), (503, "busy"), (200, '{"count": 1}'))
        self.assertEqual(self.client().get("artist"), {"count": 1})
        self.assertEqual(len(asked), 3)

    def test_server_that_stays_busy_is_given_up_on(self):
        for case, answers in {"busy": [(503, "busy")] * 3, "rate limit": [(429, "slow down")] * 3,
                              "not json": [(200, "<html>")] * 3}.items():
            with self.subTest(case=case):
                asked = self.serve(*answers)
                with self.assertRaises(albums.Busy):
                    self.client().get("artist")
                self.assertEqual(len(asked), 3)

    def test_server_that_cannot_be_reached_counts_as_busy(self):
        free = socket.socket()
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()                                         # nothing listens there now
        with mock.patch.object(albums, "API", f"http://127.0.0.1:{port}/"):
            with self.assertRaises(albums.Busy):
                self.client().get("artist")

    def test_what_musicbrainz_does_not_have_is_nothing_not_an_error(self):
        asked = self.serve((404, '{"error": "Not Found"}'), (400, '{"error": "Invalid mbid."}'))
        self.assertIsNone(self.client().get("release-group", artist=mbid(1)))
        self.assertIsNone(self.client().get("release-group", artist="not-an-id"))
        self.assertEqual(len(asked), 2)

    def test_requests_are_a_pause_apart(self):
        asked = self.serve((200, "{}"), (200, "{}"))
        client = self.client(pause=0.2)
        client.get("artist")
        client.get("artist")
        self.assertGreaterEqual(asked[1]["at"] - asked[0]["at"], 0.15)


@unittest.skipUnless(GIT, "--publish needs git")
class Publishing(AlbumCase):
    """--publish, with a folder on this computer standing in for GitHub."""

    def setUp(self):
        super().setUp()
        # Git as a fresh install has it: no settings of this machine's user reach the tests.
        quiet = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        quiet.start()
        self.addCleanup(quiet.stop)
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        self.github = Path(elsewhere.name) / "github.git"
        self.other = Path(elsewhere.name) / "other-computer"
        self.git("init", "--bare", str(self.github))
        Path("README.md").write_text("as published\n", encoding="utf-8")
        self.git("init")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.sign(Path("."))
        self.git("add", "docs", "README.md")
        self.git("commit", "-m", "Start")
        self.git("remote", "add", "origin", str(self.github))
        self.git("push", "-u", "origin", "main")
        self.git("symbolic-ref", "HEAD", "refs/heads/main", cwd=self.github)

    def git(self, *args, cwd=None):
        done = subprocess.run([GIT, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def sign(self, folder):
        self.git("config", "user.name", "Test", cwd=folder)
        self.git("config", "user.email", "test@example.invalid", cwd=folder)

    def on_github(self, path):
        return self.git("show", f"main:{path}", cwd=self.github)

    def published_from_another_computer(self, change):
        """Another computer changes docs/artists.txt with change(text) and publishes it."""
        if not self.other.exists():
            self.git("clone", str(self.github), str(self.other))
            self.sign(self.other)
        self.git("pull", cwd=self.other)
        theirs = self.other / "docs" / "artists.txt"
        theirs.write_text(change(theirs.read_text(encoding="utf-8")), encoding="utf-8")
        self.git("commit", "-am", "From the other computer", cwd=self.other)
        self.git("push", cwd=self.other)

    def test_publish_sends_the_lists_and_only_the_lists(self):
        Path("README.md").write_text("changed here, not for publishing\n", encoding="utf-8")
        Path("notes.txt").write_text("set aside for a commit of my own\n", encoding="utf-8")
        self.git("add", "notes.txt")
        self.use_list(ARTISTS + "Omega\n")
        self.mb.add_artist(1, "Omega", album(11, "Last", "2010"))
        self.sp.like(track("a1", "Opener", "A", "Alpha"))
        out = self.run_script("--publish")
        self.assertIn("Published.", out)
        self.assertTrue(self.on_github("docs/artists.txt").endswith("Omega\n"))
        self.assertIn("Omega\n  Last | 2010\n", self.on_github("docs/albums.txt"))
        self.assertEqual(sorted(self.git("ls-tree", "-r", "--name-only", "main", cwd=self.github).split()),
                         ["README.md", "album_sources.json", "artist_ids.json", "docs/albums.txt", "docs/artists.txt"])
        self.assertEqual(self.on_github("README.md"), "as published\n")
        self.assertEqual(Path("README.md").read_text(encoding="utf-8"), "changed here, not for publishing\n")
        self.assertEqual(self.playlist(), [uri("a1")])

    def test_publish_with_nothing_new_says_so_and_sends_nothing(self):
        self.sp.like(track("a1", "Opener", "A", "Alpha"))
        self.assertIn("Published.", self.run_script("--publish"))                    # the artist ID it learned
        before = self.git("rev-parse", "main", cwd=self.github)
        self.assertIn("Nothing new to publish", self.run_script("--publish"))
        self.assertEqual(self.git("rev-parse", "main", cwd=self.github), before)

    def test_publish_starts_from_what_another_computer_published(self):
        self.published_from_another_computer(lambda text: text + "Omega\n")
        self.use_list(ARTISTS.replace(f"Playlist: {PLAYLIST}\n", f"Playlist: {PLAYLIST}\nDescription: Mine.\n"))
        self.mb.add_artist(1, "Omega", album(11, "Last", "2010"))
        self.sp.like(track("o1", "Finale", "O", "Omega"))
        out = self.run_script("--publish")
        self.assertIn("Artists: 5 from", out)
        self.assertEqual(self.playlist(), [uri("o1")])                  # the other computer's artist is in the playlist
        published = self.on_github("docs/artists.txt")
        self.assertIn("Description: Mine.\n", published)
        self.assertTrue(published.endswith("Omega\n"))
        self.assertIn("Omega\n  Last | 2010\n", self.on_github("docs/albums.txt"))

    def test_lists_changed_in_the_same_place_on_two_computers_stop_the_run_untouched(self):
        self.published_from_another_computer(lambda text: text.replace("Delta", "Delta Two"))
        self.use_list(ARTISTS.replace("Delta", "Delta One"))
        with self.assertRaises(SystemExit) as stop:
            self.run_script("--publish")
        self.assertIn("in the same place", str(stop.exception))
        self.assertEqual(self.sp.calls, [])
        self.assertIn("Delta One\n", script.ARTISTS_FILE.read_text(encoding="utf-8"))     # this computer's edit is kept
        self.assertIn("Delta Two\n", self.on_github("docs/artists.txt"))
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), "")   # no half-done merge left

    def test_folder_that_is_not_a_copy_from_github_is_told_so_before_anything_runs(self):
        shutil.rmtree(".git")
        with self.assertRaises(SystemExit) as stop:
            self.run_script("--publish")
        self.assertIn("not a Git copy", str(stop.exception))
        self.assertEqual(self.sp.calls, [])

    def test_folder_inside_another_repository_is_not_published_from(self):
        # A copy unpacked from a ZIP into a folder that some other repository holds.
        inner = Path("unpacked")
        shutil.copytree("docs", inner / "docs")
        before = self.git("rev-parse", "HEAD")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(inner)
        with self.assertRaises(SystemExit) as stop:
            self.run_script("--publish")
        self.assertIn("not a Git copy", str(stop.exception))
        self.assertEqual(self.sp.calls, [])
        self.assertEqual(self.git("rev-parse", "HEAD"), before)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), "")

    def test_unsaved_work_that_cannot_be_put_back_stops_the_publish(self):
        self.git("clone", str(self.github), str(self.other))
        self.sign(self.other)
        (self.other / "README.md").write_text("changed on the other computer\n", encoding="utf-8")
        self.git("commit", "-am", "From the other computer", cwd=self.other)
        self.git("push", cwd=self.other)
        Path("README.md").write_text("changed here and not saved\n", encoding="utf-8")
        with self.assertRaises(SystemExit) as stop:
            self.run_script("--publish")
        self.assertIn("your unsaved changes to README.md could not be put back", str(stop.exception))
        self.assertEqual(self.sp.calls, [])

    def test_git_that_cannot_save_the_lists_says_so(self):
        self.use_list(ARTISTS.replace("Delta", "Delta One"))
        Path(".git", "index.lock").touch()                   # as another git program at work would
        with self.assertRaises(SystemExit) as stop:
            self.run_script("--publish")
        self.assertIn("git could not save the lists", str(stop.exception))
        self.assertNotIn("Delta One", self.on_github("docs/artists.txt"))

    def test_branch_that_follows_none_on_github_is_told_so_before_anything_runs(self):
        self.git("checkout", "-b", "experiment")
        with self.assertRaises(SystemExit) as stop:
            self.run_script("--publish")
        self.assertIn("follows none", str(stop.exception))
        self.assertEqual(self.sp.calls, [])

    def test_list_file_deleted_on_this_computer_is_deleted_on_github_too(self):
        # Starting a new list moves the old list's saved ticks away. They must not stay published.
        script.PROGRESS_FILE.write_text('{"done": {"alpha:first-light-2000": true}}\n', encoding="utf-8")
        self.sp.like(track("a1", "Opener", "A", "Alpha"))
        self.run_script("--publish")
        self.assertIn("alpha:first-light-2000", self.on_github("docs/progress.json"))
        script.PROGRESS_FILE.unlink()
        self.assertIn("Published.", self.run_script("--publish"))
        self.assertNotIn("docs/progress.json", self.git("ls-tree", "-r", "--name-only", "main", cwd=self.github))
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), "")

    def test_push_that_is_refused_keeps_the_lists_on_this_computer_and_says_so(self):
        self.git("remote", "set-url", "--push", "origin", str(self.github.with_name("nowhere.git")))
        self.use_list(ARTISTS.replace("Delta", "Delta One"))
        self.sp.like(track("a1", "Opener", "A", "Alpha"))
        with self.assertRaises(SystemExit) as stop:
            self.run_script("--publish")
        self.assertIn("saved on this computer but could not be sent to GitHub", str(stop.exception))
        self.assertEqual(self.playlist(), [uri("a1")])
        self.assertIn("Delta One\n", self.git("show", "HEAD:docs/artists.txt"))
        self.assertNotIn("Delta One", self.on_github("docs/artists.txt"))


class Preview(ScriptCase):
    """--preview serves the page's folder to this computer only."""

    def setUp(self):
        super().setUp()
        shutil.copy(PAGE, "docs/index.html")

    def test_page_and_the_lists_it_reads_are_served(self):
        server = script.page_server()
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.assertEqual(server.server_address[0], "127.0.0.1")
        at = f"http://127.0.0.1:{server.server_address[1]}/"
        self.assertIn("<title>", requests.get(at, timeout=10).text)
        self.assertEqual(requests.get(at + "artists.txt", timeout=10).content.decode("utf-8"), ARTISTS)
        self.assertEqual(requests.get(at + "albums.txt", timeout=10).content.decode("utf-8"), ALBUMS)

    def test_usual_port_in_use_falls_back_to_a_free_one(self):
        taken = socket.socket()
        self.addCleanup(taken.close)
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        with mock.patch.object(script, "PREVIEW_PORT", taken.getsockname()[1]):
            server = script.page_server()
        self.addCleanup(server.server_close)
        self.assertNotEqual(server.server_address[1], taken.getsockname()[1])
        self.assertEqual(server.server_address[0], "127.0.0.1")      # still for this computer alone

    def test_preview_opens_the_browser_and_touches_neither_spotify_nor_the_lists(self):
        script.ARTISTS_FILE.unlink()                         # not needed for a look at the page
        opened = []
        stop = mock.patch.object(script.http.server.ThreadingHTTPServer, "serve_forever", side_effect=KeyboardInterrupt)
        browser = mock.patch.object(script.webbrowser, "open", opened.append)
        with stop, browser:
            out = self.run_script("--preview")               # Ctrl-C ends it without an error
        self.assertRegex(opened[0], r"^http://127\.0\.0\.1:\d+/$")
        self.assertIn(opened[0], out)
        self.assertEqual(self.sp.calls, [])
        self.assertEqual(self.mb.calls, [])

    def test_preview_without_a_page_says_so(self):
        Path("docs/index.html").unlink()
        with self.assertRaises(SystemExit) as stop:
            self.run_script("--preview")
        self.assertIn("docs/index.html not found", str(stop.exception))


@unittest.skipUnless(NODE, "the page's script needs Node")
class Page(unittest.TestCase):
    """docs/index.html holds no artists or albums. It reads the two text files, and must
    read them the way the script does."""

    ALBUM_TEXT = """# a remark above the blocks
ALPHA
  note: Start here.
  sample first
  First Light (EP) | 2000 | optional | Debut EP
  Second | 2001 | Has "the hit" | and more
  # a remark inside a block
  Third | 2099-03-01
\tTabbed | 2002
  No Year | optional

Beta
  finished

beta
  From A Second Block | 1990

Gamma
  Finished
  Comeback | 2020

Omega
  Not Listed | 1980
"""

    def test_page_and_script_read_the_same_artists_from_a_list(self):
        link = f"https://musicbrainz.org/artist/{mbid(7)}"
        text = ("\ufeff playlist :  Road Trip \nPAGE TITLE: My Queue\nPage note: Checked in June.\n# One\nMgła\nmgla\n"
                f"## A Group\nSimon & Garfunkel   {link}\n\n# Two\n!!!\nÆon Flux\næON FLUX\nOdd\u2028Name\n#\nLast\n"
                ).replace("\n", "\r\n")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "artists.txt"
            path.write_bytes(text.encode("utf-8"))
            settings, names, links = script.load_artist_list(path)
        page, _ = read_by_the_page(text, "")
        self.assertEqual([a["name"] for a in page["artists"]], names)
        self.assertEqual(names, ["Mgła", "Simon & Garfunkel", "!!!", "Æon Flux", "Odd\u2028Name", "Last"])
        self.assertEqual(links, {"Simon & Garfunkel": mbid(7)})
        self.assertEqual(page["settings"], settings)
        self.assertEqual(settings, {"playlist": "Road Trip", "page title": "My Queue", "page note": "Checked in June."})
        self.assertEqual([(s["title"], [(g["name"], g["artists"]) for g in s["groups"]]) for s in page["sections"]],
                         [("One", [("", ["Mgła"]), ("A Group", ["Simon & Garfunkel"])]),
                          ("Two", [("", ["!!!", "Æon Flux", "Odd\u2028Name"])]), ("", [("", ["Last"])])])

    def test_page_and_script_read_the_shipped_list_alike(self):
        shipped = ROOT / "docs" / "artists.txt"
        page, _ = read_by_the_page(shipped.read_text(encoding="utf-8"), "")
        self.assertEqual([a["name"] for a in page["artists"]], script.load_artist_list(shipped)[1])

    def test_each_artist_is_shown_with_its_block(self):
        page, _ = read_by_the_page("Playlist: P\nAlpha\nBeta\nGamma\nDelta\n", self.ALBUM_TEXT)
        alpha, beta, gamma, delta = page["artists"]              # Omega has a block but is not listed
        self.assertEqual((alpha["listed"], alpha["note"], alpha["sample"], alpha["finished"]),
                         (True, "Start here.", True, False))
        self.assertEqual(shown(alpha), [("First Light (EP)", "2000", True, "Debut EP"),
                                        ("Second", "2001", False, 'Has "the hit" | and more'),
                                        ("Tabbed", "2002", False, ""), ("No Year", "", True, "")])
        self.assertEqual([a["t"] for a in alpha["req"]], ["Second", "Tabbed"])
        self.assertEqual([(a["t"], a["date"]) for a in alpha["upcoming"]], [("Third", "2099-03-01")])
        self.assertEqual((beta["finished"], shown(beta)), (True, []))        # a second block of a name is not read
        self.assertEqual((gamma["finished"], shown(gamma)), (True, [("Comeback", "2020", False, "")]))
        self.assertEqual((delta["listed"], shown(delta)), (False, []))       # no block yet
        # A file saved by Notepad starts with an invisible mark and ends its lines its own way.
        page, _ = read_by_the_page("Playlist: P\nAlpha\n", "\ufeffAlpha\r\n  One | 2001\r\n")
        self.assertEqual(shown(page["artists"][0]), [("One", "2001", False, "")])

    def test_album_is_on_the_calendar_until_the_day_it_is_out(self):
        for today, waiting in (("2099-02-28", ["Third"]), ("2099-03-01", []), ("2100-01-01", [])):
            with self.subTest(today=today):
                page, _ = read_by_the_page("Playlist: P\nAlpha\n", self.ALBUM_TEXT, today=today)
                self.assertEqual([a["t"] for a in page["artists"][0]["upcoming"]], waiting)
        self.assertIn(("Third", "2099", False, ""), shown(page["artists"][0]))

    def test_ticks_are_kept_under_artist_title_and_year(self):
        # The key a tick is saved under must never change, or the ticks made so far are
        # lost. That includes its oddities: an accent has always become a dash.
        page, _ = read_by_the_page("Playlist: P\nMötley Crüe\n", "Motley Crue\n  Dr. Feelgood | 1989\n  Demo\n")
        self.assertEqual([a["key"] for a in page["artists"][0]["albums"]],
                         ["mo-tley-cru-e:dr-feelgood-1989", "mo-tley-cru-e:demo-x"])
        # An album and its EP of the same name and year must not share a tick.
        page, _ = read_by_the_page("Playlist: P\nAlpha\n", "Alpha\n  Same | 2003\n  Same | 2003 | optional | EP\n")
        self.assertEqual([a["key"] for a in page["artists"][0]["albums"]], ["alpha:same-2003", "alpha:same-2003-2"])
        # Names in other scripts and names of symbols alone get keys of their own, too.
        page, _ = read_by_the_page("Playlist: P\nКино\nАлиса\n!!!\n???\n",
                                   "Кино\n  Ночь | 1986\n\nАлиса\n  Ночь | 1986\n\n!!!\n  One | 2001\n\n???\n  One | 2001\n")
        self.assertEqual([a["albums"][0]["key"] for a in page["artists"]],
                         ["кино:ночь-1986", "алиса:ночь-1986", "21-21-21:one-2001", "3f-3f-3f:one-2001"])

    def test_keys_of_the_shipped_lists_are_the_ones_the_saved_ticks_were_made_under(self):
        docs = ROOT / "docs"
        page, _ = read_by_the_page((docs / "artists.txt").read_text(encoding="utf-8"),
                                   (docs / "albums.txt").read_text(encoding="utf-8"))
        keys = {a["key"] for artist in page["artists"] for a in artist["albums"]}
        ticked = set(json.loads((docs / "progress.json").read_text(encoding="utf-8"))["done"])
        self.assertLessEqual(len(ticked - keys), 1, sorted(ticked - keys))     # one tick was stale on the old page too

    def test_tick_follows_an_album_whose_year_was_corrected(self):
        album_text = "Alpha\n  First | 2000\n  Second | 2001\n  Twice | 1990\n  Twice | 2010\n"
        ticks = {"alpha:first-2000": True, "alpha:second-x": True, "alpha:twice-2000": True,
                 "alpha:no-longer-listed-1999": True}
        _, after = read_by_the_page("Playlist: P\nAlpha\n", album_text, ticks=ticks)
        self.assertEqual(after, {"alpha:first-2000": True,                   # fits as it is
                                 "alpha:second-2001": True,                  # the one album with that title
                                 "alpha:twice-2000": True,                   # two albums it could be: left alone
                                 "alpha:no-longer-listed-1999": True})

    def test_tick_follows_an_artist_or_a_title_that_was_respelled(self):
        # Ticked as "Motley Crue", "Dr Feelgood"; the accents and the full stop came later.
        _, after = read_by_the_page("Playlist: P\nMötley Crüe\n", "Mötley Crüe\n  Dr. Feelgood | 1989\n",
                                    ticks={"motley-crue:dr-feelgood-1989": True})
        self.assertEqual(after, {"mo-tley-cru-e:dr-feelgood-1989": True})

    FILES = {"artists.txt": "Playlist: P\nAlpha\n", "albums.txt": "Alpha\n  First | 2000\n  Second | 2001\n"}

    def test_browser_without_ticks_starts_from_the_saved_copy(self):
        saved = dict(self.FILES, **{"progress.json": json.dumps({"done": {"alpha:first-2000": True}})})
        visited = opened_in_a_browser(self.FILES)                                # before a saved copy was published
        self.assertEqual(visited["ticked"], 0)
        self.assertEqual(opened_in_a_browser(saved, storage=visited["storage"])["ticked"], 1)
        mine = opened_in_a_browser(self.FILES, ticks=["alpha:second-2001"])      # a browser with ticks keeps its own
        again = opened_in_a_browser(saved, storage=mine["storage"])
        self.assertEqual((again["ticked"], json.loads(again["storage"]["album-progress:/copy/"])),
                         (1, {"alpha:second-2001": True}))

    def test_ticks_are_the_same_at_the_address_with_and_without_index_html(self):
        ticked = opened_in_a_browser(self.FILES, ticks=["alpha:first-2000"])
        self.assertEqual(opened_in_a_browser(self.FILES, storage=ticked["storage"], pathname="/copy/index.html")["ticked"], 1)

    def test_text_from_the_lists_is_shown_as_text_never_as_markup(self):
        sharp = '<img src=x onerror="alert(1)">'
        shown_page = opened_in_a_browser({
            "artists.txt": f"Playlist: {sharp}\nPage note: {sharp}\n# {sharp}\n## {sharp}\n{sharp}\nPending {sharp}\n",
            "albums.txt": f"{sharp}\n  note: {sharp}\n  {sharp} | 2001 | {sharp}\n  Later {sharp} | 2099-13-40\n"})
        self.assertIn("&lt;img", shown_page["main"])
        for part in ("main", "calendar"):
            self.assertNotIn("<img", shown_page[part])
            self.assertNotIn('onerror="alert', shown_page[part])
        self.assertIn("out in 2099", shown_page["calendar"])                     # a month that is no month


if __name__ == "__main__":
    unittest.main()
