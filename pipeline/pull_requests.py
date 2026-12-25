"""Load the downloaded PRs and commits, and decide which engineer gets the credit for each PR."""

import datetime as dt
import json
import re
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def load():
    """Return the merged PRs by number, the review threads by PR number, and the logins of PostHog engineers."""
    prs = {pr["number"]: pr for pr in read_rows("details") if pr["mergedAt"]}
    threads = {pr["number"]: pr["reviewThreads"]["nodes"] for pr in read_rows("threads")}
    for number, kind, nodes in json.load(open(DATA / "long_prs.json")):
        if kind == "reviewThreads":
            threads[number] = nodes
        elif number in prs:
            prs[number][kind]["nodes"] = nodes

    engineers = {pr["author"]["login"] for pr in prs.values() if is_person(pr["author"]) and has_write_access(pr)}
    for pr in prs.values():
        pr["owner"] = find_owner(pr, engineers)
        pr["kind"], pr["scope"] = parse_title(pr["title"])
    return prs, threads, engineers


def read_rows(name):
    path = DATA / f"{name}.jsonl"
    if not path.exists():
        return
    for line in open(path):
        try:
            yield json.loads(line)
        except ValueError:  # a stopped download can leave a half-written line
            continue


def has_write_access(pr):
    """Outside contributors have to open their PR from a fork. PostHog engineers push a branch to the repo."""
    return not pr["isCrossRepository"]


def is_person(account):
    return bool(account) and account["__typename"] == "User"


def find_owner(pr, engineers):
    """Credit the author. For a bot's PR, credit the assigned engineer, or else the one with the most commits."""
    if is_person(pr["author"]):
        return pr["author"]["login"]

    for assignee in pr["assignees"]["nodes"]:
        if assignee["login"] in engineers:
            return assignee["login"]

    commit_authors = [(node["commit"]["author"] or {}).get("user") or {} for node in pr["commits"]["nodes"]]
    commits_by_engineer = Counter(a["login"] for a in commit_authors if a.get("login") in engineers)
    if commits_by_engineer:
        return commits_by_engineer.most_common(1)[0][0]
    return None


def parse_title(title):
    """Split a title such as "feat(insights): add export" into its kind and scope."""
    match = re.match(r"\s*(\w+)(?:\(([^)]*)\))?!?:", title)
    if not match:
        return "other", ""
    return match[1].lower(), (match[2] or "").lower()


def agent_worked_alone(pr):
    """PostHog's PR template asks how much of the work an agent did."""
    match = re.search(r"\*\*Autonomy:\*\*\s*([^\n]+)", pr["body"] or "")
    return bool(match) and match[1].lower().startswith("fully auto")


def parse_time(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def read_commits():
    """Yield each commit on master from gitlog.txt, whose format is set in run.sh."""
    for record in open(DATA / "gitlog.txt").read().split("\x01")[1:]:
        header, _, changes = record.partition("\n")
        committed_at, author_name, title = header.split("\x02")
        pr_number = re.search(r"\(#(\d+)\)$", title)
        yield {
            "at": parse_time(committed_at),
            "author": author_name,
            "pr": int(pr_number[1]) if pr_number else None,
            "files": [tuple(line.split("\t", 1)) for line in changes.strip().split("\n") if "\t" in line],
        }
