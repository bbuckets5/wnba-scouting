"""
Download ESPN play-by-play for every game in our box score data and save it locally.
Run from the wnba-scouting folder:
    uv run python sync_pbp.py

Safe to stop and re-run: games already saved are skipped.

Creates two files (both ignored by git, like the other CSVs):
    pbp_2026.csv          one row per play
    pbp_players_2026.csv  one row per player per game (ESPN athlete id, name, starter)
"""
import os
import time

import pandas as pd
import requests

SEASON = 2026
DATA_FILE = "wnba_training_data_bdl.csv"
PBP_FILE = f"pbp_{SEASON}.csv"
PLAYERS_FILE = f"pbp_players_{SEASON}.csv"
SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/wnba/summary"
PAUSE_SECONDS = 0.5   # be polite to ESPN: one request every half second


def clock_to_seconds(display):
    """'7:53' -> 473 seconds left in the period. '45.2' -> 45.2."""
    try:
        if ":" in display:
            m, s = display.split(":")
            return int(m) * 60 + float(s)
        return float(display)
    except (ValueError, TypeError):
        return None


def parse_plays(game_id, data):
    rows = []
    for p in data.get("plays", []):
        coord = p.get("coordinate") or {}
        participants = [x.get("athlete", {}).get("id") for x in p.get("participants", [])]
        clock = p.get("clock", {}).get("displayValue", "")
        rows.append({
            "GAME_ID": game_id,
            "SEQ": int(p.get("sequenceNumber", 0)),
            "PERIOD": p.get("period", {}).get("number"),
            "CLOCK": clock,
            "CLOCK_SEC": clock_to_seconds(clock),
            "TYPE": p.get("type", {}).get("text", ""),
            "TEXT": p.get("text", ""),
            "TEAM_ID": p.get("team", {}).get("id"),
            "SHOOTING": bool(p.get("shootingPlay", False)),
            "SCORING": bool(p.get("scoringPlay", False)),
            "SCORE_VALUE": p.get("scoreValue", 0),
            "POINTS_ATTEMPTED": p.get("pointsAttempted"),
            "X": coord.get("x"),
            "Y": coord.get("y"),
            "HOME_SCORE": p.get("homeScore"),
            "AWAY_SCORE": p.get("awayScore"),
            "P1_ID": participants[0] if len(participants) > 0 else None,  # main player
            "P2_ID": participants[1] if len(participants) > 1 else None,  # assister / player coming in, etc.
        })
    return rows


def parse_players(game_id, data):
    """Every player listed in ESPN's box score for this game, with their ESPN id."""
    rows = []
    for team_block in data.get("boxscore", {}).get("players", []):
        team = team_block.get("team", {})
        for stat_block in team_block.get("statistics", []):
            for a in stat_block.get("athletes", []):
                athlete = a.get("athlete", {})
                rows.append({
                    "GAME_ID": game_id,
                    "TEAM_ID": team.get("id"),
                    "TEAM": team.get("abbreviation"),
                    "ATHLETE_ID": athlete.get("id"),
                    "PLAYER": athlete.get("displayName"),
                    "STARTER": bool(a.get("starter", False)),
                })
    return rows


def already_saved():
    if not os.path.exists(PBP_FILE):
        return set()
    return set(pd.read_csv(PBP_FILE, usecols=["GAME_ID"], dtype=str)["GAME_ID"])


def append_rows(rows, path):
    if not rows:
        return
    pd.DataFrame(rows).to_csv(path, mode="a", header=not os.path.exists(path), index=False)


def main():
    df = pd.read_csv(DATA_FILE, low_memory=False)
    df = df[df["SEASON"] == SEASON]
    game_ids = sorted(df["GAME_ID"].astype(str).unique())

    done = already_saved()
    todo = [g for g in game_ids if g not in done]
    print(f"Starting play-by-play sync: {len(game_ids)} games in data, "
          f"{len(done)} already saved, {len(todo)} to download")

    failed = []
    for i, game_id in enumerate(todo, start=1):
        try:
            r = requests.get(SUMMARY_URL, params={"event": game_id}, timeout=20)
            r.raise_for_status()
            data = r.json()
        except (requests.RequestException, ValueError) as e:
            print(f"  [{i}/{len(todo)}] {game_id}: failed ({e.__class__.__name__})")
            failed.append(game_id)
            continue

        plays = parse_plays(game_id, data)
        if not plays:
            print(f"  [{i}/{len(todo)}] {game_id}: no plays")
            failed.append(game_id)
            continue

        # Save players first, then plays: plays mark a game as "done"
        append_rows(parse_players(game_id, data), PLAYERS_FILE)
        append_rows(plays, PBP_FILE)
        if i % 25 == 0 or i == len(todo):
            print(f"  [{i}/{len(todo)}] saved {game_id}: {len(plays)} plays")
        time.sleep(PAUSE_SECONDS)

    print(f"\nDone. Downloaded {len(todo) - len(failed)} games, failed {len(failed)}.")
    if failed:
        print("Failed game ids (re-run to retry):", ", ".join(failed))


if __name__ == "__main__":
    main()