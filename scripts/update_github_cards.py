#!/usr/bin/env python3
"""Generate monochrome (black & white) GitHub stats SVG cards for Kurono-Motomu.

Uses only the Python standard library and the GitHub GraphQL API.
Outputs:
  - github-profile.svg      (52-week activity chart + contribution totals & streaks)
  - github-langs-repo.svg   (top 5 languages by public repository count)
  - github-langs-bytes.svg  (top 5 languages by code size across public repos)
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

GRAPHQL_URL = "https://api.github.com/graphql"
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

# Monochrome palette (high contrast on both GitHub Light & Dark modes)
BG = "#0D0D0F"
SURFACE = "#141417"
BORDER = "#27272A"
GRID = "#1E1E22"
MUTED = "#71717A"
SUBTEXT = "#A1A1AA"
TEXT = "#F4F4F5"
WHITE = "#FFFFFF"

BAR_SHADES = ("#FFFFFF", "#D4D4D8", "#A1A1AA", "#71717A", "#52525B")
FONT_MONO = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"
FONT_SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
    repositories(
      first: 100
      ownerAffiliations: OWNER
      privacy: PUBLIC
      isFork: false
      orderBy: { field: UPDATED_AT, direction: DESC }
    ) {
      nodes {
        name
        primaryLanguage {
          name
        }
        languages(first: 10, orderBy: { field: SIZE, direction: DESC }) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
  }
}
"""


def fetch_github_data(login: str, token: str, today: date) -> dict:
    """Query GitHub GraphQL API for 52 weeks of contributions and public repos."""
    start_dt = datetime.combine(today - timedelta(days=364), datetime.min.time(), tzinfo=timezone.utc)
    end_dt = datetime.combine(today, datetime.max.time().replace(microsecond=0), tzinfo=timezone.utc)

    payload = json.dumps({
        "query": QUERY,
        "variables": {
            "login": login,
            "from": start_dt.isoformat(),
            "to": end_dt.isoformat(),
        },
    }).encode("utf-8")

    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{login}-profile-cards",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API HTTP {exc.code}: {detail}") from exc

    if body.get("errors"):
        raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")

    user = (body.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{login}' not found")
    return user


def extract_days(user_data: dict) -> dict[str, int]:
    """Flatten contributionCalendar weeks into {YYYY-MM-DD: count}."""
    calendar = user_data["contributionsCollection"]["contributionCalendar"]
    days: dict[str, int] = {}
    for week in calendar.get("weeks", []):
        for day in week.get("contributionDays", []):
            days[day["date"]] = int(day["contributionCount"])
    return days


def weekly_columns(days: dict[str, int], today: date, weeks: int = 52) -> list[int]:
    """Sum contributions into `weeks` consecutive 7-day buckets ending on `today`."""
    cols = []
    for c in range(weeks):
        bucket_end = today - timedelta(days=7 * (weeks - 1 - c))
        total = sum(days.get((bucket_end - timedelta(days=k)).isoformat(), 0) for k in range(7))
        cols.append(total)
    return cols


def streaks(days: dict[str, int], today: date) -> tuple[int, int]:
    """Return (current_streak, longest_streak). A zero today does not end an active streak."""
    if not days:
        return 0, 0

    start = min(date.fromisoformat(d) for d in days)
    span = (today - start).days + 1
    if span <= 0:
        return 0, 0

    counts = [days.get((start + timedelta(days=n)).isoformat(), 0) for n in range(span)]
    longest = run = 0
    for n in counts:
        run = run + 1 if n > 0 else 0
        if run > longest:
            longest = run

    if counts and counts[-1] == 0:
        counts.pop()

    current = 0
    while counts and counts.pop() > 0:
        current += 1
    return current, longest


def month_labels(today: date, weeks: int = 52, min_gap: int = 4) -> list[tuple[int, str]]:
    """Return (column_index, 'MON') where the 1st of a month falls in that week."""
    labels: list[tuple[int, str]] = []
    for c in range(weeks):
        bucket_end = today - timedelta(days=7 * (weeks - 1 - c))
        for k in range(7):
            d = bucket_end - timedelta(days=k)
            if d.day == 1 and (not labels or c - labels[-1][0] >= min_gap):
                labels.append((c, MONTHS[d.month - 1]))
                break
    return labels


def count_languages_by_repo(repos: list[dict]) -> list[tuple[str, int]]:
    """Top 5 languages by public repository primaryLanguage count."""
    counts: dict[str, int] = {}
    for repo in repos:
        lang = (repo.get("primaryLanguage") or {}).get("name")
        if lang:
            counts[lang] = counts.get(lang, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]


def count_languages_by_bytes(repos: list[dict]) -> list[tuple[str, int]]:
    """Top 5 languages by total code bytes across public non-fork repos."""
    totals: dict[str, int] = {}
    for repo in repos:
        edges = ((repo.get("languages") or {}).get("edges")) or []
        for edge in edges:
            name = (edge.get("node") or {}).get("name")
            size = int(edge.get("size") or 0)
            if name and size > 0:
                totals[name] = totals.get(name, 0) + size
    return sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[:5]


def bar_shade(value: int, peak: int) -> str:
    """Map contribution count to a monochrome intensity shade."""
    if value <= 0 or peak <= 0:
        return GRID
    ratio = value / peak
    if ratio >= 0.75:
        return "#FFFFFF"
    if ratio >= 0.45:
        return "#D4D4D8"
    if ratio >= 0.20:
        return "#A1A1AA"
    return "#52525B"


def window_frame(width: int, height: int, title: str, right_label: str) -> str:
    """Draw the shared monochrome terminal window chrome."""
    return f"""  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" fill="{BG}" stroke="{BORDER}" />
  <path d="M 1 10.5 Q 1 1 10.5 1 L {width - 10.5} 1 Q {width - 1} 1 {width - 1} 10.5 L {width - 1} 34 L 1 34 Z" fill="{SURFACE}" />
  <line x1="1" y1="34" x2="{width - 1}" y2="34" stroke="{BORDER}" />
  <circle cx="18" cy="17.5" r="4" fill="#3F3F46" />
  <circle cx="32" cy="17.5" r="4" fill="#52525B" />
  <circle cx="46" cy="17.5" r="4" fill="#71717A" />
  <text x="64" y="21.5" font-family="{FONT_MONO}" font-size="11" font-weight="600" letter-spacing="1.2" fill="{TEXT}">{escape(title)}</text>
  <text x="{width - 18}" y="21.5" text-anchor="end" font-family="{FONT_MONO}" font-size="10.5" fill="{MUTED}">{escape(right_label)}</text>"""


def render_profile_svg(login: str, days: dict[str, int], today: date) -> str:
    """Render the main 52-week monochrome activity & streak card."""
    width, height = 820, 276
    cols = weekly_columns(days, today, weeks=52)
    total = sum(days.values())
    active_days = sum(1 for v in days.values() if v > 0)
    curr_streak, long_streak = streaks(days, today)
    peak = max(cols) if cols else 0

    # KPI row
    kpis = [
        ("CONTRIBUTIONS (52W)", f"{total:,}"),
        ("CURRENT STREAK", f"{curr_streak}d"),
        ("LONGEST STREAK", f"{long_streak}d"),
        ("ACTIVE DAYS", f"{active_days}"),
    ]
    kpi_parts = []
    col_w = (width - 40) / len(kpis)
    for idx, (label, val) in enumerate(kpis):
        x = 24 + idx * col_w
        if idx > 0:
            kpi_parts.append(f'  <line x1="{x - 10:.1f}" y1="48" x2="{x - 10:.1f}" y2="96" stroke="{BORDER}" />')
        kpi_parts.append(
            f'  <text x="{x:.1f}" y="62" font-family="{FONT_MONO}" font-size="10" letter-spacing="0.9" fill="{MUTED}">{escape(label)}</text>'
        )
        kpi_parts.append(
            f'  <text x="{x:.1f}" y="90" font-family="{FONT_SANS}" font-size="24" font-weight="700" fill="{WHITE}">{escape(val)}</text>'
        )

    # 52-week bar chart
    chart_x, chart_y = 24, 118
    chart_w, chart_h = width - 48, 108
    slot_w = chart_w / 52
    bar_w = max(6.0, slot_w - 4.0)

    grid_lines = []
    for frac in (0.0, 0.5, 1.0):
        gy = chart_y + chart_h * frac
        grid_lines.append(
            f'  <line x1="{chart_x}" y1="{gy:.1f}" x2="{chart_x + chart_w}" y2="{gy:.1f}" stroke="{GRID}" stroke-dasharray="3 4" />'
        )

    bars = []
    for i, val in enumerate(cols):
        bx = chart_x + i * slot_w + (slot_w - bar_w) / 2
        if val > 0 and peak > 0:
            bh = max(4.0, (val / peak) * (chart_h - 4))
        else:
            bh = 3.0
        by = chart_y + chart_h - bh
        fill = bar_shade(val, peak)
        bars.append(
            f'  <rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="2" fill="{fill}" />'
        )

    m_labels = []
    for idx, mon in month_labels(today, weeks=52, min_gap=4):
        mx = chart_x + idx * slot_w
        m_labels.append(
            f'  <text x="{mx:.1f}" y="{chart_y + chart_h + 18}" font-family="{FONT_MONO}" font-size="9.5" fill="{MUTED}">{mon}</text>'
        )

    footer_y = height - 14
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="GitHub activity for {escape(login)}">',
        window_frame(width, height, "KURONO-MOTOMU // ACTIVITY", f"@{login} · 52W"),
        *kpi_parts,
        f'  <line x1="20" y1="106" x2="{width - 20}" y2="106" stroke="{BORDER}" />',
        *grid_lines,
        *bars,
        *m_labels,
        f'  <text x="24" y="{footer_y}" font-family="{FONT_MONO}" font-size="9.5" fill="{MUTED}">PEAK {peak}/WK</text>',
        f'  <text x="{width - 24}" y="{footer_y}" text-anchor="end" font-family="{FONT_MONO}" font-size="9.5" fill="{MUTED}">UPDATED {today.isoformat()} UTC</text>',
        "</svg>",
        "",
    ])


def render_langs_svg(title: str, subtitle: str, items: list[tuple[str, int]], mode: str) -> str:
    """Render a monochrome top-languages card (mode='repo' or 'bytes')."""
    width, height = 402, 224
    total = sum(v for _, v in items) or 1

    rows = []
    if not items:
        rows.append(
            f'  <text x="{width / 2:.1f}" y="130" text-anchor="middle" font-family="{FONT_MONO}" font-size="12" fill="{MUTED}">NO PUBLIC LANGUAGE DATA</text>'
        )
    else:
        start_y = 62
        row_step = 30
        bar_x = 132
        bar_w = 186
        bar_h = 8

        for idx, (lang, val) in enumerate(items[:5]):
            y = start_y + idx * row_step
            pct = (val / total) * 100
            fill_w = max(4.0, (val / total) * bar_w)
            shade = BAR_SHADES[min(idx, len(BAR_SHADES) - 1)]
            display_lang = lang if len(lang) <= 13 else lang[:12] + "…"
            right_txt = f"{val} repo" + ("s" if val != 1 else "") if mode == "repo" else f"{pct:.1f}%"

            rows.append(
                f'  <text x="20" y="{y + 4}" font-family="{FONT_MONO}" font-size="11.5" fill="{TEXT}">{escape(display_lang)}</text>'
            )
            rows.append(
                f'  <rect x="{bar_x}" y="{y - 4}" width="{bar_w}" height="{bar_h}" rx="3" fill="{GRID}" />'
            )
            rows.append(
                f'  <rect x="{bar_x}" y="{y - 4}" width="{fill_w:.1f}" height="{bar_h}" rx="3" fill="{shade}" />'
            )
            rows.append(
                f'  <text x="{width - 20}" y="{y + 4}" text-anchor="end" font-family="{FONT_MONO}" font-size="11" fill="{SUBTEXT}">{escape(right_txt)}</text>'
            )

    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">',
        window_frame(width, height, title, subtitle),
        *rows,
        "</svg>",
        "",
    ])


def mock_data(today: date) -> tuple[dict[str, int], list[dict]]:
    """Deterministic sample data for local preview without a GitHub token."""
    days = {}
    for i in range(365):
        d = today - timedelta(days=i)
        val = (i * 7 + 3) % 11 if (i % 3 != 0) else 0
        days[d.isoformat()] = val
    repos = [
        {"primaryLanguage": {"name": "TypeScript"}, "languages": {"edges": [{"size": 52000, "node": {"name": "TypeScript"}}, {"size": 14000, "node": {"name": "CSS"}}]}},
        {"primaryLanguage": {"name": "JavaScript"}, "languages": {"edges": [{"size": 38000, "node": {"name": "JavaScript"}}, {"size": 12000, "node": {"name": "HTML"}}]}},
        {"primaryLanguage": {"name": "Python"}, "languages": {"edges": [{"size": 29000, "node": {"name": "Python"}}]}},
        {"primaryLanguage": {"name": "JavaScript"}, "languages": {"edges": [{"size": 19000, "node": {"name": "JavaScript"}}]}},
        {"primaryLanguage": {"name": "C++"}, "languages": {"edges": [{"size": 9500, "node": {"name": "C++"}}]}},
    ]
    return days, repos


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate monochrome GitHub stats SVG cards.")
    parser.add_argument("--login", default=os.environ.get("GITHUB_LOGIN", "Kurono-Motomu"))
    parser.add_argument("--out", required=True, help="Output directory for generated SVG files.")
    parser.add_argument("--mock", action="store_true", help="Render with sample data instead of calling GitHub API.")
    args = parser.parse_args()

    today = datetime.now(timezone.utc).date()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.mock:
        days, repos = mock_data(today)
    else:
        token = os.environ.get("GITHUB_TOKEN")
        if not token:
            print("error: GITHUB_TOKEN environment variable is required (or pass --mock)", file=sys.stderr)
            return 1
        user_data = fetch_github_data(args.login, token, today)
        days = extract_days(user_data)
        repos = (user_data.get("repositories") or {}).get("nodes") or []

    profile_svg = render_profile_svg(args.login, days, today)
    repo_langs = count_languages_by_repo(repos)
    bytes_langs = count_languages_by_bytes(repos)

    langs_repo_svg = render_langs_svg("TOP LANGUAGES", "BY REPO", repo_langs, mode="repo")
    langs_bytes_svg = render_langs_svg("TOP LANGUAGES", "BY CODE", bytes_langs, mode="bytes")

    (out_dir / "github-profile.svg").write_text(profile_svg, encoding="utf-8")
    (out_dir / "github-langs-repo.svg").write_text(langs_repo_svg, encoding="utf-8")
    (out_dir / "github-langs-bytes.svg").write_text(langs_bytes_svg, encoding="utf-8")
    print(f"Wrote 3 SVG cards to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
