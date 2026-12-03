#!/usr/bin/env python3
"""Generate themed Language Breakdown donut chart SVGs directly from the GitHub API."""
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
import json
import math
import os
from pathlib import Path
import subprocess
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
LOGIN = os.environ.get("GH_PROFILE_USER", "pathum-sb")
LANGS_COUNT = 5
SIZE_WEIGHT = 0.5
COUNT_WEIGHT = 0.5

THEMES = {
    "dark": {
        "bg": "#09142E",
        "title": "#3B82F6",
        "text": "#FFFFFF",
        "muted": "#94A3B8",
        "track": "#162544",
    },
    "light": {
        "bg": "#FFFFFF",
        "title": "#0066FF",
        "text": "#0B1F4B",
        "muted": "#475569",
        "track": "#E2E8F0",
    },
}


def get_token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    return subprocess.check_output(["gh", "auth", "token"], text=True).strip()


def graphql(token: str, query: str) -> dict:
    request = Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-analytics-refresh",
        },
    )
    with urlopen(request, timeout=30) as response:
        payload = json.load(response)
    if payload.get("errors") or not payload.get("data", {}).get("user"):
        raise RuntimeError(f"GitHub GraphQL error: {payload.get('errors')}")
    return payload["data"]["user"]


def fetch_languages(token: str) -> list[dict]:
    sizes: dict[str, int] = defaultdict(int)
    counts: dict[str, int] = defaultdict(int)
    colors: dict[str, str] = {}

    cursor = None
    while True:
        after_clause = f", after: {json.dumps(cursor)}" if cursor else ""
        query = f"""query {{
          user(login: {json.dumps(LOGIN)}) {{
            repositories(first: 100{after_clause}, privacy: PUBLIC, isFork: false, ownerAffiliations: OWNER) {{
              pageInfo {{ hasNextPage endCursor }}
              nodes {{
                languages(first: 10, orderBy: {{field: SIZE, direction: DESC}}) {{
                  edges {{
                    size
                    node {{ name color }}
                  }}
                }}
              }}
            }}
          }}
        }}"""
        repos = graphql(token, query)["repositories"]
        for repo in repos["nodes"]:
            for edge in repo["languages"]["edges"]:
                size = edge["size"]
                if size <= 0:
                    continue
                name = edge["node"]["name"]
                color = edge["node"].get("color") or "#3B82F6"
                sizes[name] += size
                counts[name] += 1
                colors[name] = color
        if not repos["pageInfo"]["hasNextPage"]:
            break
        cursor = repos["pageInfo"]["endCursor"]

    weighted = []
    for name, total_size in sizes.items():
        score = (total_size ** SIZE_WEIGHT) * (counts[name] ** COUNT_WEIGHT)
        weighted.append({"name": name, "color": colors[name], "score": score, "size": total_size})

    weighted.sort(key=lambda item: item["score"], reverse=True)
    top = weighted[:LANGS_COUNT]
    total_score = sum(item["score"] for item in top)
    if total_score <= 0:
        return []

    for item in top:
        item["pct"] = (item["score"] / total_score) * 100.0
    return top


def render_svg(langs: list[dict], palette: dict[str, str]) -> str:
    width = 437
    height = 270
    cx, cy = 330.0, 152.0
    radius = 60.0
    stroke_width = 22.0
    circumference = 2.0 * math.pi * radius

    desc = (
        ", ".join(f"{lang['name']} {lang['pct']:.2f}%" for lang in langs)
        if langs
        else "No language data available"
    )

    legend_items = []
    start_y = 88
    row_step = 35
    for idx, lang in enumerate(langs):
        y = start_y + idx * row_step
        name = escape(lang["name"])
        pct = f"{lang['pct']:.2f}%"
        color = escape(lang["color"])
        legend_items.append(
            f'    <g transform="translate(36, {y})">\n'
            f'      <circle cx="6" cy="-5" r="6" fill="{color}" />\n'
            f'      <text x="20" y="0" class="lang-name">{name}</text>\n'
            f'      <text x="195" y="0" class="lang-pct" text-anchor="end">{pct}</text>\n'
            f"    </g>"
        )

    donut_segments = [
        f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius:.1f}" fill="none" '
        f'stroke="{palette["track"]}" stroke-width="{stroke_width:.1f}" />'
    ]
    offset = 0.0
    for lang in langs:
        seg_len = circumference * (lang["pct"] / 100.0)
        gap = 1.5 if len(langs) > 1 and seg_len > 3.0 else 0.0
        draw_len = max(0.0, seg_len - gap)
        color = escape(lang["color"])
        donut_segments.append(
            f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius:.1f}" fill="none" '
            f'stroke="{color}" stroke-width="{stroke_width:.1f}" '
            f'stroke-dasharray="{draw_len:.3f} {circumference:.3f}" '
            f'stroke-dashoffset="{-offset:.3f}" '
            f'transform="rotate(-90 {cx:.1f} {cy:.1f})" />'
        )
        offset += seg_len

    legend_block = "\n".join(legend_items)
    donut_block = "\n".join(donut_segments)

    return f"""<?xml version='1.0' encoding='utf-8'?>
<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" role="img" aria-labelledby="titleId descId">
  <title id="titleId">Language Breakdown</title>
  <desc id="descId">{escape(desc)}</desc>
  <style>
    .header {{
      font: 600 22px 'Segoe UI', Ubuntu, Sans-Serif;
      fill: {palette['title']};
    }}
    .lang-name {{
      font: 400 15px 'Segoe UI', Ubuntu, "Helvetica Neue", Sans-Serif;
      fill: {palette['text']};
    }}
    .lang-pct {{
      font: 600 14px 'Segoe UI', Ubuntu, "Helvetica Neue", Sans-Serif;
      fill: {palette['muted']};
    }}
  </style>
  <rect data-testid="card-bg" x="0.5" y="0.5" rx="4.5" width="{width - 1}" height="{height - 1}" fill="{palette['bg']}" />
  <g data-testid="card-title" transform="translate(36, 43)">
    <text x="0" y="0" class="header">Language Breakdown</text>
  </g>
  <g data-testid="lang-legend">
{legend_block}
  </g>
  <g data-testid="lang-donut">
{donut_block}
  </g>
</svg>
"""


def summarize(lines: list[str]) -> None:
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")


def main() -> None:
    token = get_token()
    stamp = datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")
    langs = fetch_languages(token)
    if not langs:
        raise RuntimeError("No language data returned from GitHub")

    summarize(
        [
            "### Language breakdown",
            f"- Updated: {stamp}",
            *[f"- {lang['name']}: **{lang['pct']:.2f}%**" for lang in langs],
            "",
        ]
    )

    for theme, palette in THEMES.items():
        svg = render_svg(langs, palette)
        target = ROOT / "assets" / f"langs-{theme}.svg"
        target.write_text(svg, encoding="utf-8")
        print(f"Updated {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
