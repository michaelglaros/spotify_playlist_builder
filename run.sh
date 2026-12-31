#!/usr/bin/env bash
# Build or refresh a Spotify playlist of your Liked Songs by the artists in docs/artists.txt,
# and keep the album checklist page (docs/index.html) supplied with their albums.
#
# First run: asks for your Spotify app Client ID and Secret once and saves them
# to .env in this folder (readable only by you), asks whether to start your own
# artist list, sets up a Python virtual environment and installs the pinned
# dependencies from requirements.txt. Later runs just use the saved values.
# Starting a list of your own never deletes the list that was there: its files
# are moved to a list-backup-<date> folder.
#
# Usage:
#   ./run.sh               build/refresh the playlist, add the albums of new artists
#   ./run.sh --publish     the same, and send the lists to GitHub to update the page there
#   ./run.sh --preview     open the album page on this computer
#   ./run.sh --dry-run     list matched songs without changing anything
#   ./run.sh --verify      compare the playlist with your likes
#   ./run.sh --check-releases   also look for albums that came out since
#   ./run.sh --full        ignore the local cache and start from Spotify
#   ./run.sh --public      make a newly created playlist public
#   ./run.sh --reset       re-enter your Spotify credentials (must come first)
set -euo pipefail
cd "$(dirname "$0")"

ENV_FILE=".env"
ARTISTS_FILE="docs/artists.txt"
REDIRECT_URI="http://127.0.0.1:8888/callback"

# The credentials are saved once every first-run question has been answered, so a copy
# without them has not been set up yet. Checked before --reset removes them.
first_run=""
if [[ ! -f "$ENV_FILE" ]]; then
  first_run=1
fi

# --reset asks for the credentials again. The saved ones go only once the new ones are
# typed, so a reset that is stopped at the question leaves everything as it was.
reset=""
if [[ "${1:-}" == "--reset" ]]; then
  reset=1
  shift
fi

# Checked before anything is asked: a Python that is too old can't run the script.
if [[ ! -f .venv/bin/activate ]]; then
  if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    echo "This needs Python 3.9 or newer, run as python3. Check yours with: python3 --version" >&2
    exit 1
  fi
fi

ask_credentials=""
if [[ ! -f "$ENV_FILE" || -n "$reset" ]]; then
  ask_credentials=1
  if [[ -n "$reset" ]]; then
    echo "Enter your app's credentials again. They are at https://developer.spotify.com/dashboard"
  else
    echo "First-time setup. Get these from your app at https://developer.spotify.com/dashboard"
  fi
  read -r -p "Spotify Client ID: " client_id
  read -r -s -p "Spotify Client Secret (hidden): " client_secret
  echo
fi

# Files that belong to one artist list: the list, its albums and the ticks saved for
# them, the artist IDs learned for it, and what this computer remembers about its playlist.
LIST_FILES=("$ARTISTS_FILE" docs/albums.txt docs/progress.json artist_ids.json album_sources.json
            .playlist_state.json)

# Start an artist list of your own: a named, empty list. Nothing of the list that was
# there before is deleted or carried over. Its files move to a backup folder, so the
# new list gets a playlist of its own and the old playlist stays as it is.
new_list() {
  local name="" backup="" file
  while [[ -z "${name//[[:space:]]/}" ]]; do
    read -r -p "Name for your playlist: " name \
      || { echo; echo "Setup stopped: the playlist needs a name. Run ./run.sh again." >&2; exit 1; }
  done
  for file in "${LIST_FILES[@]}"; do
    if [[ -f "$file" ]]; then
      if [[ -z "$backup" ]]; then
        backup="list-backup-$(date +%Y%m%d-%H%M%S)"
      fi
      mkdir -p "$backup/$(dirname "$file")"
      mv "$file" "$backup/$file"
    fi
  done
  if [[ -n "$backup" ]]; then
    echo "The list that was here is kept in $backup/."
  fi
  mkdir -p "$(dirname "$ARTISTS_FILE")"
  # The name and nothing else. Instructions do not go in the file: the album page shows
  # every line that starts with # as a heading.
  printf 'Playlist: %s\n\n' "$name" > "$ARTISTS_FILE"
  printf '{}\n' > artist_ids.json
  echo "Created $ARTISTS_FILE for the playlist \"$name\"."
  fresh_list=1
}

# A copy of this project comes with its author's artist list. On the first run in a
# copy, ask whether to keep that list or start your own. Later runs never ask: by then
# the list may be the person's own.
fresh_list=""
if [[ ! -f "$ARTISTS_FILE" ]]; then
  new_list
elif [[ -n "$first_run" ]]; then
  # The name on the "Playlist:" line. A file saved by Windows Notepad starts with a mark
  # (three bytes) and ends its lines with a carriage return; neither is part of the name.
  included=$(LC_ALL=C sed $'1s/^\xef\xbb\xbf//' "$ARTISTS_FILE" \
    | grep -i -m 1 '^[[:space:]]*playlist[[:space:]]*:' \
    | sed 's/^[^:]*:[[:space:]]*//' | tr -d '\r' || true)
  if [[ -n "$included" ]]; then
    echo "This copy comes with a ready-made artist list for the playlist \"$included\"."
  else
    echo "This copy comes with a ready-made artist list."
  fi
  echo "  1) Start my own list"
  echo "  2) Keep that list"
  choice=""
  while [[ "$choice" != "1" && "$choice" != "2" ]]; do
    read -r -p "Type 1 or 2: " choice \
      || { echo; echo "Setup stopped: no list was chosen. Run ./run.sh again." >&2; exit 1; }
  done
  if [[ "$choice" == "1" ]]; then
    new_list
  fi
fi

# Saved last among the questions: a setup that stopped at one of them starts over.
if [[ -n "$ask_credentials" ]]; then
  ( umask 077
    printf 'SPOTIPY_CLIENT_ID=%q\nSPOTIPY_CLIENT_SECRET=%q\nSPOTIPY_REDIRECT_URI=%q\n' \
      "$client_id" "$client_secret" "$REDIRECT_URI" > "$ENV_FILE" )
  chmod 600 "$ENV_FILE"
  rm -f .cache                # a saved login belongs to the credentials it was made with
  echo "Saved credentials to $ENV_FILE (only your user can read it)."
fi

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

# Build the virtual environment on first use. One that an interrupted first run left
# unfinished has no activate script yet, so it is built again from scratch.
if [[ ! -f .venv/bin/activate ]]; then
  echo "Creating Python virtual environment..."
  python3 -m venv --clear .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
# Install the pinned dependencies on first use, and again whenever requirements.txt changes.
if [[ requirements.txt -nt .venv/.installed ]]; then
  pip install --quiet -r requirements.txt
  touch .venv/.installed
fi

if [[ -n "$fresh_list" ]]; then
  echo "Setup is done. Add your artists to $ARTISTS_FILE, one per line, in the order you want them in the playlist, then run: ./run.sh --dry-run"
  exit 0
fi

exec python playlist_builder.py "$@"
