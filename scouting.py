"""
WNBA Scouting Report — team analysis from box score data
Run from the wnba-scouting folder:
    uv run python scouting.py NY          (scout NY, report prepared for ATL)
    uv run python scouting.py NY LV       (scout NY, report prepared for LV)
    uv run python scouting.py NY --no-ai  (skip the AI summary)
    uv run python scouting.py NY ATL --html  (also save a report page you can turn into a PDF)
"""
import os
import sys
import unicodedata
from functools import lru_cache

import pandas as pd
import requests

DATA_FILE = "wnba_training_data_bdl.csv"
SEASON = 2026
WNBA_GAME_MINUTES = 40


# ============================================================
# DATA LOADING
# ============================================================
# Games that don't count in the official standings
EXCLUDED_GAME_IDS = {
    "401857321",  # 2026 Commissioner's Cup final (NY vs LV, June 30)
}


def load_player_games(season=SEASON, include_playoffs=False):
    """One row per player per game, for one season."""
    df = pd.read_csv(DATA_FILE, low_memory=False)
    df = df[df["SEASON"] == season]
    if not include_playoffs:
        df = df[df["POSTSEASON"] != True]
    df = df[~df["GAME_ID"].astype(str).isin(EXCLUDED_GAME_IDS)]
    return df


def add_starter_flags(players):
    """Mark who started each game.
    Uses ESPN's real starter info. For the few games where ESPN's box score
    is missing it, falls back to that team's top 5 in minutes for that game."""
    p = players.copy()
    p["IS_STARTER"] = p["STARTER"].astype(str).str.lower() == "true"

    # Did this team-game have any real starter info?
    has_flag = p.groupby(["GAME_ID", "TEAM"])["IS_STARTER"].transform("sum") > 0

    # Fallback: top 5 in minutes for that team in that game
    minutes_rank = p.groupby(["GAME_ID", "TEAM"])["MIN"].rank(ascending=False, method="first")
    p.loc[~has_flag, "IS_STARTER"] = minutes_rank[~has_flag] <= 5
    return p


def build_team_games(players):
    """One row per team per game, with the opponent's totals attached."""
    stat_cols = ["PTS", "FGM", "FGA", "FG3M", "FG3A", "FTM", "FTA",
                 "OREB", "DREB", "REB", "AST", "TOV", "STL", "BLK", "PF", "MIN"]

    # 1. Add up all players on each team, in each game
    team = (
        players.groupby(["GAME_ID", "GAME_DATE", "TEAM", "HOME_AWAY"], as_index=False)[stat_cols]
        .sum()
    )

    # 2. Attach the opponent's totals (same game, other team)
    opp = team.rename(columns={c: f"OPP_{c}" for c in stat_cols + ["TEAM", "HOME_AWAY"]})
    games = team.merge(opp.drop(columns=["GAME_DATE"]), on="GAME_ID")
    games = games[games["TEAM"] != games["OPP_TEAM"]].copy()

    # 3. Estimate possessions (average of both teams' estimates)
    team_poss = games["FGA"] - games["OREB"] + games["TOV"] + 0.44 * games["FTA"]
    opp_poss = games["OPP_FGA"] - games["OPP_OREB"] + games["OPP_TOV"] + 0.44 * games["OPP_FTA"]
    games["POSS"] = (team_poss + opp_poss) / 2

    # Game length in minutes (5 players on the floor, so team minutes / 5)
    games["GAME_MIN"] = games["MIN"] / 5
    games["WIN"] = (games["PTS"] > games["OPP_PTS"]).astype(int)
    games["GAME_DATE"] = pd.to_datetime(games["GAME_DATE"])
    return games.sort_values("GAME_DATE")


# ============================================================
# SECTION 1: TEAM SNAPSHOT
# ============================================================
def team_season_summary(games):
    """Season totals and ratings for every team, so we can compare and rank."""
    agg = games.groupby("TEAM").agg(
        GP=("GAME_ID", "count"),
        W=("WIN", "sum"),
        PTS=("PTS", "sum"),
        OPP_PTS=("OPP_PTS", "sum"),
        POSS=("POSS", "sum"),
        GAME_MIN=("GAME_MIN", "sum"),
    )
    agg["L"] = agg["GP"] - agg["W"]
    agg["PPG"] = agg["PTS"] / agg["GP"]
    agg["OPP_PPG"] = agg["OPP_PTS"] / agg["GP"]
    agg["PACE"] = agg["POSS"] / agg["GAME_MIN"] * WNBA_GAME_MINUTES
    agg["OFF_RTG"] = 100 * agg["PTS"] / agg["POSS"]
    agg["DEF_RTG"] = 100 * agg["OPP_PTS"] / agg["POSS"]
    agg["NET_RTG"] = agg["OFF_RTG"] - agg["DEF_RTG"]

    # Ranks (1 = best). Lower defensive rating is better.
    agg["OFF_RANK"] = agg["OFF_RTG"].rank(ascending=False, method="min").astype(int)
    agg["DEF_RANK"] = agg["DEF_RTG"].rank(ascending=True, method="min").astype(int)
    agg["NET_RANK"] = agg["NET_RTG"].rank(ascending=False, method="min").astype(int)
    agg["PACE_RANK"] = agg["PACE"].rank(ascending=False, method="min").astype(int)
    return agg


def team_snapshot(team_code, games, summary):
    row = summary.loc[team_code]
    n = len(summary)
    league = {
        "PACE": summary["PACE"].mean(),
        "OFF_RTG": summary["OFF_RTG"].mean(),
        "DEF_RTG": summary["DEF_RTG"].mean(),
    }
    last10 = games[games["TEAM"] == team_code].tail(10)

    return {
        "team": team_code,
        "record": f"{int(row['W'])}-{int(row['L'])}",
        "last10": f"{int(last10['WIN'].sum())}-{int(len(last10) - last10['WIN'].sum())}",
        "ppg": round(row["PPG"], 1),
        "opp_ppg": round(row["OPP_PPG"], 1),
        "pace": (round(row["PACE"], 1), int(row["PACE_RANK"]), round(league["PACE"], 1)),
        "off_rtg": (round(row["OFF_RTG"], 1), int(row["OFF_RANK"]), round(league["OFF_RTG"], 1)),
        "def_rtg": (round(row["DEF_RTG"], 1), int(row["DEF_RANK"]), round(league["DEF_RTG"], 1)),
        "net_rtg": (round(row["NET_RTG"], 1), int(row["NET_RANK"])),
        "teams_in_league": n,
    }


def print_snapshot(s):
    n = s["teams_in_league"]
    print(f"\n=== TEAM SNAPSHOT: {s['team']} ({SEASON} regular season) ===")
    print(f"Record: {s['record']}   Last 10: {s['last10']}")
    print(f"Points per game: {s['ppg']}   Allowed: {s['opp_ppg']}")
    print(f"Pace:       {s['pace'][0]}  (rank {s['pace'][1]} of {n}, league avg {s['pace'][2]})")
    print(f"Off rating: {s['off_rtg'][0]}  (rank {s['off_rtg'][1]} of {n}, league avg {s['off_rtg'][2]})")
    print(f"Def rating: {s['def_rtg'][0]}  (rank {s['def_rtg'][1]} of {n}, league avg {s['def_rtg'][2]})")
    print(f"Net rating: {s['net_rtg'][0]}  (rank {s['net_rtg'][1]} of {n})")


# ============================================================
# SECTION 2: FOUR FACTORS + SHOOTING PROFILE
# ============================================================
def four_factors_table(games):
    """Season four factors (offense + defense) and shooting profile for every team."""
    t = games.groupby("TEAM")[[
        "FGM", "FGA", "FG3M", "FG3A", "FTM", "FTA", "OREB", "DREB", "TOV",
        "OPP_FGM", "OPP_FGA", "OPP_FG3M", "OPP_FG3A", "OPP_FTM", "OPP_FTA",
        "OPP_OREB", "OPP_DREB", "OPP_TOV",
    ]].sum()

    f = pd.DataFrame(index=t.index)

    # Offense
    f["EFG"] = (t["FGM"] + 0.5 * t["FG3M"]) / t["FGA"]
    f["TOV_PCT"] = t["TOV"] / (t["FGA"] + 0.44 * t["FTA"] + t["TOV"])
    f["ORB_PCT"] = t["OREB"] / (t["OREB"] + t["OPP_DREB"])
    f["FT_RATE"] = t["FTM"] / t["FGA"]

    # Defense (what they allow)
    f["OPP_EFG"] = (t["OPP_FGM"] + 0.5 * t["OPP_FG3M"]) / t["OPP_FGA"]
    f["OPP_TOV_PCT"] = t["OPP_TOV"] / (t["OPP_FGA"] + 0.44 * t["OPP_FTA"] + t["OPP_TOV"])
    f["DRB_PCT"] = t["DREB"] / (t["DREB"] + t["OPP_OREB"])
    f["OPP_FT_RATE"] = t["OPP_FTM"] / t["OPP_FGA"]

    # Shooting profile
    f["THREE_RATE"] = t["FG3A"] / t["FGA"]   # share of shots that are 3s
    f["THREE_PCT"] = t["FG3M"] / t["FG3A"]
    f["FT_PCT"] = t["FTM"] / t["FTA"]

    # Ranks (1 = best for that team)
    higher_is_better = ["EFG", "ORB_PCT", "FT_RATE", "OPP_TOV_PCT", "DRB_PCT", "THREE_PCT", "FT_PCT"]
    lower_is_better = ["TOV_PCT", "OPP_EFG", "OPP_FT_RATE"]
    for col in higher_is_better:
        f[f"{col}_RANK"] = f[col].rank(ascending=False, method="min").astype(int)
    for col in lower_is_better:
        f[f"{col}_RANK"] = f[col].rank(ascending=True, method="min").astype(int)
    # THREE_RATE is a style, not good/bad: rank 1 = shoots the most 3s
    f["THREE_RATE_RANK"] = f["THREE_RATE"].rank(ascending=False, method="min").astype(int)
    return f


def print_four_factors(team_code, f):
    row = f.loc[team_code]
    n = len(f)
    avg = f.mean(numeric_only=True)

    def line(label, col):
        print(f"  {label:<26} {row[col]*100:5.1f}%  (rank {int(row[col + '_RANK']):>2} of {n}, league avg {avg[col]*100:.1f}%)")

    print(f"\n=== FOUR FACTORS: {team_code} ===")
    print("Offense")
    line("Shooting (eFG%)", "EFG")
    line("Turnover rate", "TOV_PCT")
    line("Offensive rebounding", "ORB_PCT")
    line("Free throw rate", "FT_RATE")
    print("Defense (what they allow)")
    line("Opponent shooting (eFG%)", "OPP_EFG")
    line("Forced turnover rate", "OPP_TOV_PCT")
    line("Defensive rebounding", "DRB_PCT")
    line("Opponent free throw rate", "OPP_FT_RATE")

    print(f"\n=== SHOOTING PROFILE: {team_code} ===")
    line("Share of shots that are 3s", "THREE_RATE")
    line("3-point %", "THREE_PCT")
    line("Free throw %", "FT_PCT")


# ============================================================
# SECTION 3: ROTATION + BENCH (uses real starters)
# ============================================================
def player_season_table(team_code, players):
    """Season averages for every player who played for this team."""
    p = players[(players["TEAM"] == team_code) & (players["MIN"] > 0)]
    agg = p.groupby("PLAYER").agg(
        POS=("POSITION", "first"),
        GP=("GAME_ID", "nunique"),
        GS=("IS_STARTER", "sum"),
        MIN=("MIN", "sum"),
        PTS=("PTS", "sum"),
        REB=("REB", "sum"),
        AST=("AST", "sum"),
    )
    agg["MPG"] = agg["MIN"] / agg["GP"]
    agg["PPG"] = agg["PTS"] / agg["GP"]
    agg["RPG"] = agg["REB"] / agg["GP"]
    agg["APG"] = agg["AST"] / agg["GP"]
    agg["MIN_SHARE"] = agg["MIN"] / agg["MIN"].sum()
    return agg.sort_values("MIN", ascending=False)


def bench_share_by_team(players):
    """Share of each team's points scored by players who didn't start that game."""
    played = players[players["MIN"] > 0]
    pts = played.groupby(["TEAM", "IS_STARTER"])["PTS"].sum().unstack(fill_value=0)
    return pts[False] / (pts[False] + pts[True])


def print_rotation(team_code, players):
    t = player_season_table(team_code, players)
    shares = bench_share_by_team(players)
    rank = int(shares.rank(ascending=False, method="min")[team_code])

    print(f"\n=== ROTATION: {team_code} (top 10 by total minutes) ===")
    print(f"  {'Player':<24}{'Pos':<5}{'GP':>4}{'GS':>4}{'MPG':>7}{'PPG':>7}{'RPG':>7}{'APG':>7}{'Min%':>7}")
    for name, r in t.head(10).iterrows():
        print(f"  {name:<24}{str(r['POS']):<5}{int(r['GP']):>4}{int(r['GS']):>4}{r['MPG']:>7.1f}{r['PPG']:>7.1f}"
              f"{r['RPG']:>7.1f}{r['APG']:>7.1f}{r['MIN_SHARE']*100:>6.1f}%")

    print(f"\n  Bench scoring (players who didn't start that game): {shares[team_code]*100:.1f}% of points "
          f"(rank {rank} of {len(shares)}, league avg {shares.mean()*100:.1f}%)")


# ============================================================
# SECTION 4: KEY PLAYERS, HOT/COLD, AVAILABILITY
# ============================================================
HOT_COLD_THRESHOLD = 0.15   # 15% above/below recent level


def key_players_form(team_code, players, min_mpg=15, min_games=10, min_recent=3):
    """Last-10 vs season averages, plus hot/cold (last 3 vs last 10).
    Hot/cold separates 'playing better/worse' from 'playing more/less'.
    Only includes regulars who are ACTIVE now:
      - at least min_games games for this team, averaging min_mpg+ minutes
      - played in at least min_recent of the team's last 10 games"""
    p = players[(players["TEAM"] == team_code) & (players["MIN"] > 0)].copy()
    p["GAME_DATE"] = pd.to_datetime(p["GAME_DATE"])
    p["PRA"] = p["PTS"] + p["REB"] + p["AST"]
    p = p.sort_values("GAME_DATE")

    # The team's 10 most recent games
    team_rows = players[players["TEAM"] == team_code].copy()
    team_rows["GAME_DATE"] = pd.to_datetime(team_rows["GAME_DATE"])
    team_last10 = set(
        team_rows.drop_duplicates("GAME_ID").sort_values("GAME_DATE")["GAME_ID"].tail(10)
    )

    season = player_season_table(team_code, players)
    candidates = season[(season["MPG"] >= min_mpg) & (season["GP"] >= min_games)].index

    def pct_change(new, old):
        return (new - old) / old if old else 0

    rows = []
    for name in candidates:
        g = p[p["PLAYER"] == name]
        recent_apps = g["GAME_ID"].isin(team_last10).sum()
        if recent_apps < min_recent:
            continue  # not active lately: hot/cold wouldn't mean anything

        last10, last3 = g.tail(10), g.tail(3)

        # Production (per game)
        l10_pra, l3_pra = last10["PRA"].mean(), last3["PRA"].mean()
        # Minutes (per game)
        l10_min, l3_min = last10["MIN"].mean(), last3["MIN"].mean()
        # Production per minute (total production / total minutes)
        l10_rate = last10["PRA"].sum() / last10["MIN"].sum()
        l3_rate = last3["PRA"].sum() / last3["MIN"].sum()

        change = pct_change(l3_pra, l10_pra)
        min_change = pct_change(l3_min, l10_min)
        rate_change = pct_change(l3_rate, l10_rate)

        t = HOT_COLD_THRESHOLD
        if change >= t:
            # Producing more: is it efficiency, or just more minutes?
            status = "⏱️ More minutes" if (min_change >= t and rate_change < t) else "🔥 Hot"
        elif change <= -t:
            # Producing less: is it efficiency, or just fewer minutes?
            status = "⏱️ Fewer minutes" if (min_change <= -t and rate_change > -t) else "❄️ Cold"
        else:
            status = "Steady"

        rows.append({
            "PLAYER": name,
            "SEASON_PPG": season.loc[name, "PPG"],
            "L10_PTS": last10["PTS"].mean(),
            "L10_REB": last10["REB"].mean(),
            "L10_AST": last10["AST"].mean(),
            "L10_MIN": l10_min,
            "L3_MIN": l3_min,
            "L3_PRA": l3_pra,
            "L10_PRA": l10_pra,
            "CHANGE": change,
            "MIN_CHANGE": min_change,
            "RATE_CHANGE": rate_change,
            "STATUS": status,
        })
    return pd.DataFrame(rows)


def games_missed_by_player(team_code, players):
    """For each player on this team: the team games she was on the roster for,
    the games she played, and the games she missed.

    Counts a game as missed even when ESPN left the player off the box score
    entirely (common for injuries). Missed = team games - games she played.

    Roster window, so trades don't count as missed games:
      - starts at her first game listed with this team
      - ends at the team's last game, unless she later shows up on another
        team (traded/signed elsewhere), then it ends at her last game here"""
    allp = players.copy()
    allp["GAME_DATE"] = pd.to_datetime(allp["GAME_DATE"])
    team_rows = allp[allp["TEAM"] == team_code]
    team_games = team_rows.drop_duplicates("GAME_ID")[["GAME_ID", "GAME_DATE"]].sort_values("GAME_DATE")
    team_last_date = team_games["GAME_DATE"].max()

    result = {}
    for name, rows in team_rows.groupby("PLAYER"):
        start = rows["GAME_DATE"].min()
        last_here = rows["GAME_DATE"].max()
        moved_on = allp[(allp["PLAYER"] == name) & (allp["TEAM"] != team_code)
                        & (allp["GAME_DATE"] > last_here)]
        end = last_here if not moved_on.empty else team_last_date
        new_team = moved_on.sort_values("GAME_DATE")["TEAM"].iloc[0] if not moved_on.empty else None

        window = team_games[(team_games["GAME_DATE"] >= start) & (team_games["GAME_DATE"] <= end)]
        on_team = set(window["GAME_ID"])
        played = set(rows[rows["MIN"] > 0]["GAME_ID"])
        last_played = rows[rows["MIN"] > 0]["GAME_DATE"].max()
        result[name] = {
            "on_team": on_team,
            "played": played,
            "missed": on_team - played,
            "last_played": last_played,
            "new_team": new_team,
        }
    return result, team_games


def availability_table(team_code, players, recent_games=10):
    """How many games each player missed (season and recent), including games
    where she wasn't listed in the box score at all."""
    missed, team_games = games_missed_by_player(team_code, players)
    recent_ids = set(team_games["GAME_ID"].tail(recent_games))

    rows = []
    for name, m in missed.items():
        if not m["missed"]:
            continue
        rows.append({
            "PLAYER": name,
            "GP": len(m["played"]),
            "SAT_OUT": len(m["missed"]),
            "SAT_OUT_RECENT": len(m["missed"] & recent_ids),
            "LAST_PLAYED": m["last_played"],
            "NEW_TEAM": m["new_team"],
            # Played at least one of the team's last N games?
            "ACTIVE": len(m["played"] & recent_ids) > 0,
        })
    if not rows:
        return pd.DataFrame()
    agg = pd.DataFrame(rows).set_index("PLAYER")
    return agg.sort_values(["SAT_OUT_RECENT", "SAT_OUT"], ascending=False)


def print_key_players(team_code, players):
    form = key_players_form(team_code, players)
    print(f"\n=== KEY PLAYERS: {team_code} (last 10 games, active regulars with 15+ minutes) ===")
    if form.empty:
        print("  No active regulars found.")
        return
    print(f"  {'Player':<24}{'Season PPG':>11}{'L10 PTS':>9}{'L10 REB':>9}{'L10 AST':>9}{'L10 MIN':>9}")
    for _, r in form.iterrows():
        print(f"  {r['PLAYER']:<24}{r['SEASON_PPG']:>11.1f}{r['L10_PTS']:>9.1f}{r['L10_REB']:>9.1f}"
              f"{r['L10_AST']:>9.1f}{r['L10_MIN']:>9.1f}")

    print(f"\n=== HOT AND COLD: {team_code} (last 3 vs last 10 games) ===")
    print(f"  {'Player':<24}{'Production':>14}{'Minutes':>14}{'Per minute':>12}   Status")
    for _, r in form.sort_values("CHANGE", ascending=False).iterrows():
        prod = f"{r['L3_PRA']:.1f} ({r['CHANGE']*100:+.0f}%)"
        mins = f"{r['L3_MIN']:.1f} ({r['MIN_CHANGE']*100:+.0f}%)"
        rate = f"{r['RATE_CHANGE']*100:+.0f}%"
        print(f"  {r['PLAYER']:<24}{prod:>14}{mins:>14}{rate:>12}   {r['STATUS']}")
    print("  Production = points + rebounds + assists. Per minute = production per minute played.")


def print_availability(team_code, players):
    """Three groups, so long-gone players don't clutter the injury list:
      1. Active players (played in the last 10) and the games they missed
      2. Out lately: still with the team in the data, but no game in the last 10
         (long-term injury, or released; the roster check will tell these apart)
      3. Moved to another team during the season"""
    a = availability_table(team_code, players)
    print(f"\n=== AVAILABILITY: {team_code} (games missed) ===")
    if a.empty:
        print("  No players missed a game this season.")
        return

    def fmt_date(d):
        return d.strftime("%b %d") if pd.notna(d) else "never"

    moved = a[a["NEW_TEAM"].notna()]
    stayed = a[a["NEW_TEAM"].isna()]
    active = stayed[stayed["ACTIVE"]]
    out_lately = stayed[~stayed["ACTIVE"]]

    print("  Active players (played in the last 10 games):")
    if active.empty:
        print("    None missed a game.")
    else:
        print(f"    {'Player':<24}{'Played':>8}{'Missed':>8}{'Last 10':>9}")
        for name, r in active.iterrows():
            print(f"    {name:<24}{int(r['GP']):>8}{int(r['SAT_OUT']):>8}{int(r['SAT_OUT_RECENT']):>9}")

    if not out_lately.empty:
        print("\n  Out lately (no game in the last 10: long-term injury or released):")
        for name, r in out_lately.sort_values("LAST_PLAYED", ascending=False).iterrows():
            print(f"    {name:<24} last played {fmt_date(r['LAST_PLAYED'])}  ({int(r['GP'])} games played)")

    if not moved.empty:
        print("\n  Moved to another team during the season:")
        for name, r in moved.iterrows():
            print(f"    {name:<24} last played here {fmt_date(r['LAST_PLAYED'])}, now {r['NEW_TEAM']}"
                  f"  (missed {int(r['SAT_OUT'])} games while here)")

    print("  Missed = team games she didn't play, including games she wasn't listed in the box score.")
    print("  The data doesn't say why (injury, rest, or coach's decision).")


# ============================================================
# SECTION 5: DEFENSE BY POSITION
# ============================================================
def position_group(pos):
    """Group listed positions: G -> Guards, C -> Bigs, everything else -> Wings."""
    pos = str(pos).upper()
    if pos.startswith("G"):
        return "Guards"
    if pos.startswith("C"):
        return "Bigs"
    return "Wings"


def defense_by_position_table(players, games):
    """Points per 100 possessions each defense allows to guards, wings, and bigs."""
    p = players[players["MIN"] > 0].copy()

    # Which team was defending each player? Map OPP_TEAM_ID -> team code.
    p["TEAM_ID_STR"] = p["TEAM_ID"].astype(str).str.replace(r"\.0$", "", regex=True)
    p["OPP_ID_STR"] = p["OPP_TEAM_ID"].astype(str).str.replace(r"\.0$", "", regex=True)
    id_to_team = p.drop_duplicates("TEAM_ID_STR").set_index("TEAM_ID_STR")["TEAM"]
    p["DEFENSE"] = p["OPP_ID_STR"].map(id_to_team)
    p = p[p["DEFENSE"].notna()]
    p["GROUP"] = p["POSITION"].apply(position_group)

    agg = (
        p.groupby(["DEFENSE", "GROUP"])[["PTS", "FGM", "FGA", "FG3M"]]
        .sum()
        .reset_index()
    )

    # Possessions each team's defense faced over the season
    poss = games.groupby("TEAM")["POSS"].sum()
    agg["POSS"] = agg["DEFENSE"].map(poss)
    agg["PTS_PER100"] = 100 * agg["PTS"] / agg["POSS"]
    agg["EFG"] = (agg["FGM"] + 0.5 * agg["FG3M"]) / agg["FGA"]

    # League average for each position group
    league = agg.groupby("GROUP")[["PTS", "POSS", "FGM", "FG3M", "FGA"]].sum()
    league_pts100 = 100 * league["PTS"] / league["POSS"]
    league_efg = (league["FGM"] + 0.5 * league["FG3M"]) / league["FGA"]

    agg["VS_LEAGUE"] = agg["PTS_PER100"] / agg["GROUP"].map(league_pts100) - 1
    # Rank within each group: 1 = allows the fewest points (best defense)
    agg["RANK"] = agg.groupby("GROUP")["PTS_PER100"].rank(ascending=True, method="min").astype(int)
    return agg, league_pts100, league_efg


def print_defense_by_position(team_code, players, games):
    agg, league_pts100, league_efg = defense_by_position_table(players, games)
    t = agg[agg["DEFENSE"] == team_code].set_index("GROUP")
    n = agg["DEFENSE"].nunique()

    print(f"\n=== DEFENSE BY POSITION: {team_code} (what opponents score against them) ===")
    print(f"  {'Group':<8}{'Pts/100':>9}{'League':>9}{'vs avg':>9}{'eFG%':>8}{'Lg eFG%':>9}   Rank")
    for group in ["Guards", "Wings", "Bigs"]:
        if group not in t.index:
            continue
        r = t.loc[group]
        print(f"  {group:<8}{r['PTS_PER100']:>9.1f}{league_pts100[group]:>9.1f}"
              f"{r['VS_LEAGUE']*100:>+8.0f}%{r['EFG']*100:>7.1f}%{league_efg[group]*100:>8.1f}%"
              f"   {int(r['RANK'])} of {n}")
    print("  Rank 1 = allows the fewest points to that group. Positions are ESPN's listed positions (G, F, C).")


# ============================================================
# SECTION 6: WHO STEPS UP WHEN A STARTER SITS
# ============================================================
def steps_up_table(team_code, players, min_out_games=3, min_teammate_games=2, top_n=3):
    """For each main starter who missed games, how teammates' points and minutes change."""
    p = players[players["TEAM"] == team_code].copy()
    team_games = p["GAME_ID"].unique()
    season = player_season_table(team_code, players)

    # Main starters: started at least half of the team's games
    starters = season[season["GS"] >= len(team_games) / 2].index

    missed, _ = games_missed_by_player(team_code, players)

    results = []
    for star in starters:
        played_ids = missed[star]["played"]
        out_ids = missed[star]["missed"]
        if len(out_ids) < min_out_games:
            continue

        teammates = p[(p["PLAYER"] != star) & (p["MIN"] > 0)]
        with_star = teammates[teammates["GAME_ID"].isin(played_ids)]
        without_star = teammates[teammates["GAME_ID"].isin(out_ids)]

        w = with_star.groupby("PLAYER").agg(GP_W=("GAME_ID", "nunique"), PTS_W=("PTS", "mean"), MIN_W=("MIN", "mean"))
        wo = without_star.groupby("PLAYER").agg(GP_WO=("GAME_ID", "nunique"), PTS_WO=("PTS", "mean"), MIN_WO=("MIN", "mean"))
        both = w.join(wo, how="inner")
        both = both[(both["GP_W"] >= min_teammate_games) & (both["GP_WO"] >= min_teammate_games)]
        both["PTS_CHANGE"] = both["PTS_WO"] - both["PTS_W"]
        both["MIN_CHANGE"] = both["MIN_WO"] - both["MIN_W"]

        results.append({
            "STARTER": star,
            "GAMES_OUT": len(out_ids),
            "TOP": both.sort_values("PTS_CHANGE", ascending=False).head(top_n),
        })
    return results


def print_steps_up(team_code, players):
    results = steps_up_table(team_code, players)
    print(f"\n=== WHO STEPS UP WHEN A STARTER SITS: {team_code} ===")
    if not results:
        print("  No main starter missed 3+ games.")
        return
    for r in results:
        print(f"  When {r['STARTER']} sat out ({r['GAMES_OUT']} games):")
        if r["TOP"].empty:
            print("    Not enough shared games to compare.")
            continue
        for name, t in r["TOP"].iterrows():
            print(f"    {name:<24}{t['PTS_CHANGE']:>+6.1f} pts  {t['MIN_CHANGE']:>+6.1f} min"
                  f"   ({t['PTS_W']:.1f} -> {t['PTS_WO']:.1f} pts, {int(t['GP_WO'])} games without)")
    print("  Small samples: a few games can swing these numbers, so treat them as hints, not certainties.")



# ============================================================
# SECTION 7: HEAD-TO-HEAD VS THE TEAM THE REPORT IS FOR
# ============================================================
H2H_TEAM = "ATL"   # default team the report is prepared for (change with a 2nd argument)


def print_head_to_head(team_code, games, players, summary, vs=H2H_TEAM):
    print(f"\n=== HEAD-TO-HEAD: {team_code} vs {vs} ({SEASON} regular season) ===")
    if team_code == vs:
        print(f"  This report is about {vs}, so there's no head-to-head section.")
        return

    h2h = games[(games["TEAM"] == team_code) & (games["OPP_TEAM"] == vs)].sort_values("GAME_DATE")
    if h2h.empty:
        print(f"  {team_code} and {vs} didn't play each other this season.")
        return

    # 1. Game-by-game results (from the scouted team's point of view)
    wins = int(h2h["WIN"].sum())
    print(f"  Series: {team_code} {wins}-{len(h2h) - wins}")
    for _, g in h2h.iterrows():
        where = "home" if g["HOME_AWAY"] == "HOME" else "away"
        result = "W" if g["WIN"] else "L"
        print(f"    {g['GAME_DATE'].strftime('%b %d')}  ({where})  {team_code} {int(g['PTS'])} - "
              f"{vs} {int(g['OPP_PTS'])}   {result}")

    # 2. Ratings in these games vs the season
    off_h2h = 100 * h2h["PTS"].sum() / h2h["POSS"].sum()
    def_h2h = 100 * h2h["OPP_PTS"].sum() / h2h["POSS"].sum()
    season = summary.loc[team_code]
    print(f"\n  {'':<20}{'vs ' + vs:>10}{'Season':>10}")
    print(f"  {'Off rating':<20}{off_h2h:>10.1f}{season['OFF_RTG']:>10.1f}")
    print(f"  {'Def rating':<20}{def_h2h:>10.1f}{season['DEF_RTG']:>10.1f}")

    # 3. Players vs this opponent compared with their season scoring
    h2h_ids = set(h2h["GAME_ID"])
    p = players[(players["TEAM"] == team_code) & (players["MIN"] > 0)]
    vs_games = p[p["GAME_ID"].isin(h2h_ids)]
    vs_avg = vs_games.groupby("PLAYER").agg(GP=("GAME_ID", "nunique"), PTS=("PTS", "mean"), MIN=("MIN", "mean"))
    vs_avg = vs_avg[vs_avg["GP"] >= 2]

    season_tbl = player_season_table(team_code, players)
    vs_avg = vs_avg.join(season_tbl[["PPG", "MPG"]], how="inner")
    vs_avg = vs_avg[vs_avg["MPG"] >= 15]
    vs_avg["DIFF"] = vs_avg["PTS"] - vs_avg["PPG"]

    if not vs_avg.empty:
        print(f"\n  Players vs {vs} (2+ games, 15+ minutes a game):")
        print(f"    {'Player':<24}{'GP':>4}{'PPG vs ' + vs:>12}{'Season PPG':>12}{'Diff':>8}")
        for name, r in vs_avg.sort_values("DIFF", ascending=False).iterrows():
            print(f"    {name:<24}{int(r['GP']):>4}{r['PTS']:>12.1f}{r['PPG']:>12.1f}{r['DIFF']:>+8.1f}")

    print(f"  Only {len(h2h)} games: useful context, not a prediction.")



# ============================================================
# SECTION 8: ROSTER CHECK (ESPN's current roster vs the box scores)
# ============================================================
ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/wnba"


def normalize_name(name):
    """Make names comparable across sources: 'Raquel Carrera' == 'raquel carrera',
    accents removed, periods and apostrophes dropped."""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return " ".join(s.lower().replace(".", "").replace("'", "").split())


@lru_cache(maxsize=None)   # fetch each team's roster once per run
def fetch_espn_roster(team_code):
    """Current roster from ESPN as a DataFrame, or None if the team isn't listed.
    Raises requests errors if ESPN can't be reached."""
    teams = requests.get(f"{ESPN_BASE}/teams", timeout=15).json()
    team_list = teams["sports"][0]["leagues"][0]["teams"]
    ids = {t["team"]["abbreviation"]: t["team"]["id"] for t in team_list}
    if team_code not in ids:
        return None

    roster = requests.get(f"{ESPN_BASE}/teams/{ids[team_code]}/roster", timeout=15).json()
    rows = []
    for a in roster.get("athletes", []):
        injuries = a.get("injuries") or []
        injury = ""
        if injuries:
            inj = injuries[0]
            injury = inj.get("status") or inj.get("type", {}).get("description", "") or "listed"
        rows.append({
            "PLAYER": a.get("displayName", "?"),
            "KEY": normalize_name(a.get("displayName", "")),
            "POS": a.get("position", {}).get("abbreviation", "?"),
            "EXPERIENCE": a.get("experience", {}).get("years"),
            "INJURY": injury,
        })
    return pd.DataFrame(rows)


def roster_check_data(team_code, players):
    """Compare ESPN's current roster with the box scores. Returns a dict for printing or the report page."""
    try:
        roster = fetch_espn_roster(team_code)
    except requests.RequestException as e:
        return {"error": f"Couldn't reach ESPN ({e.__class__.__name__}), so no roster check this run."}
    if roster is None:
        return {"error": f"{team_code} isn't in ESPN's current team list (for example, a team that relocated), "
                         "so there's no current roster to compare against."}

    missed, team_games = games_missed_by_player(team_code, players)
    allp = players.copy()
    allp["KEY"] = allp["PLAYER"].apply(normalize_name)
    played_here = {normalize_name(n): n for n, m in missed.items() if m["played"]}
    moved_keys = {normalize_name(n) for n, m in missed.items() if m["new_team"]}
    roster_keys = set(roster["KEY"])

    # 1. On the roster, but never played for this team this season
    new_rows = []
    for _, r in roster[~roster["KEY"].isin(played_here)].iterrows():
        other = allp[(allp["KEY"] == r["KEY"]) & (allp["MIN"] > 0)]
        if not other.empty:
            note = f"played for {other['TEAM'].iloc[-1]} this season (new arrival)"
        else:
            exp = r["EXPERIENCE"]
            exp_txt = f"{exp} yrs WNBA experience" if exp is not None else "experience unknown"
            note = f"no {SEASON} WNBA games ({exp_txt}): rookie, injured all season, or signed late"
        new_rows.append((r["PLAYER"], r["POS"], note))

    # 2. Played this season, but not on the roster anymore (trades are shown in Availability)
    gone = [name for key, name in played_here.items() if key not in roster_keys and key not in moved_keys]
    gone = [(n, len(missed[n]["played"]), missed[n]["last_played"])
            for n in sorted(gone, key=lambda n: missed[n]["last_played"], reverse=True)]

    # 3. Out lately, but still on the roster -> injury, not a release
    recent_ids = set(team_games["GAME_ID"].tail(10))
    still_here = [(name, m["last_played"]) for name, m in missed.items()
                  if m["played"] and not (m["played"] & recent_ids) and not m["new_team"]
                  and normalize_name(name) in roster_keys]

    # 4. ESPN injury notes
    hurt = [(r["PLAYER"], r["INJURY"]) for _, r in roster[roster["INJURY"] != ""].iterrows()]
    return {"error": None, "n_roster": len(roster), "n_played": len(played_here),
            "new": new_rows, "gone": gone, "still_here": still_here, "hurt": hurt}


def print_roster_check(team_code, players):
    print(f"\n=== ROSTER CHECK: {team_code} (ESPN's current roster vs {SEASON} box scores) ===")
    d = roster_check_data(team_code, players)
    if d["error"]:
        print(f"  {d['error']}")
        return
    print(f"  ESPN lists {d['n_roster']} players. Played for {team_code} this season: {d['n_played']}.")
    if d["new"]:
        print("\n  On the roster, but no games for this team in the data:")
        for name, pos, note in d["new"]:
            print(f"    {name:<26}{pos:<4}{note}")
    if d["gone"]:
        print("\n  Played this season, but not on the current roster (released or left):")
        for name, gp, last in d["gone"]:
            print(f"    {name:<26}{gp} games, last played {last.strftime('%b %d')}")
    if d["still_here"]:
        print("\n  No game in the last 10, but still on the roster (likely injury, not a release):")
        for name, last in d["still_here"]:
            print(f"    {name:<26}last played {last.strftime('%b %d')}")
    if d["hurt"]:
        print("\n  ESPN injury list:")
        for name, inj in d["hurt"]:
            print(f"    {name:<26}{inj}")
    print("  ESPN's roster is live, so in the offseason it can change as players sign or leave.")


# ============================================================
# SECTION 9: SHOT SELECTION (from play-by-play shot locations)
# ============================================================
PBP_FILE = f"pbp_{SEASON}.csv"
PBP_PLAYERS_FILE = f"pbp_players_{SEASON}.csv"

# ESPN shot coordinates are in feet: x runs across the court (0-50),
# y is the distance out from the basket line. Found with explore_shots.py:
# the basket sits at about x=25, y=0.5 (matches the text distances within 0.4 ft).
BASKET_X, BASKET_Y = 25.0, 0.5
CORNER_Y_MAX = 9      # threes taken this close to the baseline count as corner threes
ZONES = ["At the rim", "Paint (non-rim)", "Mid-range", "Corner 3", "Above-the-break 3"]


def shot_zone(row):
    if row["IS_THREE"]:
        return "Corner 3" if row["Y"] <= CORNER_Y_MAX else "Above-the-break 3"
    d = row["FEET"]
    if d < 4:
        return "At the rim"
    if d < 14:
        return "Paint (non-rim)"
    return "Mid-range"


_SHOTS_CACHE = {}


def load_shots(games):
    key = len(games)
    if key not in _SHOTS_CACHE:
        _SHOTS_CACHE[key] = _load_shots(games)
    return _SHOTS_CACHE[key]


def _load_shots(games):
    """Every field goal attempt in the season's games (no free throws), with team,
    opponent, zone and points. Returns None if the play-by-play hasn't been synced."""
    if not (os.path.exists(PBP_FILE) and os.path.exists(PBP_PLAYERS_FILE)):
        return None
    game_ids = set(games["GAME_ID"].astype(str))
    pbp = pd.read_csv(PBP_FILE, dtype={"GAME_ID": str, "TEAM_ID": str, "P1_ID": str}, low_memory=False)
    pbp = pbp[pbp["GAME_ID"].isin(game_ids)]
    shots = pbp[(pbp["SHOOTING"].astype(str) == "True")
                & (~pbp["TYPE"].str.contains("Free Throw", na=False))].copy()

    # Team codes: ESPN team id -> code, and each team's opponent in that game
    rost = pd.read_csv(PBP_PLAYERS_FILE, dtype=str)[["GAME_ID", "TEAM_ID", "TEAM"]].drop_duplicates()
    id_to_team = rost.drop_duplicates("TEAM_ID").set_index("TEAM_ID")["TEAM"]
    shots["TEAM"] = shots["TEAM_ID"].map(id_to_team)
    pairs = rost[["GAME_ID", "TEAM"]].drop_duplicates()
    pairs = pairs.merge(pairs, on="GAME_ID", suffixes=("", "_OPP"))
    pairs = pairs[pairs["TEAM"] != pairs["TEAM_OPP"]].rename(columns={"TEAM_OPP": "OPP"})
    shots = shots.merge(pairs, on=["GAME_ID", "TEAM"], how="inner")

    # Distance: the text's distance when it has one, otherwise from the coordinates
    text_feet = shots["TEXT"].str.extract(r"(\d+)-foot", expand=False).astype(float)
    coord_feet = ((shots["X"] - BASKET_X) ** 2 + (shots["Y"] - BASKET_Y) ** 2) ** 0.5
    shots["FEET"] = text_feet.fillna(coord_feet)
    shots["IS_THREE"] = shots["TEXT"].str.contains("three point", case=False, na=False)
    shots["MADE"] = shots["SCORING"].astype(str) == "True"
    shots["PTS"] = shots["MADE"] * (2 + shots["IS_THREE"].astype(int))
    shots["ZONE"] = shots.apply(shot_zone, axis=1)
    return shots


def zone_table(shots, side):
    """Shot profile by zone for every team. side = 'TEAM' (their shots) or 'OPP' (shots against them)."""
    g = shots.groupby([side, "ZONE"]).agg(FGA=("MADE", "size"), FGM=("MADE", "sum"), PTS=("PTS", "sum"))
    g = g.reset_index()
    g["SHARE"] = g["FGA"] / g.groupby(side)["FGA"].transform("sum")
    g["FG_PCT"] = g["FGM"] / g["FGA"]
    g["PPS"] = g["PTS"] / g["FGA"]
    league = shots.groupby("ZONE").agg(FGA=("MADE", "size"), FGM=("MADE", "sum"), PTS=("PTS", "sum"))
    league["SHARE"] = league["FGA"] / league["FGA"].sum()
    league["FG_PCT"] = league["FGM"] / league["FGA"]
    league["PPS"] = league["PTS"] / league["FGA"]
    return g, league


def print_zone_block(title, team_code, table, league, side):
    t = table[table[side] == team_code].set_index("ZONE")
    print(f"  {title}")
    print(f"    {'Zone':<20}{'Share':>8}{'League':>8}{'FG%':>8}{'League':>8}{'Pts/shot':>10}")
    for z in ZONES:
        if z not in t.index:
            continue
        r, lg = t.loc[z], league.loc[z]
        print(f"    {z:<20}{r['SHARE']*100:>7.1f}%{lg['SHARE']*100:>7.1f}%{r['FG_PCT']*100:>7.1f}%"
              f"{lg['FG_PCT']*100:>7.1f}%{r['PPS']:>10.2f}")


def print_shot_selection(team_code, games, shots):
    print(f"\n=== SHOT SELECTION: {team_code} (where shots come from, free throws not included) ===")
    if shots is None:
        print("  No play-by-play data found. Run sync_pbp.py first.")
        return

    # Data check: do play-by-play shots match the box score's field goal attempts?
    team_games = games[games["TEAM"] == team_code]
    pbp_fga = (shots["TEAM"] == team_code).sum()
    box_fga = int(team_games[team_games["GAME_ID"].astype(str).isin(set(shots["GAME_ID"]))]["FGA"].sum())
    covered = shots[shots["TEAM"] == team_code]["GAME_ID"].nunique()
    print(f"  Based on {covered} of {len(team_games)} games with play-by-play. "
          f"Shots found: {pbp_fga:,} vs {box_fga:,} in the box scores.")

    off, league = zone_table(shots, "TEAM")
    dfn, _ = zone_table(shots, "OPP")
    print_zone_block("Offense (their shots):", team_code, off, league, "TEAM")
    print_zone_block("Defense (opponents' shots against them):", team_code, dfn, league, "OPP")
    print("  Share = percent of all their shots from that zone. Pts/shot = points per shot from that zone.")
    print("  Rim = under 4 ft. Paint = 4-14 ft. Mid-range = longer twos. Corner 3 is approximate.")


# ============================================================
# SECTION 10: PLAYER PROJECTIONS (PropTensor WNBA models)
# ============================================================
_PROJECTION_CACHE = {}


def projections_data(team_code, opponent, players):
    """Projected PTS/REB/AST for the active regulars. Returns (rows, out_now, error)."""
    key = (team_code, opponent)
    if key in _PROJECTION_CACHE:
        return _PROJECTION_CACHE[key]
    import projections as pj   # only loaded when needed

    missing = pj.missing_files()
    if missing:
        result = ([], set(), f"Model files not found: {', '.join(missing)}. "
                             "Copy them from D:\\proptensor\\ml_engine into this folder.")
        _PROJECTION_CACHE[key] = result
        return result

    # Who to project: the active regulars from Key Players, minus anyone ESPN lists as Out
    form = key_players_form(team_code, players)
    out_now = set()
    try:
        roster = fetch_espn_roster(team_code)
        if roster is not None:
            out_now = set(roster[roster["INJURY"].str.lower() == "out"]["PLAYER"])
    except requests.RequestException:
        pass

    rows = []
    if not form.empty:
        ctx = pj.load_context()
        for name in form["PLAYER"]:
            if name in out_now:
                continue
            p = pj.project_neutral(ctx, name, opponent)
            if p:
                rows.append((name, p))
    rows.sort(key=lambda r: r[1]["PTS"], reverse=True)
    result = (rows, out_now, None if rows else "No active regulars to project.")
    _PROJECTION_CACHE[key] = result
    return result


PROJECTION_NOTE = ("Model: PropTensor WNBA models, built from each player's recent games and the opponent's defense. "
                   "Average miss on points: about +/-4.5. Home and away are averaged; assumes 1 day of rest.")


def print_projections(team_code, opponent, players):
    print(f"\n=== PROJECTIONS: {team_code} vs {opponent} (next game) ===")
    rows, out_now, error = projections_data(team_code, opponent, players)
    if error:
        print(f"  {error}")
        return
    print(f"  {'Player':<24}{'PTS':>7}{'REB':>7}{'AST':>7}")
    for name, p in rows:
        print(f"  {name:<24}{p['PTS']:>7.1f}{p['REB']:>7.1f}{p['AST']:>7.1f}")
    if out_now:
        print(f"  Not projected (listed Out by ESPN): {', '.join(sorted(out_now))}")
    print("  Model: PropTensor WNBA models, built from each player's recent games and the opponent's defense.")
    print("  Average miss on points: about +/-4.5. Home and away are averaged; assumes 1 day of rest.")


# ============================================================
# KEY FACTS (picked by code, so the AI summary only has to write, not analyze)
# ============================================================
FACTOR_LABELS = {
    # column: (plain-English label, side of the ball)
    "EFG": ("shooting efficiency (eFG%, higher is better)", "offense"),
    "TOV_PCT": ("turnovers: share of their possessions that end in a turnover (lower is better)", "offense"),
    "ORB_PCT": ("offensive rebounding: share of their own misses they grab back", "offense"),
    "FT_RATE": ("getting to the free throw line: free throws made per shot", "offense"),
    "OPP_EFG": ("shooting efficiency they allow (eFG%, lower is better)", "defense"),
    "OPP_TOV_PCT": ("forcing turnovers: share of opponent possessions that end in a turnover", "defense"),
    "DRB_PCT": ("defensive rebounding: share of opponents' misses they grab", "defense"),
    "OPP_FT_RATE": ("free throws they allow: opponent free throws made per shot (lower is better)", "defense"),
    "THREE_PCT": ("3-point shooting %", "offense"),
    "FT_PCT": ("free throw shooting %", "offense"),
}


# What each weakness means for the other team (so the AI doesn't have to guess the tactic)
WEAKNESS_MEANING = {
    "EFG": "{opp} can sit back and make them prove they can shoot.",
    "TOV_PCT": "{opp} should pressure the ball: they already turn it over a lot.",
    "ORB_PCT": "{opp} can send fewer players to the offensive glass and get back on defense.",
    "FT_RATE": "{opp} can defend aggressively without much risk of fouling them to the line.",
    "OPP_EFG": "{opp} should take its normal good shots: this defense allows efficient shooting.",
    "OPP_TOV_PCT": "{opp} can play its offense with less risk: this defense rarely creates turnovers.",
    "DRB_PCT": "{opp} should crash the offensive glass: they give up second chances.",
    "OPP_FT_RATE": "{opp} should attack the rim to draw fouls: they send opponents to the line a lot.",
    "THREE_PCT": "{opp} can sag off and give up threes: they don't make many.",
    "FT_PCT": "{opp} can foul late in games: they miss free throws.",
}


def build_key_facts(team_code, opponent, games, players, summary, factors, shots):
    """A short list of clearly labeled facts: what stands out about this team."""
    facts = []
    s = summary.loc[team_code]
    n = len(summary)
    facts.append(f"{team_code} record: {int(s['W'])}-{int(s['L'])}. Net rating {s['NET_RTG']:.1f}, "
                 f"rank {int(s['NET_RANK'])} of {n}.")

    # Four factors and shooting: top 3 = strength, bottom 3 = weakness
    f = factors.loc[team_code]
    for col, (label, side) in FACTOR_LABELS.items():
        rank = int(f[f"{col}_RANK"])
        value = f"{f[col]*100:.1f}%"
        if rank <= 3:
            facts.append(f"STRENGTH ({team_code} {side}): {label} {value}, rank {rank} of {n}.")
        elif rank >= n - 2:
            facts.append(f"WEAKNESS ({team_code} {side}): {label} {value}, rank {rank} of {n}. "
                         f"What it means: {WEAKNESS_MEANING[col].format(opp=opponent)}")

    # Shot zones: where opponents shoot best against them, and their own biggest habit
    if shots is not None:
        dfn, league = zone_table(shots, "OPP")
        d = dfn[dfn["OPP"] == team_code].set_index("ZONE")
        d["GAP"] = d["FG_PCT"] - league["FG_PCT"]
        worst = d["GAP"].idxmax()
        facts.append(f"WEAKNESS ({team_code} defense): opponents shoot {d.loc[worst, 'FG_PCT']*100:.1f}% "
                     f"from {worst} vs league {league.loc[worst, 'FG_PCT']*100:.1f}% (higher than the league is bad for {team_code}). "
                     f"What it means: {opponent} should look for shots from {worst}.")
        off, _ = zone_table(shots, "TEAM")
        o = off[off["TEAM"] == team_code].set_index("ZONE")
        o["GAP"] = o["SHARE"] - league["SHARE"]
        most, least = o["GAP"].idxmax(), o["GAP"].idxmin()
        facts.append(f"STYLE ({team_code} offense): takes {o.loc[most, 'SHARE']*100:.1f}% of shots from {most} "
                     f"(league {league.loc[most, 'SHARE']*100:.1f}%) and {o.loc[least, 'SHARE']*100:.1f}% from {least} "
                     f"(league {league.loc[least, 'SHARE']*100:.1f}%).")

    # Hot and cold players (last 3 games vs last 10)
    form = key_players_form(team_code, players)
    for _, r in form.iterrows():
        if "Hot" in r["STATUS"] or "Cold" in r["STATUS"]:
            word = "HOT" if "Hot" in r["STATUS"] else "COLD"
            facts.append(f"{word}: {r['PLAYER']}, points + rebounds + assists {r['CHANGE']*100:+.0f}% "
                         f"in her last 3 games vs her last 10. Season scoring {r['SEASON_PPG']:.1f} points a game.")

    # Who is out right now
    try:
        roster = fetch_espn_roster(team_code)
        if roster is not None:
            out = roster[roster["INJURY"].str.lower() == "out"]["PLAYER"].tolist()
            if out:
                facts.append(f"OUT (ESPN injury list): {', '.join(out)}.")
    except requests.RequestException:
        pass

    # Head-to-head (small sample)
    h2h = games[(games["TEAM"] == team_code) & (games["OPP_TEAM"] == opponent)]
    if len(h2h):
        w = int(h2h["WIN"].sum())
        facts.append(f"HEAD-TO-HEAD vs {opponent}: {team_code} went {w}-{len(h2h) - w} "
                     f"(only {len(h2h)} games, context only).")
    return facts


# ============================================================
# RUN
# ============================================================
if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    team_code = (args[0] if len(args) > 0 else "NY").upper()
    opponent = (args[1] if len(args) > 1 else H2H_TEAM).upper()   # the team the report is for

    players = add_starter_flags(load_player_games())
    games = build_team_games(players)
    summary = team_season_summary(games)

    if team_code not in summary.index:
        print(f"Unknown team '{team_code}'. Teams: {', '.join(sorted(summary.index))}")
        sys.exit(1)
    if opponent not in summary.index:
        print(f"Unknown team '{opponent}'. Teams: {', '.join(sorted(summary.index))}")
        sys.exit(1)

    # Build the whole report into a buffer first, so the AI summary can read it
    import io
    from contextlib import redirect_stdout
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        print_snapshot(team_snapshot(team_code, games, summary))
        factors = four_factors_table(games)
        print_four_factors(team_code, factors)
        print_rotation(team_code, players)
        print_key_players(team_code, players)
        print_availability(team_code, players)
        print_defense_by_position(team_code, players, games)
        print_steps_up(team_code, players)
        print_head_to_head(team_code, games, players, summary, vs=opponent)
        print_shot_selection(team_code, games, load_shots(games))
        print_projections(team_code, opponent, players)
        print_roster_check(team_code, players)
    report_text = buffer.getvalue()

    # Summary on top: key facts picked by code, written up by AI unless --no-ai
    facts = build_key_facts(team_code, opponent, games, players, summary, factors, load_shots(games))
    print(f"\n=== SUMMARY: {team_code} (prepared for {opponent}) ===")
    text, extra = None, None
    summary_lines = []   # what the summary says, saved for the report page
    if "--no-ai" not in sys.argv:
        from summary import write_summary
        text, extra = write_summary(facts, report_text, team_code, opponent)
    if text is None:
        # No AI: show the key facts as they are (free, and exactly what the code found)
        for f in facts:
            print(f"  - {f}")
            summary_lines.append(f"- {f}")
        if extra:
            print(f"  ({extra})")
            summary_lines.append(f"({extra})")
    else:
        print(text)
        if extra:
            print(f"\n  Check: these numbers in the summary aren't in the key facts: {', '.join(extra)}")
        else:
            print("\n  Check: every number in this summary matches the key facts.")
        print("  Written by AI from key facts picked by code.")
        summary_lines.append(text)
        summary_lines.append("Check: every number matches the key facts picked by code." if not extra
                             else f"Check: these numbers aren't in the key facts: {', '.join(extra)}")
        summary_lines.append("Written by AI from key facts picked by code.")
    print(report_text, end="")

    # Shareable page (open it in a browser; Ctrl+P -> Save as PDF)
    if "--html" in sys.argv:
        import report_html
        report_html.sc = sys.modules[__name__]   # reuse this run's data and caches
        path = report_html.build_report_page(team_code, opponent, "\n".join(summary_lines),
                                 games, players, summary, factors, load_shots(games))
        print(f"\nReport page saved: {path}  (open it in Chrome or Edge; Ctrl+P -> Save as PDF)")