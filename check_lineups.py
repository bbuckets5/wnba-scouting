"""
Test lineup tracking before adding it to the report.
Run from the wnba-scouting folder:
    uv run python check_lineups.py              (Sep 23 NY vs ATL)
    uv run python check_lineups.py 401857213    (any game id)
    uv run python check_lineups.py all          (every game: how clean is the data?)

How it works:
  1. At the start of every quarter (Q1 included), work out who started it:
     a player was on the floor if the first thing she does that quarter is anything
     other than entering the game. Gaps are filled from the previous five
     (official starters for Q1).
  2. Go through the plays in order. At every "X enters the game for Y", swap Y out and X in.
  3. ESPN sometimes misses a substitution. When the data proves a player was on the
     floor (she gets subbed out, or makes a play) but we don't have her there, we
     REPAIR the lineup: we take off the teammate who is most clearly not playing
     (her next event is entering the game, or she does nothing for the rest of the quarter).
  4. Anything we can't repair is reported as a problem.
"""
import sys
import unicodedata

import pandas as pd

PBP_FILE = "pbp_2026.csv"
PLAYERS_FILE = "pbp_players_2026.csv"
DEFAULT_GAME = "401857213"   # Sep 23, NY vs ATL
SUB_PHRASE = " enters the game for "


def normalize_name(name):
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return " ".join(s.lower().replace(".", "").replace("'", "").split())


def load_game(game_id):
    plays = pd.read_csv(PBP_FILE, dtype=str)
    plays = plays[plays["GAME_ID"] == game_id].copy()
    plays["SEQ"] = plays["SEQ"].astype(int)
    players = pd.read_csv(PLAYERS_FILE, dtype=str)
    players = players[players["GAME_ID"] == game_id].drop_duplicates("ATHLETE_ID")
    return plays.sort_values("SEQ"), players


def track_lineups(plays, players):
    """Returns (final lineups, subs applied, repairs made, problems, unknown names)."""
    id_to_name = dict(zip(players["ATHLETE_ID"], players["PLAYER"]))
    name_to_team = dict(zip(players["PLAYER"], players["TEAM"]))
    norm_to_name = {normalize_name(n): n for n in players["PLAYER"]}
    teamid_to_team = dict(zip(players["TEAM_ID"], players["TEAM"]))
    teams = sorted(players["TEAM"].dropna().unique())

    starters = {t: [n for n in players[(players["TEAM"] == t) & (players["STARTER"] == "True")]["PLAYER"]]
                for t in teams}
    unknown_names = set()   # couldn't match AND couldn't tell the team
    added_names = set()     # not in the box score list, tracked using the play's team

    def canonical(text_name, team_id):
        """Match a name from the play text to the box score spelling.
        Some players appear in the plays but are missing from ESPN's box score
        list for that game. We still track them, using the team on the play."""
        name = norm_to_name.get(normalize_name(text_name))
        if name is not None:
            return name
        team = teamid_to_team.get(team_id)
        if team is None:
            unknown_names.add(text_name)
            return None
        name_to_team[text_name] = team
        norm_to_name[normalize_name(text_name)] = text_name
        added_names.add(text_name)
        return text_name

    # Turn every play into a list of events: (player, team, kind)
    #   kind "in"  = she entered the game in this play
    #   kind "on"  = she was on the floor in this play (shot, rebound, foul, subbed out...)
    rows = []
    for _, p in plays.iterrows():
        text = str(p["TEXT"])
        events, sub = [], None
        if SUB_PHRASE in text:
            raw_in, raw_out = [s.strip() for s in text.split(SUB_PHRASE, 1)]
            p_in, p_out = canonical(raw_in, p["TEAM_ID"]), canonical(raw_out, p["TEAM_ID"])
            if p_in and p_out:
                sub = (p_in, p_out)
                events = [(p_out, name_to_team[p_out], "on"), (p_in, name_to_team[p_in], "in")]
        else:
            for col in ["P1_ID", "P2_ID"]:
                pid = p[col]
                if pd.notna(pid) and pid in id_to_name:
                    name = id_to_name[pid]
                    events.append((name, name_to_team[name], "on"))
        rows.append({"PERIOD": p["PERIOD"], "CLOCK": p["CLOCK"], "TEXT": text,
                     "SUB": sub, "EVENTS": events})

    on_floor = {t: set(starters[t]) for t in teams}
    subs_applied, repairs, problems = 0, 0, []
    good_plays = 0   # plays where both teams have exactly 5 on the floor

    periods = list(dict.fromkeys(r["PERIOD"] for r in rows))
    for period in periods:
        prows = [r for r in rows if r["PERIOD"] == period]

        # 1. Who started this quarter?
        for team in teams:
            first_seen = {}
            for r in prows:
                for name, t, kind in r["EVENTS"]:
                    if t == team:
                        first_seen.setdefault(name, kind)
            five = [n for n, kind in first_seen.items() if kind == "on"]
            for n in sorted(on_floor[team]):
                if len(five) >= 5:
                    break
                if n not in first_seen:
                    five.append(n)
            on_floor[team] = set(five[:5])

        def next_kind(name, start):
            """What does this player do next this quarter? ('in'/'on', position) or None."""
            for j in range(start, len(prows)):
                for n, _, kind in prows[j]["EVENTS"]:
                    if n == name:
                        return kind, j
            return None

        def repair(team, must, i):
            """'must' is definitely on the floor: take off the teammate least likely to be playing."""
            nonlocal repairs
            five = on_floor[team]
            if len(five) >= 5:
                def score(n):
                    nk = next_kind(n, i + 1)
                    if nk is None:
                        return (1, 0)                 # does nothing else this quarter
                    if nk[0] == "in":
                        return (0, 0)                 # enters later, so she's off now
                    return (2, -nk[1])                # plays again soon, so keep her
                victim = min(sorted(five - {must}), key=score)
                five.discard(victim)
            five.add(must)
            repairs += 1

        # 2. Walk through the quarter
        for i, r in enumerate(prows):
            when = f"Q{period} {r['CLOCK']}"
            if r["SUB"]:
                p_in, p_out = r["SUB"]
                team = name_to_team[p_out]
                if p_out not in on_floor[team]:
                    repair(team, p_out, i)
                on_floor[team].discard(p_out)
                on_floor[team].add(p_in)
                subs_applied += 1
            else:
                for name, team, _ in r["EVENTS"]:
                    if name not in on_floor[team]:
                        repair(team, name, i)

            ok = True
            for team in teams:
                if len(on_floor[team]) != 5:
                    ok = False
                    problems.append(f"{when}  {team} has {len(on_floor[team])} players on the floor")
            good_plays += ok

    stats = {"subs": subs_applied, "repairs": repairs, "good_plays": good_plays, "plays": len(rows)}
    return on_floor, stats, problems, unknown_names | {f"(added) {n}" for n in added_names}


def check_all_games():
    """Run the tracker on every saved game and summarize how clean the data is."""
    all_plays = pd.read_csv(PBP_FILE, dtype=str)
    all_players = pd.read_csv(PLAYERS_FILE, dtype=str)
    all_plays["SEQ"] = all_plays["SEQ"].astype(int)

    results, all_unknown = [], set()
    for game_id, plays in all_plays.groupby("GAME_ID"):
        players = all_players[all_players["GAME_ID"] == game_id].drop_duplicates("ATHLETE_ID")
        _, st, problems, unknown = track_lineups(plays.sort_values("SEQ"), players)
        all_unknown |= unknown
        results.append({"GAME_ID": game_id, "PLAYS": st["plays"], "GOOD": st["good_plays"],
                        "SUBS": st["subs"], "REPAIRS": st["repairs"], "PROBLEMS": len(problems)})

    r = pd.DataFrame(results)
    clean = (r["PROBLEMS"] == 0).sum()
    print(f"Games checked: {len(r)}")
    print(f"  Games with 5 on the floor the whole time: {clean} ({clean / len(r) * 100:.0f}%)")
    print(f"  Plays with 5 vs 5 on the floor: {r['GOOD'].sum():,} of {r['PLAYS'].sum():,} "
          f"({r['GOOD'].sum() / r['PLAYS'].sum() * 100:.1f}%)")
    print(f"  Average repairs per game (missed subs fixed): {r['REPAIRS'].mean():.1f}")
    print(f"  Average subs per game: {r['SUBS'].mean():.1f}")
    added = sorted(n for n in all_unknown if n.startswith("(added) "))
    unmatched = sorted(n for n in all_unknown if not n.startswith("(added) "))
    print(f"  Players missing from ESPN's box score list, tracked anyway: {len(added)}")
    for n in added[:10]:
        print(f"    {n[8:]}")
    print(f"  Names we couldn't match at all: {len(unmatched)}")
    for n in unmatched[:10]:
        print(f"    {n!r}")
    print("\n  Most repairs:")
    for _, row in r.sort_values("REPAIRS", ascending=False).head(5).iterrows():
        print(f"    {row['GAME_ID']}: {row['REPAIRS']} repairs, {row['SUBS']} subs, {row['PROBLEMS']} problems")


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_GAME
    if arg == "all":
        check_all_games()
        return

    plays, players = load_game(arg)
    if plays.empty:
        raise SystemExit(f"No plays saved for game {arg}.")

    print(f"Game {arg}: {len(plays)} plays")
    for team, grp in players.groupby("TEAM"):
        starters = grp[grp["STARTER"] == "True"]["PLAYER"].tolist()
        print(f"  {team} starters ({len(starters)}): {', '.join(starters)}")

    on_floor, st, problems, unknown = track_lineups(plays, players)
    print(f"\nSubstitutions applied: {st['subs']}")
    print(f"Repairs (missed subs fixed): {st['repairs']}")
    print(f"Plays with 5 vs 5 on the floor: {st['good_plays']} of {st['plays']}")
    if unknown:
        print(f"Names we couldn't match: {', '.join(sorted(unknown))}")
    print("On the floor at the end of the game:")
    for team, five in on_floor.items():
        print(f"  {team}: {', '.join(sorted(five))}")

    print(f"\nProblems found: {len(problems)}")
    for line in problems[:20]:
        print(f"  {line}")
    if len(problems) > 20:
        print(f"  ... and {len(problems) - 20} more")


if __name__ == "__main__":
    main()