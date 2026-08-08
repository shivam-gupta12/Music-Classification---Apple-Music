#!/usr/bin/env python3
"""
Split an Apple Music playlist into two playlists by song language.

Runs on macOS only (uses the Music app via AppleScript).
Requires: pip install anthropic
Set your API key:  export ANTHROPIC_API_KEY=sk-ant-...

Usage:  python3 split_favorites_by_language.py
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import anthropic

# ── Config ──────────────────────────────────────────────────────────
SOURCE_PLAYLIST = "Favourite Songs"          # your source playlist name
LANG_A = "Hindi"                             # change to any language
LANG_B = "English"
PLAYLIST_A = f"Favs – {LANG_A}"
PLAYLIST_B = f"Favs – {LANG_B}"
CACHE_FILE = Path.home() / ".artist_lang_cache.json"
from dotenv import load_dotenv
from dotenv import load_dotenv
from openai import AzureOpenAI
import os

load_dotenv()

from openai import OpenAI

client_kwargs = dict(
    api_key=os.getenv("OPENAI_KEY"),   # match your .env's key variable name
    base_url="https://aif-skh-ai-swc-dev.services.ai.azure.com/openai/v1/",
)
MODEL = "gpt-5.4"  # your DEPLOYMENT name, not the model name
# ────────────────────────────────────────────────────────────────────


def osascript(script: str) -> str:
    """Run an AppleScript and return stdout."""
    result = subprocess.run(
        ["osascript", "-e", script], capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"AppleScript error: {result.stderr.strip()}")
    return result.stdout

def add_track(persistent_id: str, playlist_name: str) -> None:
    osascript(f'''
    tell application "Music"
        set theTrack to (first track of playlist "{SOURCE_PLAYLIST}" whose persistent ID is "{persistent_id}")
        if not (exists (some track of user playlist "{playlist_name}" whose persistent ID is "{persistent_id}")) then
            duplicate theTrack to user playlist "{playlist_name}"
        end if
    end tell
    ''')

def get_tracks() -> list[dict]:
    """Return [{id, name, artist}] for every track in the source playlist."""
    script = f'''
    set output to ""
    tell application "Music"
        repeat with t in (get every track of playlist "{SOURCE_PLAYLIST}")
            set output to output & (persistent ID of t) & (ASCII character 9) & (name of t) & (ASCII character 9) & (artist of t) & linefeed
        end repeat
    end tell
    return output
    '''
    tracks = []
    for line in osascript(script).splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            tracks.append({"id": parts[0], "name": parts[1], "artist": parts[2]})
    return tracks


def load_cache() -> dict:
    if CACHE_FILE.exists():
        return json.loads(CACHE_FILE.read_text())
    return {}


def save_cache(cache: dict) -> None:
    CACHE_FILE.write_text(json.dumps(cache, indent=2, ensure_ascii=False))


import time
from openai import RateLimitError

def classify_artists(artists: list[str], cache: dict) -> dict:
    unknown = [a for a in artists if a not in cache]
    if not unknown:
        return cache

    client = OpenAI(**client_kwargs)
    BATCH = 50
    for i in range(0, len(unknown), BATCH):
        batch = unknown[i:i + BATCH]
        prompt = (
            f"For each music artist below, classify them as \"{LANG_A}\" or \"{LANG_B}\".\n"
            f"Use \"{LANG_A}\" for anyone who primarily sings in Hindi, Punjabi, Haryanvi, "
            f"Urdu, or any other South Asian language. Use \"{LANG_B}\" only for artists "
            f"who clearly sing in English or other Western languages. If unsure, use \"{LANG_A}\".\n"
            f"Respond with ONLY a JSON object mapping each artist name exactly as given "
            f"to \"{LANG_A}\" or \"{LANG_B}\". No other text.\n\n"
            + "\n".join(f"- {a}" for a in batch)
        )
        for attempt in range(5):
            try:
                resp = client.chat.completions.create(
                    model=MODEL,
                    response_format={"type": "json_object"},
                    messages=[{"role": "user", "content": prompt}],
                )
                cache.update(json.loads(resp.choices[0].message.content))
                save_cache(cache)
                print(f"  classified {min(i + BATCH, len(unknown))}/{len(unknown)}")
                break
            except RateLimitError:
                wait = 30 * (attempt + 1)
                print(f"  rate limited, waiting {wait}s...")
                time.sleep(wait)
        else:
            sys.exit("Still rate limited after 5 retries — wait a bit and re-run (progress is saved).")
        time.sleep(5)   # breather between batches
    return cache

def ensure_playlist(name: str) -> None:
    osascript(f'''
    tell application "Music"
        if not (exists user playlist "{name}") then
            make new user playlist with properties {{name:"{name}"}}
        end if
    end tell
    ''')


def add_track(persistent_id: str, playlist_name: str) -> None:
    osascript(f'''
    tell application "Music"
        set theTrack to (first track of library playlist 1 whose persistent ID is "{persistent_id}")
        if not (exists (some track of user playlist "{playlist_name}" whose persistent ID is "{persistent_id}")) then
            duplicate theTrack to user playlist "{playlist_name}"
        end if
    end tell
    ''')


def build_playlists(tracks: list[dict], cache: dict) -> None:
    ids_a = [t["id"] for t in tracks if cache.get(t["artist"], LANG_A) == LANG_A]
    ids_b = [t["id"] for t in tracks if cache.get(t["artist"], LANG_A) != LANG_A]
    def as_list(ids):  # AppleScript list literal
        return "{" + ", ".join(f'"{i}"' for i in ids) + "}"

    script = f'''
    tell application "Music"
        set idsA to {as_list(ids_a)}
        set idsB to {as_list(ids_b)}
        set existingA to persistent ID of every track of user playlist "{PLAYLIST_A}"
        set existingB to persistent ID of every track of user playlist "{PLAYLIST_B}"
        set failures to ""
        repeat with t in (get every track of playlist "{SOURCE_PLAYLIST}")
            set pid to persistent ID of t
            try
                if (idsA contains pid) and not (existingA contains pid) then
                    duplicate t to user playlist "{PLAYLIST_A}"
                else if (idsB contains pid) and not (existingB contains pid) then
                    duplicate t to user playlist "{PLAYLIST_B}"
                end if
            on error errMsg
                set failures to failures & pid & " | " & errMsg & linefeed
            end try
        end repeat
        return failures
    end tell
    '''
    failures = osascript(script).strip()
    if failures:
        print(f"Failed tracks:\n{failures}")
    print(f"{len(ids_a)} classified {LANG_A}, {len(ids_b)} classified {LANG_B}.")


def main() -> None:
    print(f"Reading '{SOURCE_PLAYLIST}'...")
    tracks = get_tracks()
    if not tracks:
        sys.exit(f"No tracks found. Check the playlist name '{SOURCE_PLAYLIST}'.")
    print(f"  {len(tracks)} tracks found.")

    artists = sorted({t["artist"] for t in tracks if t["artist"]})
    print(f"Classifying {len(artists)} unique artists...")
    cache = classify_artists(artists, load_cache())

    ensure_playlist(PLAYLIST_A)
    ensure_playlist(PLAYLIST_B)
    build_playlists(tracks, cache)

    counts = {LANG_A: 0, LANG_B: 0}
    skipped = []
    for t in tracks:
        lang = cache.get(t["artist"], LANG_B)
        target = PLAYLIST_A if lang == LANG_A else PLAYLIST_B
        try:
            add_track(t["id"], target)
            counts[LANG_A if lang == LANG_A else LANG_B] += 1
            print(f"  [{lang}] {t['artist']} – {t['name']}")
        except RuntimeError as e:
            skipped.append(f"{t['artist']} – {t['name']}")
            print(f"  [skipped] {t['artist']} – {t['name']}")

    if skipped:
        print(f"\n{len(skipped)} tracks couldn't be copied (likely not in your library).")

    print(f"\nDone. {counts[LANG_A]} → '{PLAYLIST_A}', {counts[LANG_B]} → '{PLAYLIST_B}'")
    print(f"Artist cache saved to {CACHE_FILE} (edit it to fix any misclassifications, then re-run).")


if __name__ == "__main__":
    main()