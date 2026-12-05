# WNBA Scouting Report

A Python tool that builds an opponent scouting report for any WNBA team from box score data: how they play, who drives them, who's hot, and where they can be attacked.

Built by **Brianna Stevens** (Georgia State University, Computer Science).

## What the report shows

| Section | What it tells a coaching staff |
|---|---|
| **Team snapshot** | Record, pace, and offensive, defensive, and net ratings (per 100 possessions), ranked against the league |
| **Four factors** | Shooting efficiency (eFG%), turnover rate, offensive rebounding, and free throw rate, on offense and defense |
| **Shooting profile** | How much a team relies on threes, plus 3-point and free throw percentages |
| **Rotation and bench** | Games played and started, minutes, production, and bench scoring share (using real starting lineups) |
| **Key players** | Last-10-game form for active regulars |
| **Hot and cold** | Last 3 vs last 10 games, separating "playing better or worse" from "playing more or less" |
| **Availability** | Who has been sitting out, this season and recently |

## Example

```
uv run python scouting.py NY
```

```
=== TEAM SNAPSHOT: NY (2026 regular season) ===
Record: 26-18   Last 10: 6-4
Off rating: 109.3  (rank 6 of 15, league avg 105.7)
Def rating: 105.5  (rank 7 of 15, league avg 105.7)
...
=== HOT AND COLD: NY (last 3 vs last 10 games) ===
  Player                      Production       Minutes  Per minute   Status
  Breanna Stewart            40.7 (+32%)    32.3 (+1%)        +31%   🔥 Hot
  Leonie Fiebich              7.7 (-45%)   24.0 (-18%)        -33%   ❄️ Cold
```

## How it works

1. **Data:** `sync_wnba_data.py` pulls box scores from ESPN, cleans them (consistent IDs, correct game dates, duplicate removal), and records who started each game and who sat out.
2. **Team totals:** player rows are combined into team rows, with each opponent's totals attached.
3. **Possessions:** estimated as `FGA − OREB + TOV + 0.44 × FTA`, averaged across both teams, so ratings compare efficiency fairly regardless of pace.
4. **Validation:** results are checked against official standings. For example, the 2026 Commissioner's Cup final is excluded, since it doesn't count in the regular-season record.

## Run it yourself

Requires [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run python scouting.py ATL
```

The data file (`wnba_training_data_bdl.csv`) isn't included in this repo. Place it in the project folder, then keep it updated with:

```
uv run python sync_wnba_data.py
```

## Roadmap

- [x] Defense by position (guards, wings, bigs)
- [x] Who steps up when a starter sits
- [x] Head-to-head results vs the Atlanta Dream
- [x] Roster check: flag departures, new arrivals, and rookies with no WNBA data
- [x] Fix availability undercount (players left off box scores entirely)
- [ ] Lineup analysis from play-by-play data (paused: ESPN's play-by-play misses some substitutions; tracker in check_lineups.py)
- [x] Shot selection from play-by-play data
- [x] Player projections using XGBoost models
- [x] AI-written scouting summary, grounded only in the report's numbers
- [x] Shareable report page and PDF

## Data note

Box score data comes from ESPN's public endpoints and is used for analysis and portfolio purposes.