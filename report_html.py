"""
Turn the scouting report into a clean web page a coach can open, read, and save as a PDF.

Real tables with color (green = good for the scouted team, red = bad) and a court drawing
for shot selection. One self-contained .html file: no internet needed to open it.
To get a PDF: open it in Chrome or Edge, press Ctrl+P, choose "Save as PDF".
"""
import html
import os
import re
from datetime import date

import pandas as pd

import scouting as sc

PURPLE = "#3b2f8f"

CSS = """
* { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: "Segoe UI", Arial, sans-serif; color: #1d1d1f; background: #f4f4f7; margin: 0; }
.page { max-width: 1000px; margin: 0 auto; padding: 32px 28px 60px; }
header { border-bottom: 3px solid #3b2f8f; padding-bottom: 14px; margin-bottom: 22px; }
header h1 { margin: 0; font-size: 30px; color: #3b2f8f; }
header .sub { color: #555; margin-top: 6px; font-size: 14px; }
h2.section { font-size: 17px; color: #3b2f8f; margin: 0 0 4px; }
.lead { color: #555; font-size: 13px; margin: 0 0 12px; }
.card { background: #fff; border-radius: 10px; padding: 18px 20px; margin-bottom: 18px;
        box-shadow: 0 1px 3px rgba(0,0,0,.08); break-inside: avoid; }
.summary { border-left: 5px solid #3b2f8f; }
.summary p { margin: 6px 0; line-height: 1.55; }
.summary ul { margin: 8px 0; padding-left: 20px; }
.summary li { margin: 7px 0; line-height: 1.55; }
.plan { background: #f1effa; padding: 11px 14px; border-radius: 6px; margin-top: 12px; font-weight: 600; }
.note { color: #777; font-size: 12px; margin-top: 8px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; }
.tile { background: #f7f7fa; border-radius: 8px; padding: 12px; text-align: center; }
.tile .v { font-size: 24px; font-weight: 700; }
.tile .l { font-size: 12px; color: #555; margin-top: 2px; }
.tile .r { font-size: 12px; margin-top: 4px; font-weight: 600; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { text-align: left; font-weight: 600; color: #555; border-bottom: 2px solid #e4e4ea; padding: 6px 8px; }
td { padding: 6px 8px; border-bottom: 1px solid #eee; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.good { background: #e3f4e8; color: #17692f; font-weight: 600; }
.bad { background: #fbe4e4; color: #a32020; font-weight: 600; }
.pill { display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 12px; font-weight: 600; }
.pill.hot { background: #fde8d7; color: #b3470e; }
.pill.cold { background: #dfeefc; color: #1d5fa3; }
.pill.mins { background: #eee; color: #444; }
.pill.out { background: #fbe4e4; color: #a32020; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
.sub-h { font-size: 13px; font-weight: 700; margin: 14px 0 6px; }
.courts { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
.court-title { font-weight: 700; font-size: 13px; margin-bottom: 6px; }
.legend { font-size: 12px; color: #555; margin-top: 8px; }
.legend span { display: inline-block; width: 12px; height: 12px; border-radius: 2px; vertical-align: -2px; margin: 0 4px 0 10px; }
footer { color: #888; font-size: 12px; margin-top: 30px; text-align: center; }
@media print {
  body { background: #fff; }
  .page { padding: 0; }
  .card { box-shadow: none; border: 1px solid #ddd; }
}
"""


# ---------- small helpers ----------
def esc(x):
    return html.escape(str(x))


def rank_class(rank, n):
    """Top 3 in the league = good (green), bottom 3 = bad (red)."""
    if rank <= 3:
        return "good"
    if rank >= n - 2:
        return "bad"
    return ""


def table(headers, rows, num_cols=()):
    """headers: list of names. rows: list of lists of (text, css_class) or plain text."""
    th = "".join(f'<th class="{"num" if i in num_cols else ""}">{esc(h)}</th>' for i, h in enumerate(headers))
    body = []
    for r in rows:
        cells = []
        for i, c in enumerate(r):
            text, cls = c if isinstance(c, tuple) else (c, "")
            cls = (cls + (" num" if i in num_cols else "")).strip()
            cells.append(f'<td class="{cls}">{text}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table><tr>{th}</tr>{''.join(body)}</table>"


def card(title, lead, inner):
    lead_html = f'<p class="lead">{lead}</p>' if lead else ""
    return f'<div class="card"><h2 class="section">{esc(title)}</h2>{lead_html}{inner}</div>'


# ---------- summary ----------
def summary_html(summary_text):
    parts, bullets = [], []

    def flush():
        if bullets:
            parts.append("<ul>" + "".join(f"<li>{b}</li>" for b in bullets) + "</ul>")
            bullets.clear()

    for line in summary_text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("- "):
            text = esc(line[2:])
            text = re.sub(r"^([A-Za-z ]{2,25}):", r"<b>\1:</b>", text)
            bullets.append(text)
        elif line.lower().startswith("game plan:"):
            flush()
            parts.append(f'<div class="plan">{esc(line)}</div>')
        elif line.startswith(("Check:", "Written by AI", "(")):
            flush()
            parts.append(f'<div class="note">{esc(line)}</div>')
        else:
            flush()
            parts.append(f"<p>{esc(line)}</p>")
    flush()
    return '<div class="card summary"><h2 class="section">Summary</h2>' + "".join(parts) + "</div>"


# ---------- sections ----------
def snapshot_html(team_code, games, summary):
    s = sc.team_snapshot(team_code, games, summary)
    n = s["teams_in_league"]

    def tile(value, label, rank=None, better_low=False):
        r = ""
        if rank is not None:
            cls = rank_class(rank, n)
            r = f'<div class="r {cls}" style="border-radius:4px">rank {rank} of {n}</div>'
        return f'<div class="tile"><div class="v">{esc(value)}</div><div class="l">{esc(label)}</div>{r}</div>'

    tiles = "".join([
        tile(s["record"], "Record"),
        tile(s["last10"], "Last 10 games"),
        tile(f"{s['net_rtg'][0]:+.1f}", "Net rating", s["net_rtg"][1]),
        tile(s["off_rtg"][0], f"Offense (league {s['off_rtg'][2]})", s["off_rtg"][1]),
        tile(s["def_rtg"][0], f"Defense (league {s['def_rtg'][2]})", s["def_rtg"][1]),
        tile(s["pace"][0], f"Pace (league {s['pace'][2]})", None),
    ])
    return card("Team snapshot", f"{sc.SEASON} regular season. Ratings are points per 100 possessions "
                "(lower is better on defense). Pace = possessions per 40 minutes.",
                f'<div class="tiles">{tiles}</div>')


def factors_html(team_code, factors):
    f = factors.loc[team_code]
    n = len(factors)
    avg = factors.mean(numeric_only=True)

    def row(label, col, style=False):
        rank = int(f[f"{col}_RANK"])
        cls = "" if style else rank_class(rank, n)
        return [label, f"{f[col]*100:.1f}%", f"{avg[col]*100:.1f}%", (f"{rank} of {n}", cls)]

    off = [row("Shooting (eFG%)", "EFG"), row("Turnover rate (lower is better)", "TOV_PCT"),
           row("Offensive rebounding", "ORB_PCT"), row("Free throw rate", "FT_RATE")]
    dfn = [row("Opponent shooting (eFG%)", "OPP_EFG"), row("Forcing turnovers", "OPP_TOV_PCT"),
           row("Defensive rebounding", "DRB_PCT"), row("Free throws allowed", "OPP_FT_RATE")]
    shoot = [row("Share of shots that are 3s", "THREE_RATE", style=True), row("3-point %", "THREE_PCT"),
             row("Free throw %", "FT_PCT")]
    hdr = ["", "Team", "League", "Rank"]
    inner = (f'<div class="two"><div><div class="sub-h">Offense</div>{table(hdr, off, (1, 2, 3))}</div>'
             f'<div><div class="sub-h">Defense (what they allow)</div>{table(hdr, dfn, (1, 2, 3))}</div></div>'
             f'<div class="sub-h">Shooting profile</div>{table(hdr, shoot, (1, 2, 3))}')
    return card("Four factors", "The four things that decide most games. Green = top 3 in the league, "
                "red = bottom 3.", inner)


def rotation_html(team_code, players):
    t = sc.player_season_table(team_code, players).head(10)
    shares = sc.bench_share_by_team(players)
    rank = int(shares.rank(ascending=False, method="min")[team_code])
    rows = [[esc(name), esc(r["POS"]), int(r["GP"]), int(r["GS"]), f"{r['MPG']:.1f}", f"{r['PPG']:.1f}",
             f"{r['RPG']:.1f}", f"{r['APG']:.1f}"] for name, r in t.iterrows()]
    inner = table(["Player", "Pos", "GP", "GS", "MIN", "PTS", "REB", "AST"], rows, (2, 3, 4, 5, 6, 7))
    inner += (f'<p class="note">Bench scoring: {shares[team_code]*100:.1f}% of points come from players who '
              f'didn\'t start (rank {rank} of {len(shares)}, league {shares.mean()*100:.1f}%).</p>')
    return card("Rotation", "Top 10 players by total minutes. GS = games started.", inner)


def form_html(team_code, players):
    form = sc.key_players_form(team_code, players)
    if form.empty:
        return card("Form", "", "<p>No active regulars found.</p>")
    rows = []
    for _, r in form.sort_values("CHANGE", ascending=False).iterrows():
        st = r["STATUS"]
        kind = "hot" if "Hot" in st else "cold" if "Cold" in st else "mins" if "minutes" in st else ""
        pill = f'<span class="pill {kind}">{esc(st)}</span>' if kind else esc(st)
        rows.append([esc(r["PLAYER"]), f"{r['SEASON_PPG']:.1f}", f"{r['L10_PTS']:.1f}",
                     f"{r['L10_REB']:.1f}", f"{r['L10_AST']:.1f}", f"{r['CHANGE']*100:+.0f}%", pill])
    inner = table(["Player", "Season PTS", "Last 10 PTS", "REB", "AST", "Last 3 vs last 10", "Status"],
                  rows, (1, 2, 3, 4, 5))
    return card("Key players and form", "Active regulars (15+ minutes). Hot and cold compare points + rebounds "
                "+ assists in the last 3 games with the last 10, and separate better play from more minutes.", inner)


def availability_html(team_code, players):
    a = sc.availability_table(team_code, players)
    if a.empty:
        return card("Availability", "", "<p>No players missed a game this season.</p>")

    def fmt(d):
        return d.strftime("%b %d") if pd.notna(d) else "never"

    active = a[a["NEW_TEAM"].isna() & a["ACTIVE"]]
    out = a[a["NEW_TEAM"].isna() & ~a["ACTIVE"]]
    moved = a[a["NEW_TEAM"].notna()]
    inner = table(["Player", "Played", "Missed", "Missed (last 10)"],
                  [[esc(n), int(r["GP"]), int(r["SAT_OUT"]), int(r["SAT_OUT_RECENT"])]
                   for n, r in active.iterrows()], (1, 2, 3))
    if not out.empty:
        inner += '<div class="sub-h">Out lately (no game in the last 10)</div>' + table(
            ["Player", "Last played", "Games played"],
            [[esc(n), fmt(r["LAST_PLAYED"]), int(r["GP"])] for n, r in out.iterrows()], (2,))
    if not moved.empty:
        inner += '<div class="sub-h">Moved to another team</div>' + table(
            ["Player", "Last played here", "Now with"],
            [[esc(n), fmt(r["LAST_PLAYED"]), esc(r["NEW_TEAM"])] for n, r in moved.iterrows()])
    return card("Availability", "Games missed, including games where a player wasn't listed in the box score. "
                "The data doesn't say why (injury, rest, or coach's decision).", inner)


def defense_position_html(team_code, players, games):
    agg, lg_pts, lg_efg = sc.defense_by_position_table(players, games)
    t = agg[agg["DEFENSE"] == team_code].set_index("GROUP")
    n = agg["DEFENSE"].nunique()
    rows = []
    for g in ["Guards", "Wings", "Bigs"]:
        if g in t.index:
            r = t.loc[g]
            rank = int(r["RANK"])
            rows.append([g, f"{r['PTS_PER100']:.1f}", f"{lg_pts[g]:.1f}", f"{r['VS_LEAGUE']*100:+.0f}%",
                         f"{r['EFG']*100:.1f}%", (f"{rank} of {n}", rank_class(rank, n))])
    inner = table(["Position", "Pts allowed /100", "League", "vs league", "eFG% allowed", "Rank"],
                  rows, (1, 2, 3, 4, 5))
    return card("Defense by position", "Points opponents score against them per 100 possessions, by position. "
                "Rank 1 = allows the fewest.", inner)


def steps_up_html(team_code, players):
    results = sc.steps_up_table(team_code, players)
    if not results:
        return card("Who steps up when a starter sits", "", "<p>No main starter missed 3+ games.</p>")
    inner = ""
    for r in results:
        inner += f'<div class="sub-h">When {esc(r["STARTER"])} sat out ({r["GAMES_OUT"]} games)</div>'
        if r["TOP"].empty:
            inner += "<p>Not enough shared games to compare.</p>"
            continue
        inner += table(["Player", "Points with", "Points without", "Change", "Minutes change"],
                       [[esc(n), f"{t['PTS_W']:.1f}", f"{t['PTS_WO']:.1f}", f"{t['PTS_CHANGE']:+.1f}",
                         f"{t['MIN_CHANGE']:+.1f}"] for n, t in r["TOP"].iterrows()], (1, 2, 3, 4))
    return card("Who steps up when a starter sits", "Small samples: treat these as hints, not certainties.", inner)


def h2h_html(team_code, opponent, games, players, summary):
    title = f"Head-to-head vs {opponent}"
    if team_code == opponent:
        return ""
    h2h = games[(games["TEAM"] == team_code) & (games["OPP_TEAM"] == opponent)].sort_values("GAME_DATE")
    if h2h.empty:
        return card(title, "", f"<p>They didn't play each other in {sc.SEASON}.</p>")
    w = int(h2h["WIN"].sum())
    rows = [[g["GAME_DATE"].strftime("%b %d"), "home" if g["HOME_AWAY"] == "HOME" else "away",
             f"{int(g['PTS'])} - {int(g['OPP_PTS'])}", ("W", "good") if g["WIN"] else ("L", "bad")]
            for _, g in h2h.iterrows()]
    games_tbl = table(["Date", "Where", f"{team_code} - {opponent}", "Result"], rows, (2,))
    s = summary.loc[team_code]
    off_v = 100 * h2h["PTS"].sum() / h2h["POSS"].sum()
    def_v = 100 * h2h["OPP_PTS"].sum() / h2h["POSS"].sum()
    rtg = table(["", f"vs {opponent}", "Season"],
                [["Offense rating", f"{off_v:.1f}", f"{s['OFF_RTG']:.1f}"],
                 ["Defense rating", f"{def_v:.1f}", f"{s['DEF_RTG']:.1f}"]], (1, 2))
    inner = (f'<p><b>Series: {team_code} {w}-{len(h2h) - w}</b></p>'
             f'<div class="two"><div>{games_tbl}</div><div>{rtg}</div></div>')
    return card(title, f"Only {len(h2h)} games: useful context, not a prediction.", inner)


# ---------- shot chart ----------
def zone_color(diff):
    """diff = how much better than league (in percentage points) for the scouted team. Green good, red bad."""
    d = max(-6.0, min(6.0, diff)) / 6.0
    if d >= 0:   # white -> green
        r, g, b = 255 - int(d * (255 - 120)), 255 - int(d * (255 - 200)), 255 - int(d * (255 - 140))
    else:        # white -> red
        d = -d
        r, g, b = 255 - int(d * (255 - 235)), 255 - int(d * (255 - 120)), 255 - int(d * (255 - 120))
    return f"rgb({r},{g},{b})"


def court_svg(zone_rows, good_when_higher):
    """Half court, baseline at the top. zone_rows: ZONE -> (fg_pct, league_fg_pct, share)."""
    W, H, bx, by = 500, 330, 250, 52.5     # 10 px per foot; basket 5.25 ft from the baseline
    r3, corner_x, corner_y = 236.8, 30, 140

    def fill(zone):
        if zone not in zone_rows:
            return "#f2f2f2"
        fg, lg, _ = zone_rows[zone]
        diff = (fg - lg) * 100
        return zone_color(diff if good_when_higher else -diff)

    def label(zone, x, y, anchor="middle"):
        if zone not in zone_rows:
            return ""
        fg, _, share = zone_rows[zone]
        return (f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="15" font-weight="700">{fg*100:.0f}%</text>'
                f'<text x="{x}" y="{y + 15}" text-anchor="{anchor}" font-size="11" fill="#555">{share*100:.0f}% of shots</text>')

    # The corners are too thin to write in, so their numbers go under the court
    corner_note = ""
    if "Corner 3" in zone_rows:
        fg, _, share = zone_rows["Corner 3"]
        corner_note = (f'<text x="{W / 2}" y="{H + 18}" text-anchor="middle" font-size="12" fill="#333">'
                       f'Corners (thin strips on each side): {fg*100:.0f}% on {share*100:.0f}% of shots</text>')
    arc = (f"M {corner_x} 0 L {corner_x} {corner_y} "
           f"A {r3} {r3} 0 0 0 {W - corner_x} {corner_y} L {W - corner_x} 0 Z")
    return f"""<svg viewBox="0 0 {W} {H + 26}" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto">
  <defs><clipPath id="c"><rect x="0" y="0" width="{W}" height="{H}"/></clipPath></defs>
  <g clip-path="url(#c)" stroke="#fff" stroke-width="2">
    <rect x="0" y="0" width="{W}" height="{H}" fill="{fill('Above-the-break 3')}"/>
    <rect x="0" y="0" width="{corner_x}" height="{corner_y}" fill="{fill('Corner 3')}"/>
    <rect x="{W - corner_x}" y="0" width="{corner_x}" height="{corner_y}" fill="{fill('Corner 3')}"/>
    <path d="{arc}" fill="{fill('Mid-range')}"/>
    <circle cx="{bx}" cy="{by}" r="140" fill="{fill('Paint (non-rim)')}"/>
    <circle cx="{bx}" cy="{by}" r="48" fill="{fill('At the rim')}"/>
  </g>
  <rect x="1" y="1" width="{W - 2}" height="{H - 2}" fill="none" stroke="#999"/>
  <circle cx="{bx}" cy="{by}" r="7.5" fill="none" stroke="#c45a00" stroke-width="2"/>
  <line x1="{bx - 30}" y1="40" x2="{bx + 30}" y2="40" stroke="#333" stroke-width="3"/>
  {label('At the rim', bx, by + 22)}
  {label('Paint (non-rim)', bx, by + 105)}
  {label('Mid-range', bx, by + 185)}
  {label('Above-the-break 3', bx, 305)}
  {corner_note}
</svg>"""


def shots_html(team_code, shots):
    if shots is None:
        return card("Shot selection", "", "<p>No play-by-play data found. Run sync_pbp.py first.</p>")
    off, league = sc.zone_table(shots, "TEAM")
    dfn, _ = sc.zone_table(shots, "OPP")

    def zones(tbl, side):
        t = tbl[tbl[side] == team_code].set_index("ZONE")
        return {z: (t.loc[z, "FG_PCT"], league.loc[z, "FG_PCT"], t.loc[z, "SHARE"]) for z in t.index}

    def zone_table_rows(tbl, side, good_when_higher):
        t = tbl[tbl[side] == team_code].set_index("ZONE")
        rows = []
        for z in sc.ZONES:
            if z not in t.index:
                continue
            r, lg = t.loc[z], league.loc[z]
            diff = (r["FG_PCT"] - lg["FG_PCT"]) * (1 if good_when_higher else -1)
            cls = "good" if diff >= 0.02 else "bad" if diff <= -0.02 else ""
            rows.append([z, f"{r['SHARE']*100:.1f}%", f"{lg['SHARE']*100:.1f}%",
                         (f"{r['FG_PCT']*100:.1f}%", cls), f"{lg['FG_PCT']*100:.1f}%", f"{r['PPS']:.2f}"])
        return rows

    hdr = ["Zone", "Share", "League", "FG%", "League", "Pts/shot"]
    inner = f"""<div class="courts">
  <div><div class="court-title">Their shots</div>{court_svg(zones(off, "TEAM"), True)}</div>
  <div><div class="court-title">Opponents' shots against them</div>{court_svg(zones(dfn, "OPP"), False)}</div>
</div>
<div class="legend">Each zone shows FG% and share of shots. Color compares FG% with the league:
  <span style="background:rgb(120,200,140)"></span>good for {esc(team_code)}
  <span style="background:rgb(235,120,120)"></span>bad for {esc(team_code)}</div>
<div class="two">
  <div><div class="sub-h">Their shots</div>{table(hdr, zone_table_rows(off, "TEAM", True), (1, 2, 3, 4, 5))}</div>
  <div><div class="sub-h">Opponents' shots against them</div>{table(hdr, zone_table_rows(dfn, "OPP", False), (1, 2, 3, 4, 5))}</div>
</div>"""
    return card("Shot selection", "Where shots come from, free throws not included. Rim = under 4 ft, "
                "paint = 4-14 ft, mid-range = longer twos. Court zones are drawn approximately.", inner)


def projections_html(team_code, opponent, players):
    rows, out_now, error = sc.projections_data(team_code, opponent, players)
    title = f"Projections vs {opponent} (next game)"
    if error:
        return card(title, "", f"<p>{esc(error)}</p>")
    inner = table(["Player", "PTS", "REB", "AST"],
                  [[esc(n), f"{p['PTS']:.1f}", f"{p['REB']:.1f}", f"{p['AST']:.1f}"] for n, p in rows], (1, 2, 3))
    if out_now:
        inner += '<p class="note">Not projected (listed Out by ESPN): ' + esc(", ".join(sorted(out_now))) + "</p>"
    return card(title, esc(sc.PROJECTION_NOTE), inner)


def roster_html(team_code, players):
    d = sc.roster_check_data(team_code, players)
    if d["error"]:
        return card("Roster check", "", f"<p>{esc(d['error'])}</p>")
    inner = f"<p>ESPN lists {d['n_roster']} players. {d['n_played']} played for {esc(team_code)} this season.</p>"
    if d["hurt"]:
        inner += '<div class="sub-h">ESPN injury list</div>' + table(
            ["Player", "Status"], [[esc(n), (f'<span class="pill out">{esc(s)}</span>', "")] for n, s in d["hurt"]])
    if d["new"]:
        inner += '<div class="sub-h">On the roster, no games for this team in the data</div>' + table(
            ["Player", "Pos", "Note"], [[esc(n), esc(p), esc(note)] for n, p, note in d["new"]])
    if d["gone"]:
        inner += '<div class="sub-h">Played this season, no longer on the roster</div>' + table(
            ["Player", "Games", "Last played"], [[esc(n), gp, last.strftime("%b %d")] for n, gp, last in d["gone"]], (1,))
    return card("Roster check", "ESPN's live roster compared with the box scores. "
                "In the offseason it can change as players sign or leave.", inner)


# ---------- page ----------
def build_report_page(team_code, opponent, summary_text, games, players, summary, factors, shots,
                      folder="reports"):
    """Write the report page and return its file path."""
    sections = [
        summary_html(summary_text),
        snapshot_html(team_code, games, summary),
        factors_html(team_code, factors),
        shots_html(team_code, shots),
        form_html(team_code, players),
        projections_html(team_code, opponent, players),
        rotation_html(team_code, players),
        availability_html(team_code, players),
        defense_position_html(team_code, players, games),
        steps_up_html(team_code, players),
        h2h_html(team_code, opponent, games, players, summary),
        roster_html(team_code, players),
    ]
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Scouting Report: {esc(team_code)} (prepared for {esc(opponent)})</title>
<style>{CSS}</style>
</head>
<body>
<div class="page">
  <header>
    <h1>Scouting Report: {esc(team_code)}</h1>
    <div class="sub">Prepared for {esc(opponent)} &middot; {sc.SEASON} regular season data &middot;
      Generated {date.today().strftime("%B %d, %Y")}</div>
  </header>
  {"".join(sections)}
  <footer>Built by Brianna Stevens &middot; github.com/bbuckets5/wnba-scouting &middot;
    Data: ESPN box scores, rosters and play-by-play</footer>
</div>
</body>
</html>
"""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{team_code}_vs_{opponent}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return path