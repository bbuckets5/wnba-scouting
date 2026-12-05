"""
AI-written scouting summary, grounded ONLY in the report's own numbers.

How it stays honest:
  1. Code picks the key facts (strengths, weaknesses, hot players...) and labels each one.
     The model only writes them up; it doesn't do the analysis.
  2. After it answers, we check every number in the summary against those facts.
     Any number that isn't in the report gets flagged, so a made-up stat can't slip through.

Needs an OpenAI API key. Put it in a file named .env in this folder:
    OPENAI_API_KEY=sk-...
(.env is listed in .gitignore, so it never goes to GitHub.)
"""
import os
import re

MODEL = "gpt-4o-mini"   # about a tenth of a cent per report

SYSTEM_PROMPT = """You write the summary at the top of a WNBA scouting report, for a coaching staff.

You get a list of KEY FACTS. The analysis is already done: your job is only to write it clearly.

RULES:
1. Use ONLY the KEY FACTS. Never add outside basketball knowledge.
2. Copy every number exactly as written, with the same label it has in the fact. Never move a number to a different stat.
3. Every claim must come from one fact. No vague praise.
4. STRENGTH and WEAKNESS facts are about the scouted team. The game plan is advice for the OTHER team
   (the one the report is prepared for): it should attack the WEAKNESS facts and avoid feeding the STRENGTH facts.
5. Head-to-head results are context, not predictions.
6. Plain text only, no bold or markdown symbols except "- " for bullets.
7. Write so a coach understands it in one quick read: short sentences, everyday basketball words.
   Say what a stat MEANS on the court, then give the number. Example: instead of
   "forced turnover rate 12.2%, rank 15", write "They rarely force turnovers (12.2%, last in the league)".
   Avoid stat jargon like eFG% unless you explain it in a few words.

FORMAT:
- One sentence: who this team is (record and net rating rank).
- 4 to 5 bullets, each starting with a label and a colon: Strengths, Weaknesses, Style, Players to watch, Availability.
- Last line starting with "Game plan:" with 2 specific actions. Each action must come from the
  "What it means" part of a WEAKNESS fact. Do not invent other tactics."""


def numbers_in(text):
    """All numbers in a piece of text, as strings like '12.2' or '26' (signs and % removed)."""
    return set(re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")))


def check_grounding(summary, report):
    """Numbers in the summary that never appear in the report."""
    report_numbers = numbers_in(report)
    return sorted(n for n in numbers_in(summary) if n not in report_numbers)


def write_summary(facts, report_text, team_code, opponent):
    """Returns (summary text, list of unverified numbers), or (None, reason) if it can't run."""
    try:
        from dotenv import load_dotenv
        load_dotenv()   # reads OPENAI_API_KEY from the .env file
    except ImportError:
        pass
    if not os.environ.get("OPENAI_API_KEY"):
        return None, "No OPENAI_API_KEY found (add it to the .env file), so no AI summary this run."
    try:
        from openai import OpenAI
    except ImportError:
        return None, "The openai package isn't installed (uv add openai)."

    client = OpenAI()
    facts_text = "\n".join(f"- {f}" for f in facts)
    user_prompt = (f"Scouted team: {team_code}. Report prepared for: {opponent}.\n\n"
                   f"KEY FACTS:\n{facts_text}")
    try:
        response = client.chat.completions.create(
            model=MODEL,
            temperature=0.2,
            messages=[{"role": "system", "content": SYSTEM_PROMPT},
                      {"role": "user", "content": user_prompt}],
        )
    except Exception as e:
        return None, f"AI summary failed ({e.__class__.__name__})."

    summary = response.choices[0].message.content.strip()
    # Every number must appear in the facts the AI was given
    return summary, check_grounding(summary, facts_text)