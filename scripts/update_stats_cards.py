#!/usr/bin/env python3
"""Refresh themed GitHub stats cards while keeping the logo separate from the rank ring."""
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
LOGIN = os.environ.get("GH_PROFILE_USER", "pathum-sb")
THEMES = {
    "dark": {"bg_color": "09142E", "title_color": "3B82F6", "text_color": "38BDAE", "icon_color": "BF91F3"},
    "light": {"bg_color": "FFFFFF", "title_color": "0066FF", "text_color": "0B1F4B", "icon_color": "0066FF"},
}
SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
MAX_FETCH_ATTEMPTS = 4
RETRYABLE_HTTP_STATUSES = {408, 425, 429, 500, 502, 503, 504}
RETRY_BACKOFF_SECONDS = (1, 2, 4)


class CardUnavailable(RuntimeError):
    """Raised when the card provider stays unavailable after bounded retries."""


class InvalidCardSvg(RuntimeError):
    """Raised when a provider response is not a usable stats-card SVG."""


def get_token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    return subprocess.check_output(["gh", "auth", "token"], text=True).strip()


def graphql(query: str, token: str) -> dict:
    request = Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        payload = json.load(response)
    if payload.get("errors") or not payload.get("data", {}).get("user"):
        raise RuntimeError(f"GitHub did not return complete stats: {payload.get('errors')}")
    return payload["data"]["user"]


def fetch_card_svg(url: str) -> str:
    """Fetch a card, retrying temporary HTTP and network failures with bounded backoff."""
    for attempt in range(MAX_FETCH_ATTEMPTS):
        try:
            with urlopen(url, timeout=30) as response:
                try:
                    svg = response.read().decode("utf-8")
                except UnicodeDecodeError as error:
                    raise InvalidCardSvg("provider returned non-UTF-8 content") from error
            if "Something went wrong" in svg:
                raise InvalidCardSvg("provider returned an error page")
            return svg
        except HTTPError as error:
            if error.code not in RETRYABLE_HTTP_STATUSES:
                raise
            failure = error
        except (URLError, TimeoutError, ConnectionError) as error:
            failure = error

        if attempt < MAX_FETCH_ATTEMPTS - 1:
            delay = RETRY_BACKOFF_SECONDS[min(attempt, len(RETRY_BACKOFF_SECONDS) - 1)]
            print(
                f"Stats-card provider temporarily unavailable ({failure}); retrying in {delay}s "
                f"({attempt + 1}/{MAX_FETCH_ATTEMPTS - 1})",
                file=sys.stderr,
            )
            time.sleep(delay)

    raise CardUnavailable(f"provider unavailable after {MAX_FETCH_ATTEMPTS} attempts: {failure}")


def find_required(root: ET.Element, predicate, description: str) -> ET.Element:
    element = next((item for item in root.iter() if predicate(item)), None)
    if element is None:
        raise InvalidCardSvg(f"provider SVG omitted required {description}")
    return element


def _refresh_card(theme: str, colors: dict, metrics: dict[str, int]) -> None:
    params = {
        "username": LOGIN,
        "show_icons": "true",
        "hide": "issues",
        "rank_icon": "github",
        "custom_title": "Stats",
        "card_width": "410",
        "line_height": "45",
        "hide_border": "true",
        "disable_animations": "true",
        "text_bold": "false",
        "ring_color": colors["bg_color"],
        **colors,
    }
    url = "https://github-readme-stats.vercel.app/api?" + urlencode(params)
    target = ROOT / "assets" / f"stats-{theme}.svg"
    try:
        svg = fetch_card_svg(url)
    except CardUnavailable as error:
        print(
            f"::warning file=assets/stats-{theme}.svg::Could not refresh card ({error}); "
            "skipping this card and keeping the previous SVG",
            file=sys.stderr,
        )
        return

    root = ET.fromstring(svg)
    style = find_required(root, lambda el: el.tag == f"{{{SVG_NS}}}style", "style element")
    if style.text is None:
        raise InvalidCardSvg("provider SVG has an empty style element")
    style.text = style.text.replace("font: 600 18px", "font: 600 22px")
    style.text = style.text.replace("font: 600 14px", "font: 400 18px")
    style.text = style.text.replace(".stat { font-size:12px; }", ".stat { font-size:18px; }")
    title = find_required(root, lambda el: el.get("data-testid") == "card-title", "card title")
    title.set("transform", "translate(36, 43)")
    body = find_required(root, lambda el: el.get("data-testid") == "main-card-body", "main card body")
    body.set("transform", "translate(0, 80)")
    logo = find_required(root, lambda el: el.get("data-testid") == "github-rank-icon", "GitHub logo")
    rank = find_required(root, lambda el: el.get("data-testid") == "rank-circle", "rank group")
    for name in metrics:
        find_required(root, lambda el, name=name: el.get("data-testid") == name, f"{name} stat")

    rank.set("transform", "translate(375, 60)")
    for child in list(rank):
        if child.tag == f"{{{SVG_NS}}}circle":
            rank.remove(child)
    logo.set("x", "-65")
    logo.set("y", "-57")
    logo.set("width", "120")
    logo.set("height", "120")
    for path in logo.iter(f"{{{SVG_NS}}}path"):
        path.set("fill", f"#{colors['icon_color']}")
    document_title = root.find(f"{{{SVG_NS}}}title")
    if document_title is not None:
        document_title.text = "GitHub stats"
    labels = {
        "Total Stars Earned:": "Total Stars:",
        "Total Commits (last year):": "Commit contributions:",
        "Contributed to (last year):": "Repos contributed to:",
    }
    for el in root.iter():
        if el.tag == f"{{{SVG_NS}}}g" and el.get("transform") == "translate(25, 0)":
            el.set("transform", "translate(36, 0)")
        if el.tag == f"{{{SVG_NS}}}text":
            if el.text in labels:
                el.text = labels[el.text]
            if el.get("class", "").startswith("stat "):
                el.set("y", "22")
            if el.get("data-testid") in {"stars", "commits", "prs", "contribs"}:
                el.set("x", "235")
        if el.get("data-testid") == "icon":
            el.set("y", "4")
        if el.get("data-testid") in metrics:
            el.text = str(metrics[el.get("data-testid")])
        if el.tag == f"{{{SVG_NS}}}desc":
            el.text = (
                f"Stars: {metrics['stars']}, Commit contributions: {metrics['commits']}, "
                f"Pull requests: {metrics['prs']}, Repositories contributed to: {metrics['contribs']}"
            )

    target.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
    print(f"Updated {target.relative_to(ROOT)}")


def refresh_card(theme: str, colors: dict, metrics: dict[str, int]) -> None:
    try:
        _refresh_card(theme, colors, metrics)
    except (InvalidCardSvg, ET.ParseError) as error:
        print(
            f"::warning file=assets/stats-{theme}.svg::Could not refresh card ({error}); "
            "skipping this card and keeping the previous SVG",
            file=sys.stderr,
        )


def summarize(lines: list[str]) -> None:
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")


def main() -> None:
    token = get_token()
    now = datetime.now(timezone.utc)
    year = now.year
    stamp = now.strftime("%d %b %Y %H:%M UTC")

    # Discover the account's start year instead of hard-coding it.
    meta = graphql(f'query {{ user(login:"{LOGIN}") {{ createdAt }} }}', token)
    start_year = int(meta["createdAt"][:4])
    years = list(range(start_year, year + 1))

    year_queries = " ".join(
        f'''y{y}: contributionsCollection(from:"{y}-01-01T00:00:00Z",to:"{y}-12-31T23:59:59Z") {{
          totalCommitContributions
          commitContributionsByRepository(maxRepositories: 100) {{ repository {{ nameWithOwner }} }}
          pullRequestContributionsByRepository(maxRepositories: 100) {{ repository {{ nameWithOwner }} }}
          issueContributionsByRepository(maxRepositories: 100) {{ repository {{ nameWithOwner }} }}
          pullRequestReviewContributionsByRepository(maxRepositories: 100) {{ repository {{ nameWithOwner }} }}
        }}'''
        for y in years
    )
    query = f'''query {{ user(login:"{LOGIN}") {{
      pullRequests {{ totalCount }}
      repositories(first:100,privacy:PUBLIC,isFork:false,ownerAffiliations:OWNER) {{
        totalCount
        pageInfo {{ hasNextPage endCursor }}
        nodes {{ stargazerCount }}
      }}
      {year_queries}
    }} }}'''
    user = graphql(query, token)

    # The star total must not silently stop at the first 100 repositories.
    starred_repos = [repo["stargazerCount"] for repo in user["repositories"]["nodes"]]
    page_info = user["repositories"]["pageInfo"]
    while page_info["hasNextPage"]:
        cursor = json.dumps(page_info["endCursor"])
        page = graphql(
            f'''query {{ user(login:"{LOGIN}") {{
              repositories(first:100,after:{cursor},privacy:PUBLIC,isFork:false,ownerAffiliations:OWNER) {{
                pageInfo {{ hasNextPage endCursor }}
                nodes {{ stargazerCount }}
              }}
            }} }}''',
            token,
        )["repositories"]
        starred_repos.extend(repo["stargazerCount"] for repo in page["nodes"])
        page_info = page["pageInfo"]

    contributed_repositories = set()
    for y in years:
        collection = user[f"y{y}"]
        for key in (
            "commitContributionsByRepository",
            "pullRequestContributionsByRepository",
            "issueContributionsByRepository",
            "pullRequestReviewContributionsByRepository",
        ):
            contributed_repositories.update(item["repository"]["nameWithOwner"] for item in collection[key])

    metrics = {
        "stars": sum(starred_repos),
        "commits": sum(user[f"y{y}"]["totalCommitContributions"] for y in years),
        "prs": user["pullRequests"]["totalCount"],
        "contribs": len(contributed_repositories),
    }

    summarize([
        "### GitHub stats",
        f"- Updated: {stamp}",
        f"- Stars: **{metrics['stars']}**",
        f"- Commit contributions ({start_year}–{year}): **{metrics['commits']}**",
        f"- Pull requests: **{metrics['prs']}**",
        f"- Repositories contributed to: **{metrics['contribs']}**",
        "",
    ])

    for theme, colors in THEMES.items():
        refresh_card(theme, colors, metrics)


if __name__ == "__main__":
    main()
