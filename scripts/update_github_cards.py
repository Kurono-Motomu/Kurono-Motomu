#!/usr/bin/env python3
"""Generate monochrome 8-bit / retro pixel RPG GitHub stats SVG cards for Kurono-Motomu.

Uses only the Python standard library and the GitHub GraphQL API.
Outputs:
  - github-profile.svg      (52-week pixel-stack activity chart + RPG level, totals & streaks)
  - github-langs-repo.svg   (top 5 languages by public repository count, segmented EXP bars)
  - github-langs-bytes.svg  (top 5 languages by code size, segmented EXP bars)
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

# Monochrome 8-bit palette (high contrast on both GitHub Light & Dark modes)
BG = "#0D0D0F"
SURFACE = "#141417"
BORDER_OUTER = "#D4D4D8"
BORDER_INNER = "#27272A"
GRID = "#1C1C20"
MUTED = "#71717A"
SUBTEXT = "#A1A1AA"
TEXT = "#F4F4F5"
WHITE = "#FFFFFF"

BAR_SHADES = ("#FFFFFF", "#D4D4D8", "#A1A1AA", "#71717A", "#52525B")
STACK_SHADES = ("#3F3F46", "#52525B", "#71717A", "#A1A1AA", "#D4D4D8", "#FFFFFF")
FONT_MONO = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"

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

# 5x5 monochrome pixel icons (drawn at 2px per pixel = 10x10 px)
PIXEL_ICONS = {
    "star": (
        "..#..",
        "..#..",
        "#####",
        ".###.",
        ".#.#.",
    ),
    "bolt": (
        "..##.",
        ".##..",
        "#####",
        "..##.",
        ".##..",
    ),
    "crown": (
        "#.#.#",
        "#####",
        "#####",
        ".###.",
        ".....",
    ),
    "heart": (
        ".#.#.",
        "#####",
        "#####",
        ".###.",
        "..#..",
    ),
    "diamond": (
        "..#..",
        ".###.",
        "#####",
        ".###.",
        "..#..",
    ),
}


def render_pixel_icon(name: str, x: float, y: float, px: int = 2, color: str = WHITE) -> str:
    """Render a tiny crisp 5x5 pixel sprite."""
    grid = PIXEL_ICONS.get(name, ())
    rects = []
    for r, row in enumerate(grid):
        for c, ch in enumerate(row):
            if ch == "#":
                rects.append(
                    f'    <rect x="{x + c * px:.0f}" y="{y + r * px:.0f}" width="{px}" height="{px}" fill="{color}" />'
                )
    return "\n".join(rects)


def rpg_level(total_contributions: int) -> int:
    """Compute a fun 8-bit RPG level from 52-week contributions (LV.01 minimum)."""
    return max(1, total_contributions // 10 + 1)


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
    """Return (column_index, 'MON') where the 1st of a month falls in that week, clamped from right edge."""
    labels: list[tuple[int, str]] = []
    for c in range(weeks - 2):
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


def pixel_frame(width: int, height: int, title: str, right_label: str, icon_name: str = "star") -> str:
    """Draw a notched 8-bit double-bordered RPG window frame."""
    w, h = width, height
    border_path = (
        f"M 8 2 H {w - 8} V 6 H {w - 4} V 8 H {w - 2} V {h - 8} "
        f"H {w - 4} V {h - 6} H {w - 8} V {h - 2} H 8 V {h - 6} "
        f"H 4 V {h - 8} H 2 V 8 H 4 V 6 H 8 Z"
    )
    icon = render_pixel_icon(icon_name, 16, 14, px=2, color=WHITE)
    return "\n".join([
        '  <g shape-rendering="crispEdges">',
        f'    <path d="{border_path}" fill="{BG}" stroke="{BORDER_OUTER}" stroke-width="2" />',
        f'    <rect x="6" y="6" width="{w - 12}" height="{h - 12}" fill="none" stroke="{BORDER_INNER}" stroke-width="2" />',
        f'    <rect x="8" y="8" width="{w - 16}" height="24" fill="{SURFACE}" />',
        f'    <rect x="8" y="32" width="{w - 16}" height="2" fill="{BORDER_INNER}" />',
        icon,
        # Three crisp pixel squares on the right of the header bar
        f'    <rect x="{w - 44}" y="17" width="5" height="5" fill="#52525B" />',
        f'    <rect x="{w - 35}" y="17" width="5" height="5" fill="#A1A1AA" />',
        f'    <rect x="{w - 26}" y="17" width="5" height="5" fill="#FFFFFF" />',
        "  </g>",
        f'  <text x="34" y="23.5" font-family="{FONT_MONO}" font-size="11" font-weight="700" letter-spacing="1.4" fill="{WHITE}">{escape(title)}</text>',
        f'  <text x="{w - 54}" y="23.5" text-anchor="end" font-family="{FONT_MONO}" font-size="10" letter-spacing="0.8" fill="{MUTED}">{escape(right_label)}</text>',
    ])


def render_profile_svg(login: str, days: dict[str, int], today: date) -> str:
    """Render the main 52-week monochrome 8-bit pixel-stack activity card."""
    width, height = 820, 286
    cols = weekly_columns(days, today, weeks=52)
    total = sum(days.values())
    active_days = sum(1 for v in days.values() if v > 0)
    curr_streak, long_streak = streaks(days, today)
    peak = max(cols) if cols else 0
    lv = rpg_level(total)

    # KPI row with tiny 8-bit icons
    kpis = [
        ("star", "CONTRIBUTIONS", f"{total:,}"),
        ("bolt", "CUR STREAK", f"{curr_streak}d"),
        ("crown", "MAX STREAK", f"{long_streak}d"),
        ("heart", "ACTIVE DAYS", f"{active_days}"),
    ]
    kpi_pixels = ['  <g shape-rendering="crispEdges">']
    kpi_texts = []
    col_w = (width - 48) / len(kpis)
    for idx, (icon_name, label, val) in enumerate(kpis):
        x = 24 + idx * col_w
        if idx > 0:
            kpi_pixels.append(
                f'    <rect x="{x - 12:.0f}" y="48" width="2" height="48" fill="{BORDER_INNER}" />'
            )
        kpi_pixels.append(render_pixel_icon(icon_name, x, 50, px=2, color=SUBTEXT))
        kpi_texts.append(
            f'  <text x="{x + 16:.0f}" y="59" font-family="{FONT_MONO}" font-size="10" font-weight="700" letter-spacing="1.0" fill="{MUTED}">{escape(label)}</text>'
        )
        kpi_texts.append(
            f'  <text x="{x:.0f}" y="91" font-family="{FONT_MONO}" font-size="24" font-weight="700" letter-spacing="0.8" fill="{WHITE}">{escape(val)}</text>'
        )
    kpi_pixels.append(f'    <rect x="20" y="106" width="{width - 40}" height="2" fill="{BORDER_INNER}" />')
    kpi_pixels.append("  </g>")

    # 52-week 8-bit stacked pixel blocks
    chart_x, chart_y = 24, 122
    chart_w = width - 48
    max_levels = 12
    block_h = 6
    block_gap = 2
    step_y = block_h + block_gap
    chart_h = max_levels * step_y - block_gap
    slot_w = chart_w / 52
    block_w = max(8, int(slot_w - 4))

    chart_pixels = ['  <g shape-rendering="crispEdges">']
    # Subtle pixel dotted guide lines
    for lvl in (0, 6, max_levels - 1):
        gy = chart_y + chart_h - (lvl + 1) * step_y + block_gap
        for dx in range(chart_x, chart_x + chart_w, 8):
            chart_pixels.append(f'    <rect x="{dx}" y="{gy}" width="2" height="1" fill="{GRID}" />')

    for i, val in enumerate(cols):
        bx = int(chart_x + i * slot_w + (slot_w - block_w) / 2)
        if val <= 0 or peak <= 0:
            by = chart_y + chart_h - 4
            chart_pixels.append(f'    <rect x="{bx}" y="{by}" width="{block_w}" height="4" fill="{GRID}" />')
            continue

        filled = max(1, min(max_levels, round((val / peak) * max_levels)))
        for lvl in range(filled):
            by = chart_y + chart_h - (lvl + 1) * step_y + block_gap
            shade_idx = min(len(STACK_SHADES) - 1, int((lvl / max(1, max_levels - 1)) * len(STACK_SHADES)))
            shade = STACK_SHADES[shade_idx]
            chart_pixels.append(
                f'    <rect x="{bx}" y="{by}" width="{block_w}" height="{block_h}" fill="{shade}" />'
            )
    chart_pixels.append("  </g>")

    m_labels = []
    for idx, mon in month_labels(today, weeks=52, min_gap=4):
        mx = chart_x + idx * slot_w
        m_labels.append(
            f'  <text x="{mx:.0f}" y="{chart_y + chart_h + 18}" font-family="{FONT_MONO}" font-size="9.5" letter-spacing="0.8" fill="{MUTED}">{mon}</text>'
        )

    footer_y = height - 16
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="GitHub 8-bit activity for {escape(login)}">',
        pixel_frame(width, height, f"STATUS // {login.upper()}", f"LV.{lv:02d} · 52W", icon_name="star"),
        *kpi_pixels,
        *kpi_texts,
        *chart_pixels,
        *m_labels,
        f'  <text x="24" y="{footer_y}" font-family="{FONT_MONO}" font-size="9.5" letter-spacing="0.8" fill="{MUTED}">PEAK {peak}/WK</text>',
        f'  <text x="{width - 24}" y="{footer_y}" text-anchor="end" font-family="{FONT_MONO}" font-size="9.5" letter-spacing="0.8" fill="{MUTED}">SYNC {today.isoformat()} UTC</text>',
        "</svg>",
        "",
    ])


def render_langs_svg(title: str, subtitle: str, items: list[tuple[str, int]], mode: str) -> str:
    """Render a monochrome 8-bit segmented EXP bar card (mode='repo' or 'bytes')."""
    width, height = 402, 232
    total = sum(v for _, v in items) or 1

    bar_pixels = ['  <g shape-rendering="crispEdges">']
    rows_text = []

    if not items:
        rows_text.append(
            f'  <text x="{width / 2:.0f}" y="136" text-anchor="middle" font-family="{FONT_MONO}" font-size="11.5" fill="{MUTED}">NO PUBLIC SKILL DATA</text>'
        )
    else:
        start_y = 64
        row_step = 32
        bar_x = 122
        segments = 14
        seg_w = 10
        seg_h = 10
        seg_gap = 3
        trough_w = segments * (seg_w + seg_gap) - seg_gap + 6

        for idx, (lang, val) in enumerate(items[:5]):
            y = start_y + idx * row_step
            pct = (val / total) * 100
            filled = max(1, min(segments, round((val / total) * segments))) if val > 0 else 0
            shade = BAR_SHADES[min(idx, len(BAR_SHADES) - 1)]
            display_lang = lang if len(lang) <= 11 else lang[:10] + "…"
            if mode == "repo":
                right_txt = f"{val} repo" + ("s" if val != 1 else "")
            else:
                right_txt = f"{pct:.1f}%"

            rows_text.append(
                f'  <text x="20" y="{y + 4}" font-family="{FONT_MONO}" font-size="11.5" font-weight="700" fill="{TEXT}">{escape(display_lang)}</text>'
            )
            # Pixel trough outline
            bar_pixels.append(
                f'    <rect x="{bar_x - 3}" y="{y - 8}" width="{trough_w}" height="{seg_h + 6}" fill="{BG}" stroke="{BORDER_INNER}" stroke-width="1" />'
            )
            for s in range(segments):
                sx = bar_x + s * (seg_w + seg_gap)
                color = shade if s < filled else GRID
                bar_pixels.append(
                    f'    <rect x="{sx}" y="{y - 5}" width="{seg_w}" height="{seg_h}" fill="{color}" />'
                )
            rows_text.append(
                f'  <text x="{width - 20}" y="{y + 4}" text-anchor="end" font-family="{FONT_MONO}" font-size="11" fill="{SUBTEXT}">{escape(right_txt)}</text>'
            )

    bar_pixels.append("  </g>")
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">',
        pixel_frame(width, height, title, subtitle, icon_name="diamond"),
        *bar_pixels,
        *rows_text,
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
    parser = argparse.ArgumentParser(description="Generate monochrome 8-bit GitHub stats SVG cards.")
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

    langs_repo_svg = render_langs_svg("SKILLS // REPO", "BY REPO", repo_langs, mode="repo")
    langs_bytes_svg = render_langs_svg("SKILLS // CODE", "BY CODE", bytes_langs, mode="bytes")

    (out_dir / "github-profile.svg").write_text(profile_svg, encoding="utf-8")
    (out_dir / "github-langs-repo.svg").write_text(langs_repo_svg, encoding="utf-8")
    (out_dir / "github-langs-bytes.svg").write_text(langs_bytes_svg, encoding="utf-8")
    print(f"Wrote 3 8-bit SVG cards to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
