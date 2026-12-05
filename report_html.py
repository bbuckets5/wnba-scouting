"""
Turn the scouting report into a clean web page a coach can open, read, and save as a PDF.

The page is one self-contained .html file (no internet needed to open it).
To get a PDF: open it in Chrome or Edge, press Ctrl+P, choose "Save as PDF".
"""
import html
import os
import re
from datetime import date

CSS = """
* { box-sizing: border-box; }
body { font-family: "Segoe UI", Arial, sans-serif; color: #1d1d1f; background: #f4f4f7; margin: 0; }
.page { max-width: 980px; margin: 0 auto; padding: 32px 28px 60px; }
header { border-bottom: 3px solid #3b2f8f; padding-bottom: 14px; margin-bottom: 22px; }
header h1 { margin: 0; font-size: 30px; color: #3b2f8f; }
header .sub { color: #555; margin-top: 6px; font-size: 14px; }
.summary { background: #fff; border-left: 5px solid #3b2f8f; padding: 18px 22px; border-radius: 8px;
           box-shadow: 0 1px 3px rgba(0,0,0,.08); margin-bottom: 24px; }
.summary h2 { margin: 0 0 10px; font-size: 18px; color: #3b2f8f; }
.summary p { margin: 6px 0; line-height: 1.5; }
.summary ul { margin: 8px 0; padding-left: 20px; }
.summary li { margin: 6px 0; line-height: 1.5; }
.summary .plan { background: #f1effa; padding: 10px 14px; border-radius: 6px; margin-top: 12px; font-weight: 600; }
.summary .note { color: #777; font-size: 12px; margin-top: 10px; }
.card { background: #fff; border-radius: 8px; padding: 14px 18px; margin-bottom: 16px;
        box-shadow: 0 1px 3px rgba(0,0,0,.08); break-inside: avoid; }
.card h3 { margin: 0 0 8px; font-size: 15px; color: #3b2f8f; text-transform: uppercase; letter-spacing: .4px; }
.card pre { margin: 0; font-family: Consolas, "Courier New", monospace; font-size: 12.5px; line-height: 1.45;
            white-space: pre-wrap; overflow-x: auto; }
footer { color: #888; font-size: 12px; margin-top: 30px; text-align: center; }
@media print {
  body { background: #fff; }
  .page { padding: 0; }
  .card, .summary { box-shadow: none; border: 1px solid #ddd; }
}
"""


def summary_html(summary_text):
    """Format the AI summary (or the key facts list) as paragraphs, bullets and a game plan box."""
    parts, bullets = [], []

    def flush():
        if bullets:
            parts.append("<ul>" + "".join(f"<li>{b}</li>" for b in bullets) + "</ul>")
            bullets.clear()

    for line in summary_text.splitlines():
        line = line.strip()
        if not line:
            continue
        safe = html.escape(line)
        if line.startswith("- "):
            # Bold the label before the first colon: "Strengths: ..."
            text = html.escape(line[2:])
            text = re.sub(r"^([A-Za-z ]{2,25}):", r"<b>\1:</b>", text)
            bullets.append(text)
        elif line.lower().startswith("game plan:"):
            flush()
            parts.append(f'<div class="plan">{safe}</div>')
        elif line.startswith("Check:") or line.startswith("Written by AI") or line.startswith("("):
            flush()
            parts.append(f'<div class="note">{safe}</div>')
        else:
            flush()
            parts.append(f"<p>{safe}</p>")
    flush()
    return "\n".join(parts)


def split_sections(report_text):
    """Split the text report into (title, body) pairs using its '=== TITLE ===' headers."""
    pieces = re.split(r"^=== (.+?) ===$", report_text, flags=re.MULTILINE)
    sections = []
    for i in range(1, len(pieces), 2):
        title = pieces[i].strip()
        body = pieces[i + 1].strip("\n") if i + 1 < len(pieces) else ""
        sections.append((title, body))
    return sections


def build_report_page(team_code, opponent, season, summary_text, report_text, folder="reports"):
    """Write the report page and return its file path."""
    cards = "\n".join(
        f'<div class="card"><h3>{html.escape(title)}</h3><pre>{html.escape(body)}</pre></div>'
        for title, body in split_sections(report_text)
    )
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Scouting Report: {team_code} (prepared for {opponent})</title>
<style>{CSS}</style>
</head>
<body>
<div class="page">
  <header>
    <h1>Scouting Report: {html.escape(team_code)}</h1>
    <div class="sub">Prepared for {html.escape(opponent)} &middot; {season} regular season data &middot;
      Generated {date.today().strftime("%B %d, %Y")}</div>
  </header>
  <section class="summary">
    <h2>Summary</h2>
    {summary_html(summary_text)}
  </section>
  {cards}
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