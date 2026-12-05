# WNBA Scouting Report

A Python tool that builds an opponent scouting report on any WNBA team: how they play, where they shoot from, who drives them, who's hot, what to expect next game, and where they can be attacked. It produces a coach-ready report page that saves as a PDF.

Built by **Brianna Stevens** (Georgia State University, Computer Science).

![Report preview](docs/report-preview.png)

## What the report shows

| Section | What it tells a coaching staff |
|---|---|
| **Summary** | A plain-English overview and game plan, written by AI from facts picked by code |
| **Team snapshot** | Record, pace, and offensive, defensive, and net ratings (per 100 possessions), ranked against the league |
| **Four factors** | Shooting efficiency (eFG%), turnovers, offensive rebounding, and free throw rate, on offense and defense |
| **Shot selection** | Where shots come from (rim, paint, mid-range, corner 3, above-the-break 3) and how well they convert, with court charts for offense and defense |
| **Key players and form** | Last-10-game form, plus hot and cold players (separating "playing better" from "playing more") |
| **Projections** | Points, rebounds, and assists for the next game against the chosen opponent, from XGBoost models |
| **Rotation and bench** | Games played and started, minutes, production, and bench scoring share |
| **Availability** | Games missed (including players left off box scores), injuries, releases, and trades |
| **Defense by position** | Points allowed to guards, wings, and bigs per 100 possessions |
| **Who steps up** | How teammates' scoring and minutes change when a starter sits |
| **Head-to-head** | Results and ratings against the opponent (labeled as context, not prediction) |
| **Roster check** | ESPN's live roster compared with the box scores: injured, released, new arrivals |

## Example

```
uv run python scouting.py NY ATL --html
```

Scouts New York for a game against Atlanta, prints the report, and saves `reports/NY_vs_ATL.html`. Open it in Chrome or Edge and press **Ctrl+P → Save as PDF**.

```
=== SUMMARY: NY (prepared for ATL) ===
New York has a record of 26-18 and a net rating of 3.9, ranking 7th in the league.
- Strengths: They excel at defensive rebounding, grabbing 77.2% of opponents' misses (rank 3)...
- Weaknesses: They rarely force turnovers, with only 12.2% of opponent possessions ending in a turnover (rank 15)...
Game plan: Attack the Corner 3 for open shots and play your offense with less risk, as they rarely create turnovers.
  Check: every number matches the key facts picked by code.
```

## How it works

1. **Data:** `sync_wnba_data.py` pulls box scores from ESPN and cleans them (consistent IDs, correct game dates, duplicate removal, real starting lineups). `sync_pbp.py` downloads play-by-play for every game (352 games in 2026).
2. **Team ratings:** player rows are combined into team rows. Possessions are estimated as `FGA − OREB + TOV + 0.44 × FTA`, averaged across both teams, so ratings compare efficiency fairly regardless of pace.
3. **Shot locations:** ESPN's shot coordinates were decoded by matching them to the distances written in the play text (the basket sits at x=25, y=0.5, within 0.4 ft on average). Shot counts match the box scores exactly.
4. **Projections:** the same XGBoost models as [PropTensor](https://proptensor.com), with inputs built exactly the way they were during training (same 21 features, same order), so predictions aren't skewed.
5. **AI summary, built to avoid hallucination:**
   - Code finds what stands out (top-3 and bottom-3 ranks, shot-zone gaps, hot and cold players, injuries) and labels each fact with its meaning.
   - The LLM only turns those facts into plain sentences. It doesn't do any analysis.
   - Code then checks that every number in the summary appears in the facts. The full tables sit underneath so anyone can verify.
6. **Validation:** results are checked against official standings (for example, the 2026 Commissioner's Cup final is excluded, since it doesn't count in the regular-season record), and roster counts are reconciled player by player.

## Run it yourself

Requires [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run python scouting.py NY ATL           # scout NY, report prepared for ATL
uv run python scouting.py LV MIN --html    # any two teams, plus the report page
uv run python scouting.py NY ATL --no-ai   # skip the AI summary (shows the key facts instead)
```

**Not included in this repo:**
- **Data files** (`wnba_training_data_bdl.csv`, play-by-play CSVs): create them with `sync_wnba_data.py` and `sync_pbp.py`.
- **Model files** (`.pkl`) and team stat files: these are private to PropTensor. Without them, the report runs normally and the projections section says the models aren't available.
- **API key:** for the AI summary, add a `.env` file with `OPENAI_API_KEY=...` (it's in `.gitignore`). Without it, the summary shows the code-picked key facts instead.

## Roadmap

- [x] Team snapshot, four factors, shooting profile
- [x] Rotation, form, availability
- [x] Defense by position
- [x] Who steps up when a starter sits
- [x] Head-to-head results vs any opponent
- [x] Roster check: departures, new arrivals, and rookies with no WNBA data
- [x] Fix availability undercount (players left off box scores entirely)
- [x] Shot selection from play-by-play data
- [x] Player projections using XGBoost models
- [x] AI-written scouting summary, grounded in code-picked facts
- [x] Shareable report page and PDF
- [ ] Lineup analysis from play-by-play data (paused: ESPN's play-by-play misses some substitutions, so only about 58% of games track cleanly; tracker in `check_lineups.py`)

## Data note

Data comes from ESPN's public endpoints and is used for analysis and portfolio purposes.