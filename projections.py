"""
Player projections for the scouting report, using the PropTensor WNBA models.

The features are built EXACTLY the way PropTensor's run_prediction builds them
for the WNBA (same 21 features, same order, same defaults). If they didn't match
what the models were trained on, the projections would be wrong
(training-serving skew).

Files this needs in the wnba-scouting folder (copied from D:\\proptensor\\ml_engine):
    brain_pts_wnba.pkl, brain_reb_wnba.pkl, brain_ast_wnba.pkl
    wnba_advanced_team_stats.csv, wnba_team_dvp_stats.csv, player_usage_wnba.json
"""
import json
import os
import pickle

import numpy as np
import pandas as pd

DATA_FILE = "wnba_training_data_bdl.csv"
TEAM_STATS_CSV = "wnba_advanced_team_stats.csv"
DVP_CSV = "wnba_team_dvp_stats.csv"
USAGE_JSON = "player_usage_wnba.json"
DEFAULTS = {"DEF_RATING": 95.0, "PACE": 88.0}
FALLBACK_USAGE = 11.0

PROJECTED_STATS = {"pts": "PTS", "reb": "REB", "ast": "AST"}
REQUIRED_FILES = [f"brain_{p}_wnba.pkl" for p in PROJECTED_STATS] + [TEAM_STATS_CSV, DVP_CSV]

WNBA_CONFERENCES = {
    "Eastern": ["ATL", "CHI", "CON", "IND", "NY", "TOR", "WSH"],
    "Western": ["DAL", "GS", "LV", "LA", "MIN", "PHX", "POR", "SEA"],
}
TEAM_TO_CONFERENCE = {t: c for c, teams in WNBA_CONFERENCES.items() for t in teams}

FEATURES = [
    "L10_MIN", "L10_USAGE", "L3_MIN", "L3_USAGE",
    "IS_HOME", "DAYS_REST",
    "OPP_DEF_RATING", "OPP_PACE", "MATCHUP_DVP",
    "MISSING_TEAM_USAGE", "OPP_MISSING_USAGE",
    "PACE_USAGE", "SEASON_GAME_NUM",
    "REST_ADVANTAGE", "OPP_B2B", "CONFERENCE_RIVAL", "OPP_MISS_RATE",
    "PROJ_MIN",
]   # + L10_<stat>, L3_<stat>, VENUE_L10_<stat>


# ---------- same helpers as PropTensor ----------
def normalize_name(n):
    return " ".join(str(n).upper().replace("-", " ").replace("'", "").split())


def parse_minutes(m):
    try:
        if pd.isna(m) or m == "":
            return 0.0
        m = str(m)
        if ":" in m:
            a, b = m.split(":")
            return float(a) + float(b) / 60.0
        return float(m)
    except (ValueError, TypeError):
        return 0.0


def get_dvp_pos(pos_str):
    pos = str(pos_str).upper()
    if "G" in pos:
        return "GUARD_DEF"
    if "C" in pos:
        return "BIG_DEF"
    return "WING_DEF"


def missing_files():
    return [f for f in REQUIRED_FILES if not os.path.exists(f)]


def load_context():
    """Everything the models need, built the same way as PropTensor's load_league_context('WNBA')."""
    df = pd.read_csv(DATA_FILE, low_memory=False)
    df = df.rename(columns={"PLAYER": "PLAYER_NAME"})
    df["IS_HOME"] = (df["HOME_AWAY"] == "HOME").astype(int)
    team_map = df[["TEAM_ID", "TEAM"]].drop_duplicates().set_index("TEAM_ID")["TEAM"].to_dict()
    df["OPPONENT"] = df["OPP_TEAM_ID"].map(team_map)
    df["MIN_NUM"] = pd.to_numeric(df["MIN"], errors="coerce").fillna(0)
    df = df[df["MIN_NUM"] > 0].copy()
    df["_NORM_NAME"] = df["PLAYER_NAME"].apply(normalize_name)
    df["GAME_DATE"] = pd.to_datetime(df["GAME_DATE"])

    team_stats = pd.read_csv(TEAM_STATS_CSV).set_index("TEAM").to_dict("index")
    dvp = pd.read_csv(DVP_CSV).set_index("TEAM").to_dict("index")
    usage = {}
    if os.path.exists(USAGE_JSON):
        with open(USAGE_JSON) as f:
            usage = json.load(f)

    # Each team's most recent rest
    td = df.drop_duplicates(subset=["GAME_DATE", "TEAM"])[["GAME_DATE", "TEAM"]].sort_values(["TEAM", "GAME_DATE"])
    td["PREV"] = td.groupby("TEAM")["GAME_DATE"].shift(1)
    td["REST"] = ((td["GAME_DATE"] - td["PREV"]).dt.days - 1).fillna(5).clip(lower=0, upper=5)
    last_rest = td.sort_values("GAME_DATE").drop_duplicates("TEAM", keep="last").set_index("TEAM")["REST"].to_dict()

    # Opponent miss rate over the last 30 days of data
    recent = df[df["GAME_DATE"] >= df["GAME_DATE"].max() - pd.Timedelta(days=30)]
    sh = recent.groupby("TEAM").agg(FGA=("FGA", "sum"), FGM=("FGM", "sum")).reset_index()
    sh["MISS"] = np.where(sh["FGA"] > 0, (sh["FGA"] - sh["FGM"]) / sh["FGA"], 0.55)
    miss_rate = sh.set_index("TEAM")["MISS"].to_dict()

    brains = {}
    for prop in PROJECTED_STATS:
        with open(f"brain_{prop}_wnba.pkl", "rb") as f:
            brains[prop] = pickle.load(f)

    return {"df": df, "team_stats": team_stats, "dvp": dvp, "usage": usage,
            "last_rest": last_rest, "miss_rate": miss_rate, "brains": brains}


def project_player(ctx, player_name, opponent, is_home, days_rest=1, team_injuries=(), opp_injuries=()):
    """Project PTS, REB, AST for one player. Returns None if she has no history."""
    df = ctx["df"]
    hist = df[df["_NORM_NAME"] == normalize_name(player_name)].copy()
    if hist.empty:
        return None
    hist = hist.sort_values("GAME_DATE", ascending=False)
    hist["MIN_FLOAT"] = hist["MIN"].apply(parse_minutes)
    hist["USAGE_CALC"] = hist["FGA"] + 0.44 * hist["FTA"] + hist["TOV"]

    clean = hist[hist["MIN_FLOAT"] >= 12.0]      # skip injury exits / garbage time
    if len(clean) >= 3:
        hist = clean

    l10_min, l3_min = hist["MIN_FLOAT"].head(10).mean(), hist["MIN_FLOAT"].head(3).mean()
    l10_usage, l3_usage = hist["USAGE_CALC"].head(10).mean(), hist["USAGE_CALC"].head(3).mean()
    season = hist["SEASON"].iloc[0]
    season_game_num = (hist["SEASON"] == season).sum() + 1
    player_team = hist["TEAM"].iloc[0]
    position = hist["POSITION"].iloc[0] if "POSITION" in hist.columns else "F"

    opp = opponent.upper()
    base = ctx["team_stats"].get(opp, DEFAULTS)
    dvp_mult = ctx["dvp"].get(opp, {}).get(get_dvp_pos(position), 1.0)
    missing = sum(ctx["usage"].get(p, FALLBACK_USAGE) for p in team_injuries)
    opp_missing = sum(ctx["usage"].get(p, FALLBACK_USAGE) for p in opp_injuries)
    opp_rest = ctx["last_rest"].get(opp, 2.0)
    rival = 1 if TEAM_TO_CONFERENCE.get(player_team, "") == TEAM_TO_CONFERENCE.get(opp, "") else 0

    out = {}
    for prop, col in PROJECTED_STATS.items():
        l10_stat, l3_stat = hist[col].head(10).mean(), hist[col].head(3).mean()
        venue = hist[hist["IS_HOME"] == is_home]
        venue_l10 = venue[col].head(10).mean() if len(venue) >= 3 else l10_stat

        values = [
            l10_min, l10_usage, l3_min, l3_usage,
            is_home, days_rest,
            base["DEF_RATING"], base["PACE"], dvp_mult,
            missing, opp_missing,
            base["PACE"] * l10_usage, season_game_num,
            days_rest - opp_rest, 1 if opp_rest == 0 else 0, rival, ctx["miss_rate"].get(opp, 0.55),
            l10_min,                       # PROJ_MIN: no override, so last-10 minutes
            l10_stat, l3_stat, venue_l10,
        ]
        cols = FEATURES + [f"L10_{col}", f"L3_{col}", f"VENUE_L10_{col}"]
        payload = pd.DataFrame([values], columns=cols)
        out[col] = float(ctx["brains"][prop].predict(payload)[0])
    out["GAMES"] = len(hist)
    return out


def project_neutral(ctx, player_name, opponent, **kw):
    """Home/away isn't known for 'the next game', so average a home and an away projection."""
    home = project_player(ctx, player_name, opponent, is_home=1, **kw)
    away = project_player(ctx, player_name, opponent, is_home=0, **kw)
    if home is None or away is None:
        return None
    return {k: (home[k] + away[k]) / 2 for k in home}