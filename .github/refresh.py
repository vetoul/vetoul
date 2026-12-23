"""Refresh the public contribution list with Python 3 and an authenticated gh CLI."""

import json
import re
import subprocess
from collections import Counter
from pathlib import Path

LOGIN = "vetoul"
README = Path(__file__).resolve().parents[1] / "README.md"
START = "<!-- contributions:start -->"
END = "<!-- contributions:end -->"
LIMIT = 5

# Handwritten highlights. Never publish arbitrary PR titles or author details.
HIGHLIGHTS = {
    "python/typeshed": "Improved type hints for `boltons` and `jsonschema`.",
    "querz/mcaselector": "Fixed map caching and chunk selection in Minecraft worlds.",
}


def public_repos(connection, fields):
    """Paginate both merged PRs and repositories with attributed commits."""
    query = """
        fragment Repo on Repository { nameWithOwner visibility isFork stargazerCount }
        query($login: String!, $endCursor: String) {
          user(login: $login) {
            results: %s {
              pageInfo { hasNextPage endCursor }
              nodes { %s }
            }
          }
        }
    """ % (connection, fields)
    raw = subprocess.check_output([
        "gh", "api", "graphql", "--paginate", "--slurp",
        "-f", f"login={LOGIN}", "-f", f"query={query}",
    ])
    pages = json.loads(raw)
    if not pages or pages[-1]["data"]["user"]["results"]["pageInfo"]["hasNextPage"]:
        raise RuntimeError("Missing GitHub results")
    for page in pages:
        if page.get("errors"):
            raise RuntimeError("Incomplete GitHub response")
        for node in page["data"]["user"]["results"]["nodes"]:
            repo = node.get("repository", node)
            if not repo or repo["visibility"] != "PUBLIC" or repo["isFork"]:
                continue
            name = repo["nameWithOwner"]
            if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", name):
                raise ValueError("Unexpected repository identifier")
            if name.split("/")[0].lower() != LOGIN:
                yield name, repo["stargazerCount"]


def render(merges, commits):
    stars = dict(commits)
    counts = Counter()
    for name, count in merges:
        stars[name] = count
        counts[name] += 1
    if not stars:
        raise RuntimeError("No contributions returned. Keeping the previous README.")

    top = sorted(stars, key=lambda name: (-stars[name], -counts[name], name.lower()))
    entries = []
    for name in top[:LIMIT]:
        url = f"https://github.com/{name}"
        n = counts[name]
        if n:
            link = f"{url}/pulls?q=is%3Apr+is%3Amerged+author%3A{LOGIN}"
            label = f"{n} merged PR" + ("s" if n != 1 else "")
        else:
            link = f"{url}/commits?author={LOGIN}"
            label = "Commits"
        total = stars[name]
        display = str(total) if total < 1000 else f"{total / 1000:.1f}k"
        row = f"**[{name}]({url})** · ★ {display} · [{label}]({link})"
        if highlight := HIGHLIGHTS.get(name.lower()):
            row += "\\\n" + highlight
        entries.append(row)
    return "\n\n".join(entries)


def update(text, entries):
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) >= text.index(END):
        raise ValueError("Expected one pair of contribution markers")
    return text.split(START)[0] + START + "\n" + entries + "\n" + END + text.split(END)[1]


if __name__ == "__main__":
    merges = public_repos(
        "pullRequests(first: 100, after: $endCursor, states: MERGED)",
        "repository { ...Repo }",
    )
    commits = public_repos(
        "repositoriesContributedTo(first: 100, after: $endCursor, privacy: PUBLIC, "
        "includeUserRepositories: false, contributionTypes: [COMMIT])",
        "...Repo",
    )
    old = README.read_text(encoding="utf-8")
    new = update(old, render(merges, commits))
    if new != old:
        README.write_text(new, encoding="utf-8", newline="\n")
