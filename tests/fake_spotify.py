"""A stand-in for the parts of the Spotify Web API the script uses. It keeps its data
in plain Python objects inside the test process.

It follows Spotify's documented behaviour: Liked Songs come back newest first, at most
50 per page, each with the time it was liked; a playlist write takes at most 100 songs;
every playlist edit, a rename included, changes the playlist's snapshot ID; and deleting a playlist only
removes it from the library, so it can still be reached by its ID.
"""

import itertools
from datetime import datetime, timedelta, timezone

import spotipy

USER = "me"


def track(tid, title, artist="A1", artist_name="Alpha", album="Album", date="2000-01-01",
          album_type="album", disc=1, number=1, ms=200_000):
    """A track as the Liked Songs endpoint returns it (only the fields that matter here)."""
    return {
        "id": tid, "uri": f"spotify:track:{tid}", "name": title, "is_local": False,
        "artists": [{"id": artist, "name": artist_name}],
        "album": {"name": album, "release_date": date, "album_type": album_type},
        "disc_number": disc, "track_number": number, "duration_ms": ms,
    }


class FakeSpotify:
    def __init__(self):
        self.liked = []        # saved items, newest first
        self.playlists = {}    # id -> {"name", "owner", "public", "uris", "snapshot_id", "in_library"}
        self.calls = []        # (method, path) of every request, in order
        self.fail_next = {}    # method -> error to raise on the next request of that kind
        self.refuses = set()   # song URIs Spotify silently leaves out of a playlist
        self._tick = itertools.count(1)

    # ----- what a person does in the Spotify app -----

    def like(self, *tracks, at=None):
        """Like tracks one after another (or all at the time `at`). Liking a song that is
        already liked moves it to the top with a new time, as Spotify does. A track of
        None stands for a saved item whose track Spotify no longer returns."""
        for t in tracks:
            if t:
                self.unlike(t["id"])
            stamp = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=next(self._tick))
            self.liked.insert(0, {"added_at": at or stamp.strftime("%Y-%m-%dT%H:%M:%SZ"), "track": t})

    def unlike(self, tid):
        self.liked = [i for i in self.liked if (i["track"] or {}).get("id") != tid]

    def add_playlist(self, name, uris=(), owner=USER, public=False):
        """A playlist that is already in the user's library; returns its ID."""
        pid = f"playlist{len(self.playlists) + 1}"
        self.playlists[pid] = {"name": name, "owner": owner, "public": public,
                               "uris": list(uris), "in_library": True}
        self._touch(self.playlists[pid])
        return pid

    def edit_playlist(self, pid, uris):
        self.playlists[pid]["uris"] = list(uris)
        self._touch(self.playlists[pid])

    def delete_playlist(self, pid):
        self.playlists[pid]["in_library"] = False

    def library(self):
        """Playlists the user can see in the app."""
        return {pid: p for pid, p in self.playlists.items() if p["in_library"]}

    @property
    def writes(self):
        return [c for c in self.calls if c[0] != "GET"]

    # ----- the client methods the script calls -----

    def current_user(self):
        self.calls.append(("GET", "me"))
        return {"id": USER}

    def current_user_saved_tracks(self, limit=20, offset=0):
        assert limit <= 50, "Spotify returns at most 50 saved tracks per request"
        self.calls.append(("GET", "me/tracks"))
        return self._page(self.liked, limit, offset)

    def current_user_playlists(self, limit=50, offset=0):
        self.calls.append(("GET", "me/playlists"))
        mine = [{"id": pid, "name": p["name"], "owner": {"id": p["owner"]}} for pid, p in self.library().items()]
        return self._page(mine, limit, offset)

    def playlist(self, playlist_id, fields=None):
        self.calls.append(("GET", f"playlists/{playlist_id}"))
        assert fields == "snapshot_id", "the script only ever needs the snapshot ID"
        return {"snapshot_id": self._existing(playlist_id)["snapshot_id"]}

    def playlist_items(self, playlist_id, limit=100, offset=0, additional_types=("track", "episode")):
        self.calls.append(("GET", f"playlists/{playlist_id}/items"))
        assert limit <= 100, "Spotify returns at most 100 playlist items per request"
        return self._page([{"item": {"uri": u}} for u in self._existing(playlist_id)["uris"]], limit, offset)

    def playlist_replace_items(self, playlist_id, items):
        self._request("PUT", f"playlists/{playlist_id}/items")
        assert len(items) <= 100, "Spotify accepts at most 100 songs per request"
        pl = self.playlists[playlist_id]
        pl["uris"] = [u for u in items if u not in self.refuses]
        return self._touch(pl)

    def playlist_add_items(self, playlist_id, items):
        self._request("POST", f"playlists/{playlist_id}/items")
        assert len(items) <= 100, "Spotify accepts at most 100 songs per request"
        pl = self.playlists[playlist_id]
        pl["uris"] += [u for u in items if u not in self.refuses]
        return self._touch(pl)

    def current_user_playlist_create(self, name, public=True, description=""):
        self._request("POST", "me/playlists")
        pid = self.add_playlist(name, public=public)
        self.playlists[pid]["description"] = description
        return {"id": pid}

    def playlist_change_details(self, playlist_id, name=None):
        self._request("PUT", f"playlists/{playlist_id}")
        pl = self._existing(playlist_id)
        pl["name"] = name
        self._touch(pl)                    # a rename changes the snapshot, like any other edit

    # ----- helpers -----

    def _existing(self, pid):
        if pid not in self.playlists:
            raise spotipy.SpotifyException(404, -1, "Not found")
        return self.playlists[pid]

    def _request(self, method, path):
        self.calls.append((method, path))
        if method in self.fail_next:
            raise self.fail_next.pop(method)

    def _touch(self, pl):
        pl["snapshot_id"] = f"snapshot{next(self._tick)}"
        return {"snapshot_id": pl["snapshot_id"]}

    @staticmethod
    def _page(rows, limit, offset):
        return {"total": len(rows), "items": rows[offset:offset + limit],
                "next": "more" if offset + limit < len(rows) else None}
