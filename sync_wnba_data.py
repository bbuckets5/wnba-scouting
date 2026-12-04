import os
import sys
import time
import requests
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

# ============================================================
# CONFIG
# ============================================================
# Usage (from the wnba-scouting folder):
#   uv run python sync_wnba_data.py              -> normal sync (from last saved game)
#   uv run python sync_wnba_data.py 2026-05-01   -> re-scan starting from a specific date
# ============================================================
ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/wnba"
FILE_NAME = "wnba_training_data_bdl.csv"
TEAM_STATS_FILE = "wnba_advanced_team_stats.csv"
DVP_STATS_FILE = "wnba_team_dvp_stats.csv"

MIN_SYNC_DAYS = 7          # always re-check at least the last week
MAX_BACKFILL_DAYS = 400    # never scan further back than this in one run (covers a full season)
SLEEP_BETWEEN_CALLS = 0.5

# Only these abbreviations are legitimate WNBA teams (2026 season).
# Any game involving a team not in this set is exhibition/All-Star/Team USA — SKIP.
REAL_WNBA_TEAMS = {
    "ATL", "CHI", "CON", "DAL", "GS", "IND",
    "LA", "LV", "MIN", "NY", "PHX", "POR", "SEA", "TOR", "WSH",
}

# ESPN sometimes uses different abbreviations than your saved data. Normalize them.
ESPN_TO_BDL = {
    "CONN": "CON",
    "GSV":  "GS",
    "WAS":  "WSH",
    "LVA":  "LV",
    "NYL":  "NY",
    "MINN": "MIN",
    "PHO":  "PHX",
}


# ============================================================
# SMALL HELPERS
# ============================================================
def normalize_team(espn_abbrev):
    """Map ESPN's team abbreviation to the abbreviation your saved data uses."""
    if not espn_abbrev:
        return None
    code = espn_abbrev.upper()
    return ESPN_TO_BDL.get(code, code)


def clean_id(series):
    """Make IDs one consistent text format:
    'espn_401892393' -> '401892393', 401857092.0 -> '401857092'."""
    return (
        series.astype(str)
        .str.strip()
        .str.replace(r'^espn_', '', regex=True)
        .str.replace(r'\.0$', '', regex=True)
    )


def get_json(url, tries=3):
    """Download JSON, retrying a couple times if ESPN is slow or hiccups."""
    for attempt in range(1, tries + 1):
        try:
            r = requests.get(url, timeout=30)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            if attempt == tries:
                print(f"  ❌ Failed after {tries} tries: {url} ({e})")
                return None
            print(f"  ⏳ Attempt {attempt} failed, retrying...")
            time.sleep(3 * attempt)


def parse_made_attempted(s):
    """Parse 'made-attempted' format like '7-12' into (7, 12)."""
    if not s or s == "--":
        return 0, 0
    try:
        parts = str(s).split("-")
        return int(parts[0]), int(parts[1])
    except Exception:
        return 0, 0


def safe_int(v):
    """Convert any value to int safely. Returns 0 on failure."""
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def safe_int_signed(v):
    """Same as safe_int but strips leading '+' from values like '+12'."""
    try:
        return int(float(str(v).replace("+", "")))
    except (TypeError, ValueError):
        return 0


def parse_min_str(s):
    """Parse minutes string to float. '32' → 32.0, '32:45' → 32.75"""
    if not s or s == "--":
        return 0.0
    try:
        s = str(s)
        if ":" in s:
            m, sec = s.split(":")
            return float(m) + (float(sec) / 60.0)
        return float(s)
    except Exception:
        return 0.0


# ============================================================
# ESPN DOWNLOADS
# ============================================================
def get_games_for_date(date_str_yyyymmdd):
    """Completed regular-season / postseason games for one US calendar date.
    Skips preseason (type 1) and All-Star (type 4), plus any non-WNBA team."""
    data = get_json(f"{ESPN_BASE}/scoreboard?dates={date_str_yyyymmdd}")
    if not data:
        return []

    # Use the date we asked for (US calendar day), not ESPN's UTC timestamp,
    # so an 8pm game isn't recorded as "tomorrow".
    game_date = f"{date_str_yyyymmdd[:4]}-{date_str_yyyymmdd[4:6]}-{date_str_yyyymmdd[6:]}"

    games = []
    for event in data.get("events", []):
        comp = (event.get("competitions") or [{}])[0]
        if not comp.get("status", {}).get("type", {}).get("completed", False):
            continue

        season = event.get("season") or {}
        season_year = season.get("year")
        # ESPN season types: 1=preseason, 2=regular, 3=postseason, 4=All-Star, 5=play-in
        season_type = season.get("type")

        if season_type in (1, 4):
            print(f"  ⏭️  Skipping season_type={season_type} game (preseason or All-Star)")
            continue

        competitors = comp.get("competitors", [])
        home = next((c for c in competitors if c.get("homeAway") == "home"), None)
        away = next((c for c in competitors if c.get("homeAway") == "away"), None)
        if not home or not away:
            continue

        home_team = normalize_team(home["team"].get("abbreviation"))
        away_team = normalize_team(away["team"].get("abbreviation"))

        if home_team not in REAL_WNBA_TEAMS or away_team not in REAL_WNBA_TEAMS:
            print(f"  ⏭️  Skipping non-WNBA game: {away_team} @ {home_team}")
            continue

        games.append({
            "game_id":    str(event["id"]),
            "date":       game_date,
            "season":     season_year,
            "postseason": season_type == 3,
            "home_team":  home_team,
            "away_team":  away_team,
            "home_score": safe_int(home.get("score", 0)),
            "away_score": safe_int(away.get("score", 0)),
        })
    return games


def get_boxscore(game_info):
    """Pull one game's box score and return player rows in the WNBA file's format.
    Players who sat out are kept as 0-minute rows. Each row also records
    whether the player STARTED the game."""
    data = get_json(f"{ESPN_BASE}/summary?event={game_info['game_id']}")
    if not data:
        return []

    rows = []
    players_section = (data.get("boxscore") or {}).get("players") or []

    for team_block in players_section:
        team_info = team_block.get("team") or {}
        team_abbrev = normalize_team(team_info.get("abbreviation"))
        team_id     = team_info.get("id")
        if not team_abbrev or not team_id or team_abbrev not in REAL_WNBA_TEAMS:
            continue

        is_home = team_abbrev == game_info["home_team"]
        opponent_abbrev = game_info["away_team"] if is_home else game_info["home_team"]

        # Find opponent's team_id from the other team block
        opp_team_id = None
        for other in players_section:
            other_abbrev = normalize_team((other.get("team") or {}).get("abbreviation"))
            if other_abbrev == opponent_abbrev:
                opp_team_id = (other.get("team") or {}).get("id")
                break

        for stat_group in team_block.get("statistics", []):
            group_type = (stat_group.get("type") or "").lower()
            if "total" in group_type:
                continue

            labels = stat_group.get("labels") or []
            idx = {label.upper(): i for i, label in enumerate(labels)}

            for athlete_block in stat_group.get("athletes", []):
                athlete = athlete_block.get("athlete") or {}
                player_id = athlete.get("id")
                player_name = athlete.get("displayName", "")
                if not player_id or not player_name:
                    continue

                stats = athlete_block.get("stats") or []

                def stat(label):
                    i = idx.get(label.upper())
                    if i is None or i >= len(stats):
                        return ""
                    return stats[i] or ""

                base_row = {
                    "GAME_DATE":    game_info["date"],
                    "GAME_ID":      game_info["game_id"],
                    "SEASON":       game_info.get("season", 2026),
                    "POSTSEASON":   game_info.get("postseason", False),
                    "PLAYER_ID":    str(player_id),
                    "PLAYER":       player_name,
                    "POSITION":     ((athlete.get("position") or {}).get("abbreviation") or "F"),
                    "TEAM":         team_abbrev,
                    "TEAM_ID":      team_id,
                    "OPP_TEAM_ID":  opp_team_id,
                    "HOME_AWAY":    "HOME" if is_home else "AWAY",
                    # NEW: did this player start the game? (ESPN marks starters in the box score)
                    "STARTER":      bool(athlete_block.get("starter", False)),
                }

                did_not_play = athlete_block.get("didNotPlay", False) or not stats
                min_float = 0.0 if did_not_play else parse_min_str(stat("MIN"))

                if min_float <= 0:
                    # Sat out (injury, rest, coach's decision): keep as a 0-minute row.
                    rows.append({
                        **base_row,
                        "MIN_RAW": "0",
                        "PTS": 0, "REB": 0, "AST": 0,
                        "STL": 0, "BLK": 0, "TOV": 0,
                        "FGM": 0, "FGA": 0,
                        "FG3M": 0, "FG3A": 0,
                        "FTM": 0, "FTA": 0,
                        "OREB": 0, "DREB": 0,
                        "PF": 0, "PLUS_MINUS": 0,
                        "MIN": 0.0,
                        "SB": 0, "PRA": 0, "PR": 0,
                        "PA": 0, "RA": 0,
                        "FANTASY": 0.0,
                        "DOUBLE_DOUBLE": 0,
                    })
                    continue

                pts         = safe_int(stat("PTS"))
                reb         = safe_int(stat("REB"))
                ast         = safe_int(stat("AST"))
                stl         = safe_int(stat("STL"))
                blk         = safe_int(stat("BLK"))
                tov         = safe_int(stat("TO"))
                pf          = safe_int(stat("PF"))
                pm          = safe_int_signed(stat("+/-"))
                fgm, fga    = parse_made_attempted(stat("FG"))
                fg3m, fg3a  = parse_made_attempted(stat("3PT"))
                ftm, fta    = parse_made_attempted(stat("FT"))
                oreb        = safe_int(stat("OREB"))
                dreb        = safe_int(stat("DREB"))
                if oreb + dreb == 0 and reb > 0:
                    dreb = reb

                fantasy = (pts * 1.0) + (reb * 1.25) + (ast * 1.5) + \
                          (stl * 2.0) + (blk * 2.0) - (tov * 0.5)
                dd = 1 if sum(1 for s in [pts, reb, ast, stl, blk] if s >= 10) >= 2 else 0

                rows.append({
                    **base_row,
                    "MIN_RAW":      str(stat("MIN") or "0"),
                    "PTS": pts, "REB": reb, "AST": ast,
                    "STL": stl, "BLK": blk, "TOV": tov,
                    "FGM": fgm, "FGA": fga,
                    "FG3M": fg3m, "FG3A": fg3a,
                    "FTM": ftm, "FTA": fta,
                    "OREB": oreb, "DREB": dreb,
                    "PF": pf, "PLUS_MINUS": pm,
                    "MIN": round(min_float, 2),
                    "SB": stl + blk, "PRA": pts + reb + ast, "PR": pts + reb,
                    "PA": pts + ast, "RA": reb + ast,
                    "FANTASY": round(fantasy, 2),
                    "DOUBLE_DOUBLE": dd,
                })

    return rows


# ============================================================
# DERIVED MATH (30-day rolling)
# ============================================================
def generate_advanced_stats(df):
    """30-day rolling PACE, DEF_RATING, and DVP multipliers."""
    print("\n🧠 Generating 30-Day Team Stats + DVP Multipliers...")

    df = df.copy()
    for col in ['FGA', 'FTA', 'TOV', 'PTS', 'REB', 'AST', 'STL', 'BLK', 'MIN']:
        df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)

    # One consistent ID format so rows from the same game always match up
    df['GAME_ID'] = clean_id(df['GAME_ID'])

    # Only players who actually played count toward team stats
    df = df[df['MIN'] > 0].copy()

    df['GAME_DATE'] = pd.to_datetime(df['GAME_DATE'])
    cutoff_date = df['GAME_DATE'].max() - pd.Timedelta(days=30)
    recent_df = df[df['GAME_DATE'] >= cutoff_date].copy()

    if recent_df.empty:
        print("⚠️ No recent data in 30-day window. Falling back to full archive.")
        recent_df = df.copy()

    print(f"📅 Using games from {cutoff_date.strftime('%Y-%m-%d')} "
          f"to {recent_df['GAME_DATE'].max().strftime('%Y-%m-%d')} "
          f"({len(recent_df)} player rows)")

    # Map TEAM_ID -> abbrev for opponent lookup
    team_map = recent_df[['TEAM_ID', 'TEAM']].drop_duplicates().set_index('TEAM_ID')['TEAM'].to_dict()
    recent_df['OPPONENT'] = recent_df['OPP_TEAM_ID'].map(team_map)

    # Per-team box score totals per game (grouped by the actual game)
    team_games = recent_df.groupby(['GAME_ID', 'GAME_DATE', 'TEAM']).agg(
        FGA=('FGA', 'sum'),
        FTA=('FTA', 'sum'),
        TOV=('TOV', 'sum'),
        PTS_scored=('PTS', 'sum'),
    ).reset_index()

    team_games['POSS'] = team_games['FGA'] + (0.44 * team_games['FTA']) + team_games['TOV']

    # Points allowed = the real opponent's points in the SAME game (matched by GAME_ID)
    opp_scores = team_games[['GAME_ID', 'TEAM', 'PTS_scored']].rename(
        columns={'TEAM': 'OPP', 'PTS_scored': 'OPP_PTS_scored'}
    )
    merged = team_games.merge(opp_scores, on='GAME_ID')
    merged = merged[merged['TEAM'] != merged['OPP']]

    advanced = merged.groupby('TEAM').agg(
        PACE=('POSS', 'mean'),
        AVG_OPP_SCORE=('OPP_PTS_scored', 'mean')
    ).reset_index()
    advanced['DEF_RATING'] = (advanced['AVG_OPP_SCORE'] / advanced['PACE']) * 100

    out = advanced[['TEAM', 'DEF_RATING', 'PACE']].round(1)
    out.to_csv(TEAM_STATS_FILE, index=False)
    print(f"✅ Wrote {TEAM_STATS_FILE} for {len(out)} teams.")

    # DVP multipliers
    recent_df['PRA'] = recent_df['PTS'] + recent_df['REB'] + recent_df['AST']

    def map_pos(pos):
        pos = str(pos).upper()
        if 'G' in pos: return 'GUARD_DEF'
        if 'C' in pos: return 'BIG_DEF'
        return 'WING_DEF'

    recent_df['POS_GROUP'] = recent_df['POSITION'].apply(map_pos)
    game_dvp = recent_df.groupby(['GAME_ID', 'OPPONENT', 'POS_GROUP'])['PRA'].sum().reset_index()
    team_dvp_avg = game_dvp.groupby(['OPPONENT', 'POS_GROUP'])['PRA'].mean().reset_index()
    league_dvp_avg = game_dvp.groupby('POS_GROUP')['PRA'].mean().to_dict()

    team_dvp_avg['DVP_MULT'] = team_dvp_avg.apply(
        lambda r: r['PRA'] / league_dvp_avg[r['POS_GROUP']], axis=1
    )

    dvp_pivot = team_dvp_avg.pivot(index='OPPONENT', columns='POS_GROUP', values='DVP_MULT').reset_index()
    dvp_pivot = dvp_pivot.rename(columns={'OPPONENT': 'TEAM'})

    for col in ['GUARD_DEF', 'WING_DEF', 'BIG_DEF']:
        if col not in dvp_pivot.columns:
            dvp_pivot[col] = 1.0

    dvp_pivot = dvp_pivot[['TEAM', 'GUARD_DEF', 'WING_DEF', 'BIG_DEF']].fillna(1.0).round(2)
    dvp_pivot.to_csv(DVP_STATS_FILE, index=False)
    print(f"✅ Wrote {DVP_STATS_FILE} for {len(dvp_pivot)} teams.")


# ============================================================
# CLEAN + SAVE
# ============================================================
def clean_and_save(df):
    """Clean up IDs, remove duplicates, fix stray dates, save, and refresh team stats."""
    df = df.copy()

    # 1. One consistent ID format ('espn_401892393' -> '401892393')
    before_prefix = df['GAME_ID'].astype(str).str.startswith('espn_').sum()
    df['GAME_ID'] = clean_id(df['GAME_ID'])
    df['PLAYER_ID'] = clean_id(df['PLAYER_ID'])
    if before_prefix:
        print(f"🔧 Cleaned 'espn_' prefix from {before_prefix} rows.")

    # 2. Duplicates = same game + same player ID (dates can differ after the date fix).
    #    If a row has no player ID, fall back to the player's name.
    #    keep='last' means freshly downloaded rows (with STARTER) replace older copies.
    player_key = df['PLAYER_ID'].where(~df['PLAYER_ID'].isin(['nan', 'None', '']), df['PLAYER'].astype(str))
    df['_DEDUPE_KEY'] = df['GAME_ID'] + '|' + player_key
    before = len(df)
    df = df.drop_duplicates(subset=['_DEDUPE_KEY'], keep='last').drop(columns=['_DEDUPE_KEY'])
    print(f"🧹 Removed {before - len(df)} duplicate rows (same game + same player ID).")

    # 3. Second pass: same game + same player NAME + same team = same person.
    #    Catches players ESPN gave two different IDs (keeps the newest copy).
    has_name = df['PLAYER'].notna() & (df['PLAYER'].astype(str).str.strip() != '')
    named = df[has_name]
    unnamed = df[~has_name]
    before = len(named)
    named = named.drop_duplicates(subset=['GAME_ID', 'PLAYER', 'TEAM'], keep='last')
    df = pd.concat([unnamed, named]).sort_index()
    print(f"🧹 Removed {before - len(named)} duplicate rows (same game + same player name).")

    # 4. Every row in a game should share one date: use the date most of that game's rows have.
    df['GAME_DATE'] = df['GAME_DATE'].astype(str).str[:10]
    game_date_fix = df.groupby('GAME_ID')['GAME_DATE'].agg(lambda x: x.value_counts().idxmax())
    correct_dates = df['GAME_ID'].map(game_date_fix)
    fixed = (df['GAME_DATE'] != correct_dates).sum()
    df['GAME_DATE'] = correct_dates
    print(f"📅 Fixed {fixed} rows with a stray date.")

    df.to_csv(FILE_NAME, index=False)
    print(f"💾 Saved {len(df)} total rows to {FILE_NAME}.")

    generate_advanced_stats(df)


# ============================================================
# MAIN SYNC
# ============================================================
def sync():
    print("🔄 Starting WNBA Scouting Sync (ESPN source)...")
    print(f"📅 Current date: {datetime.now().strftime('%Y-%m-%d')}\n")

    if not os.path.exists(FILE_NAME):
        print(f"❌ {FILE_NAME} not found. Copy it into this folder first.")
        return

    df_existing = pd.read_csv(FILE_NAME, low_memory=False)

    # Start from a couple days before the last saved game (to double-check it),
    # always cover at least the last week, and never go back more than MAX_BACKFILL_DAYS.
    today = datetime.now().date()
    last_saved = pd.to_datetime(df_existing['GAME_DATE']).max().date()
    start = min(last_saved - timedelta(days=2), today - timedelta(days=MIN_SYNC_DAYS - 1))

    # Optional: re-scan from a specific date, e.g.  uv run python sync_wnba_data.py 2026-05-01
    if len(sys.argv) > 1:
        try:
            start = datetime.strptime(sys.argv[1], "%Y-%m-%d").date()
            print(f"🗓️  Manual start date requested: {start}")
        except ValueError:
            print(f"⚠️ Couldn't read '{sys.argv[1]}' as a date (use YYYY-MM-DD). Using the normal window.")

    earliest_allowed = today - timedelta(days=MAX_BACKFILL_DAYS)
    if start < earliest_allowed:
        print(f"⚠️ Start date is more than {MAX_BACKFILL_DAYS} days ago. Using {earliest_allowed} instead.")
        start = earliest_allowed

    num_days = (today - start).days + 1
    date_strs = [(start + timedelta(days=i)).strftime("%Y%m%d") for i in range(num_days)]
    print(f"💾 Last saved game: {last_saved}")
    print(f"📡 Scanning {num_days} dates: {date_strs[0]} → {date_strs[-1]} (quiet days aren't printed)")

    all_games = []
    for d in date_strs:
        games = get_games_for_date(d)
        if games:
            print(f"   {d}: {len(games)} completed game(s)")
            all_games.extend(games)
        time.sleep(SLEEP_BETWEEN_CALLS)

    if not all_games:
        print("\n🤷 No completed games in window. Cleaning and rebuilding stats from existing data...")
        clean_and_save(df_existing)
        print("\n🚀 SYNC COMPLETE.")
        return

    print(f"\n📊 Found {len(all_games)} completed games. Pulling box scores...")
    new_rows = []
    for i, g in enumerate(all_games, start=1):
        box_rows = get_boxscore(g)
        new_rows.extend(box_rows)
        sat_out = sum(1 for r in box_rows if r['MIN'] == 0.0)
        starters = sum(1 for r in box_rows if r.get('STARTER'))
        print(f"   [{i}/{len(all_games)}] {g['date']} {g['away_team']} @ {g['home_team']}: "
              f"{len(box_rows)} rows ({sat_out} sat out, {starters} starters)")
        time.sleep(SLEEP_BETWEEN_CALLS)

    df_new = pd.DataFrame(new_rows)
    print(f"\n   Extracted {len(df_new)} player rows.")

    df_combined = pd.concat([df_existing, df_new], ignore_index=True)
    clean_and_save(df_combined)
    print("\n🚀 SYNC COMPLETE.")


if __name__ == "__main__":
    sync()
