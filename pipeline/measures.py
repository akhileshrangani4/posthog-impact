"""Count who built on each engineer's work, and whose work each engineer improved.

There is no AI here. Every count keeps the PR numbers behind it, so the page can link to them.
"""

import datetime as dt
import re
from collections import defaultdict

from pull_requests import is_person, parse_time, read_commits

PR_LINK = r"(?:\[?(?:PostHog/posthog)?#|https://github\.com/PostHog/posthog/pull/)(\d{4,6})"

CODE_FILE = re.compile(r"\.(py|tsx?|jsx?|rs|go|sql|scss|hog|proto|sh)$")
GENERATED_OR_TEST_FILE = re.compile(
    r"generated|__snapshots__|\.snap$|\.ambr$|migrations/|/tests?/|test_|\.test\.|\.spec\.|_test\.|\.lock$"
    r"|__init__\.py$|/dist/"
)
FEATURE_KINDS = ("feat", "perf", "refactor")
SWEEPING_CHANGE_FILES = 60

SAYS_IT_BUILDS_ON = re.compile(
    r"(?:builds? on|built on|stacked on|on top of|follow(?:s|ing)?(?:[- ]up)?(?: to| from| of)?|extends|depends on"
    r"|based on|landed in|added in|shipped in|introduced in|uses|reuses|thanks to)"
    r"\s+(?:the\s+)?(?:\w+\s+){0,3}?" + PR_LINK,
    re.I,
)

WRITTEN_BY_AGENT = re.compile(
    r"automated review|agent review|ai agent reviewing|\bon behalf of @|did not review this|🤖|\bagent ·"
    r"|reviewed by (claude|codex)|generated (by|with) (claude|codex)",
    re.I,
)

NAMES_THE_CAUSE = re.compile(
    r"(?:\breverts|(?:\bregression|\bbug|\bissue|\bproblem|\bbreakage|\bgap|\bwas|\bwere|\bis|\bI|[.\-*:]\s|^)"
    r"\s*introduced (?:by|in|with)|\bregression (?:from|came in with|in|since)|\bregressed (?:by|in|with)"
    r"|\bcaused by|\bbroke(?:n)? (?:by|in|since|with)|\bbroken after)"
    r"\s+(?!before)(?:the\s+)?(?:\w+\s+){0,2}?" + PR_LINK,
    re.I | re.M,
)
SINCE_PR = re.compile(
    r"(?:^\s*[-*]?\s*|\.\s+)Since\s+(?:the\s+(?:deploy|merge|release|rollout|migration)\s+(?:of|in)\s+)?" + PR_LINK,
    re.M,
)
DENIAL = re.compile(r"\b(no|not|search|duplicate|without|unrelated)\b[^.\n]{0,60}$", re.I)
PROBLEM_SECTION = re.compile(r"^#+\s*Problem\s*$(.*?)(?=^#+\s|\Z)", re.M | re.S | re.I)


def built_on(prs):
    """Return {engineer: {other engineer: [evidence]}}.

    The other engineer added a feature to a file the engineer created, or their PR says it builds on
    the engineer's PR.
    """
    evidence = defaultdict(lambda: defaultdict(list))
    add_file_evidence(prs, evidence)
    add_mention_evidence(prs, evidence)
    put_strongest_evidence_first(evidence)
    return evidence


def add_file_evidence(prs, evidence):
    created_by = {}  # file path -> (engineer, PR number)
    for commit in sorted(read_commits(), key=lambda commit: commit["at"]):
        pr = prs.get(commit["pr"])
        if not pr:
            continue
        adds_feature = pr["owner"] and pr["kind"] in FEATURE_KINDS and len(commit["files"]) <= SWEEPING_CHANGE_FILES
        deleted = {file_name(path): path for status, path in commit["files"] if status == "D"}
        for status, path in commit["files"]:
            if not CODE_FILE.search(path) or GENERATED_OR_TEST_FILE.search(path):
                continue
            if status == "A":
                creator = find_creator(path, pr, deleted, created_by)
                if creator:
                    created_by[path] = creator
            elif status != "D" and adds_feature and path in created_by:
                engineer, created_in = created_by[path]
                if engineer and engineer != pr["owner"]:
                    evidence[engineer][pr["owner"]].append({"by": pr["number"], "on": created_in, "path": path})


def find_creator(path, pr, deleted, created_by):
    """A moved file keeps its first creator. A file split out by a refactor has no creator."""
    moved_from = deleted.get(file_name(path))
    if moved_from:
        return created_by.get(moved_from)
    if pr["kind"] == "refactor":
        return None
    return pr["owner"], pr["number"]


def file_name(path):
    return path.rsplit("/", 1)[-1]


def add_mention_evidence(prs, evidence):
    for pr in prs.values():
        if not pr["owner"] or pr["kind"] in ("fix", "revert"):
            continue
        for number in {int(n) for n in SAYS_IT_BUILDS_ON.findall(pr["body"] or "")}:
            earlier = prs.get(number)
            if earlier and earlier["owner"] and earlier["owner"] != pr["owner"]:
                evidence[earlier["owner"]][pr["owner"]].append({"by": pr["number"], "on": number, "path": None})


def put_strongest_evidence_first(evidence):
    """The page shows the first item: a mention in the PR, or else the file that the fewest people touch."""
    people_per_file = defaultdict(set)
    for others in evidence.values():
        for other, items in others.items():
            for item in items:
                people_per_file[item["path"]].add(other)
    for others in evidence.values():
        for items in others.values():
            items.sort(key=lambda item: (item["path"] is not None, len(people_per_file[item["path"]]), item["by"]))


def helped(prs, threads):
    """Return {reviewer: {engineer helped: [PR numbers]}} and how many agent-written reviews were left out.

    A review counts when the code changed after it.
    """
    helped_by = defaultdict(lambda: defaultdict(list))
    agent_written = 0
    for number, pr in prs.items():
        if not pr["owner"]:
            continue
        own_logins = (pr["owner"], (pr["author"] or {}).get("login"))
        reviewers = {}  # a dict and not a set, because it keeps the order

        for thread in threads.get(number, []):
            comments = thread["comments"]["nodes"]
            if not comments or not is_other_person(comments[0]["author"], own_logins):
                continue
            if WRITTEN_BY_AGENT.search(comments[0]["body"]):
                agent_written += 1
            elif thread["isOutdated"]:  # GitHub sets this when the commented lines change
                reviewers[comments[0]["author"]["login"]] = True

        for review in pr["reviews"]["nodes"]:
            if review["state"] != "CHANGES_REQUESTED" or not is_other_person(review["author"], own_logins):
                continue
            if WRITTEN_BY_AGENT.search(review["body"] or ""):
                agent_written += 1
            elif has_commit_after(pr, parse_time(review["submittedAt"])):
                reviewers[review["author"]["login"]] = True

        for reviewer in reviewers:
            helped_by[reviewer][pr["owner"]].append(number)
    return helped_by, agent_written


def is_other_person(account, own_logins):
    return is_person(account) and account["login"] not in own_logins


def has_commit_after(pr, moment):
    commits = [node["commit"] for node in pr["commits"]["nodes"]]
    return any(
        parse_time(commit["committedDate"]) > moment
        for commit in commits
        if not commit["messageHeadline"].lower().startswith("merge ")
    )


def later_fixes(prs, days=14):
    """Return {PR number: [fixes and reverts merged within `days` that name it as the cause]}."""
    fixes = {}
    for pr in prs.values():
        is_fix = pr["kind"] in ("fix", "revert") or pr["title"].lower().startswith("revert")
        if not is_fix:
            continue
        for number in named_causes(pr):
            cause = prs.get(number)
            if not cause or number == pr["number"]:
                continue
            gap = parse_time(pr["mergedAt"]) - parse_time(cause["mergedAt"])
            if dt.timedelta(0) <= gap <= dt.timedelta(days):
                fixes.setdefault(number, []).append(pr["number"])
    return fixes


def named_causes(pr):
    body = pr["body"] or ""
    text = pr["title"] + "\n" + body
    causes = set()
    problem = PROBLEM_SECTION.search(body)
    if problem:
        causes |= {int(number) for number in SINCE_PR.findall(problem[1])}
    for match in NAMES_THE_CAUSE.finditer(text):
        words_before = text[max(0, match.start() - 80) : match.start()]
        if not DENIAL.search(words_before):
            causes.add(int(match[1]))
    return causes
