"""A stand-in for the MusicBrainz API, as far as albums.py uses it. It keeps its artists
in plain Python objects inside the test process.

It follows what the real service was seen to do: looking a Spotify artist page up gives
the artists that link to it, or nothing; a search for a name in quotes gives every artist
whose name contains those words, best match first; a search with ~ after a word also
finds names spelled a little differently; and an artist's albums come at most 100 to a
page, each with a first release date that may be a day, a month, a year or empty.
"""

import difflib
import re

import albums


def mbid(n):
    """An ID in the shape MusicBrainz uses."""
    return f"00000000-0000-4000-8000-{n:012d}"


def album(number, title, day, kind="Album", also=()):
    """An album as MusicBrainz lists it. `also` holds its secondary types, e.g. ["Live"]."""
    return {"id": mbid(number), "title": title, "first-release-date": day,
            "primary-type": kind, "secondary-types": list(also)}


class FakeMusicBrainz:
    def __init__(self):
        self.artists = {}          # id -> {"name", "disambiguation", "spotify", "albums"}
        self.calls = []            # (path, params) of every request, in order
        self.answers_left = None   # set to a number: busy once that many requests were answered

    def add_artist(self, number, name, *its_albums, spotify=(), about=""):
        self.artists[mbid(number)] = {"name": name, "disambiguation": about, "spotify": set(spotify),
                                      "albums": list(its_albums)}
        return mbid(number)

    def get(self, path, **params):
        if self.answers_left is not None:
            if self.answers_left == 0:
                raise albums.Busy()
            self.answers_left -= 1
        self.calls.append((path, params))
        return getattr(self, "_" + path.replace("-", "_"))(**params)

    def _summary(self, artist_id):
        a = self.artists[artist_id]
        return {"id": artist_id, "name": a["name"], "disambiguation": a["disambiguation"]}

    def _url(self, resource, inc):
        assert inc == "artist-rels"
        spotify_id = resource.rsplit("/", 1)[1]
        linked = [i for i, a in self.artists.items() if spotify_id in a["spotify"]]
        return {"relations": [{"artist": self._summary(i)} for i in linked]} if linked else None

    def _artist(self, query, limit):
        phrase = re.fullmatch(r'artist:"(.*)"', query)
        if phrase:
            wanted = phrase.group(1).replace('\\"', '"').replace("\\\\", "\\").lower()
            hits = [i for i, a in self.artists.items() if wanted in a["name"].lower()]
            hits.sort(key=lambda i: self.artists[i]["name"].lower() != wanted)     # exact names first
        else:
            words = re.findall(r"artist:(\w+)~", query)
            assert words and query == " AND ".join(f"artist:{w}~" for w in words), query
            hits = [i for i, a in self.artists.items()
                    if all(difflib.get_close_matches(w.lower(), a["name"].lower().split(), 1, 0.7) for w in words)]
            hits.sort(key=lambda i: -difflib.SequenceMatcher(None, self.artists[i]["name"].lower(),
                                                             " ".join(words).lower()).ratio())
        return {"count": len(hits), "artists": [self._summary(i) for i in hits[:limit]]}

    def _release_group(self, artist, type, limit, offset, **more):
        assert type == "album|ep" and more == {"release-group-status": "website-default"}
        if artist not in self.artists:
            return None
        listed = [g for g in self.artists[artist]["albums"] if g["primary-type"] in ("Album", "EP")]
        return {"release-group-count": len(listed), "release-group-offset": offset,
                "release-groups": listed[offset:offset + limit]}
