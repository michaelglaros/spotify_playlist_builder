"""What playlist_builder.py and albums.py share: comparing names, and reading and writing
files in a way that an interrupted run never leaves half a file behind."""

import json
import sys
import unicodedata
from pathlib import Path


def norm(name: str) -> str:
    """Lowercase, strip accents and punctuation so 'Mgła' == 'Mgla'. A name made only
    of symbols, such as '!!!', is kept as written, so that it still differs from '?'."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower().replace("ł", "l").replace("ø", "o").replace("æ", "ae").replace("&", "and")
    return "".join(c for c in s if c.isalnum()) or s.strip()


def load_json(path: Path, default, strict=False):
    """Read a JSON file; a missing file gives the default. So does a file that can't be
    parsed, unless strict: a file edited by hand must stop the run, not be replaced."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except ValueError as e:
        if strict:
            sys.exit(f"{path} is not valid JSON ({e}). Fix the file, or delete it to start over. "
                     f"Nothing was changed.")
        return default


def save_text(path: Path, text: str):
    """Write through a temporary file, so an interrupted run never leaves half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def save_json(path: Path, data, sort=False):
    if sort:
        data = dict(sorted(data.items()))
    save_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
