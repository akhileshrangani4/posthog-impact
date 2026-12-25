"""Download every merged PostHog PR in the window from GitHub.

Run the stages in order: numbers, details, threads, long_prs.
`details` and `threads` skip PRs that are already on disk, so a stopped run can be restarted.
"""

import datetime as dt
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from pull_requests import DATA, is_person, read_rows

FIRST_DAY = dt.date(2026, 9, 10)
LAST_DAY = dt.date(2026, 12, 25)
WORKERS = 12
BATCH_SIZE = 25

THREAD_FIELDS = """isResolved isOutdated path resolvedBy{login}
comments(first:2){totalCount nodes{author{login __typename} createdAt body}}"""
REVIEW_FIELDS = "state body submittedAt author{login __typename} comments{totalCount}"
COMMIT_FIELDS = "commit{committedDate messageHeadline author{name user{login}}}"

REVIEWS_PER_PAGE = 80
COMMITS_PER_PAGE = 80
THREADS_PER_PAGE = 50
GITHUB_COMMIT_CAP = 250  # GitHub never lists more commits than this for one PR

PR_FIELDS = f"""number title body mergedAt changedFiles isCrossRepository
author{{login __typename}} assignees(first:10){{nodes{{login}}}}
reviews(first:{REVIEWS_PER_PAGE}){{totalCount nodes{{{REVIEW_FIELDS}}}}}
commits(first:{COMMITS_PER_PAGE}){{totalCount nodes{{{COMMIT_FIELDS}}}}}"""
PR_THREAD_FIELDS = f"number reviewThreads(first:{THREADS_PER_PAGE}){{totalCount nodes{{{THREAD_FIELDS}}}}}"


def github_token():
    result = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True)
    return result.stdout.strip()


TOKEN = github_token()


def graphql(query, tries=6):
    """Return the response data, or None when GitHub could not answer the query."""
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        json.dumps({"query": query}).encode(),
        {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json", "User-Agent": "repo-analysis"},
    )
    problem = ""
    for attempt in range(tries):
        try:
            response = json.load(urllib.request.urlopen(request, timeout=90))
            errors = [e for e in response.get("errors", []) if e.get("type") != "NOT_FOUND"]
            if not errors:
                return response["data"]
            problem = str(errors[0])[:200]
            if any(e.get("type") == "RATE_LIMITED" for e in errors):
                raise SystemExit("GitHub rate limit reached. Run the same stage again after it resets.")
            if errors[0].get("extensions", {}).get("code") == "undefinedField":
                raise SystemExit(problem)
        except urllib.error.HTTPError as error:
            problem = f"HTTP {error.code}"
            if error.code in (403, 429):
                time.sleep(int(error.headers.get("retry-after") or 60))
            query_too_heavy = error.code in (502, 504) and attempt >= 1
            if query_too_heavy:
                return None
        except (OSError, ValueError) as error:
            problem = repr(error)[:200]
        time.sleep(2 * (attempt + 1))
    print("gave up:", problem, file=sys.stderr)
    return None


def pull_numbers():
    """List the PRs twice, from git history and from GitHub search, so that neither can miss one unnoticed."""
    log = subprocess.run(
        ["git", "-C", str(DATA / "posthog.git"), "log", f"--since={FIRST_DAY}T00:00:00Z", "--format=%s"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    from_git = {int(match[1]) for title in log.splitlines() if (match := re.search(r"\(#(\d+)\)$", title))}

    days = [FIRST_DAY + dt.timedelta(i) for i in range((LAST_DAY - FIRST_DAY).days + 1)]
    with ThreadPoolExecutor(WORKERS) as pool:
        from_search = set().union(*pool.map(search_merged_on, days))

    print(f"git {len(from_git)}, search {len(from_search)}, only in git {len(from_git - from_search)}")
    json.dump({"git": sorted(from_git), "search": sorted(from_search)}, open(DATA / "numbers.json", "w"))


def search_merged_on(day):
    """GitHub search returns at most 1,000 results, so ask for one day at a time."""
    numbers, cursor = set(), ""
    while True:
        search = graphql(
            f'{{search(query:"repo:PostHog/posthog is:pr is:merged merged:{day}",type:ISSUE,first:100{cursor})'
            "{issueCount pageInfo{hasNextPage endCursor} nodes{...on PullRequest{number}}}}"
        )["search"]
        numbers |= {node["number"] for node in search["nodes"]}
        if not search["pageInfo"]["hasNextPage"]:
            break
        cursor = f',after:"{search["pageInfo"]["endCursor"]}"'
    if len(numbers) != search["issueCount"]:
        print(f"{day}: expected {search['issueCount']} PRs, got {len(numbers)}")
    return numbers


def pull_details(limit=None):
    numbers = json.load(open(DATA / "numbers.json"))
    download("details", sorted({*numbers["git"], *numbers["search"]}), PR_FIELDS, limit)


def pull_threads(limit=None):
    wanted = sorted({pr["number"] for pr in read_rows("details") if has_inline_comment_from_someone_else(pr)})
    download("threads", wanted, PR_THREAD_FIELDS, limit)


def has_inline_comment_from_someone_else(pr):
    pr_author = (pr["author"] or {}).get("login")
    for review in pr["reviews"]["nodes"]:
        reviewer = review["author"]
        if is_person(reviewer) and reviewer["login"] != pr_author and review["comments"]["totalCount"]:
            return True
    return False


def download(name, wanted, fields, limit):
    saved = {row["number"] for row in read_rows(name)}
    missing = [number for number in wanted if number not in saved][:limit]
    batches = [missing[i : i + BATCH_SIZE] for i in range(0, len(missing), BATCH_SIZE)]
    print(f"{name}: want {len(wanted)}, have {len(saved)}, fetching {len(missing)}", flush=True)

    with open(DATA / f"{name}.jsonl", "a") as file, ThreadPoolExecutor(WORKERS) as pool:
        jobs = [pool.submit(fetch_prs, batch, fields) for batch in batches]
        for done, job in enumerate(as_completed(jobs), 1):
            for row in job.result():
                file.write(json.dumps(row) + "\n")
            file.flush()
            if done % 50 == 0 or done == len(batches):
                print(f"{name}: batch {done} of {len(batches)}", flush=True)


def fetch_prs(numbers, fields):
    """Fetch several PRs in one query. If that is too heavy for GitHub, halve the batch and try again."""
    aliases = " ".join(f"p{number}:pullRequest(number:{number}){{{fields}}}" for number in numbers)
    data = graphql(f'{{repository(owner:"PostHog",name:"posthog"){{{aliases}}}}}')
    if data:
        return [pr for pr in data["repository"].values() if pr]
    if len(numbers) == 1:
        return []
    middle = len(numbers) // 2
    return fetch_prs(numbers[:middle], fields) + fetch_prs(numbers[middle:], fields)


def pull_long_prs():
    """Fetch the full lists for PRs whose threads, reviews or commits did not fit on one page."""
    details = list(read_rows("details"))
    many_reviews = [pr["number"] for pr in details if pr["reviews"]["totalCount"] > REVIEWS_PER_PAGE]
    many_commits = [pr["number"] for pr in details if pr["commits"]["totalCount"] > COMMITS_PER_PAGE]
    many_threads = [pr["number"] for pr in read_rows("threads") if pr["reviewThreads"]["totalCount"] > THREADS_PER_PAGE]
    jobs = [(number, "reviewThreads", THREAD_FIELDS) for number in dict.fromkeys(many_threads + many_reviews)]
    jobs += [(number, "reviews", REVIEW_FIELDS) for number in many_reviews]
    jobs += [(number, "commits", COMMIT_FIELDS) for number in many_commits]

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda job: fetch_full_list(*job), jobs))
    json.dump(results, open(DATA / "long_prs.json", "w"))
    print(f"long_prs: fetched {len(results)} full lists")


def fetch_full_list(number, kind, fields):
    nodes, cursor = [], ""
    while True:
        data = graphql(
            f'{{repository(owner:"PostHog",name:"posthog"){{pullRequest(number:{number}){{{kind}(first:50{cursor})'
            f"{{totalCount pageInfo{{hasNextPage endCursor}} nodes{{{fields}}}}}}}}}}}"
        )
        page = data["repository"]["pullRequest"][kind]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = f',after:"{page["pageInfo"]["endCursor"]}"'
    hit_commit_cap = kind == "commits" and len(nodes) >= GITHUB_COMMIT_CAP
    assert hit_commit_cap or len(nodes) == page["totalCount"], f"PR {number}: incomplete {kind}"
    return number, kind, nodes


if __name__ == "__main__":
    stage = sys.argv[1]
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else None
    if stage == "numbers":
        pull_numbers()
    elif stage == "details":
        pull_details(limit)
    elif stage == "threads":
        pull_threads(limit)
    elif stage == "long_prs":
        pull_long_prs()
    else:
        raise SystemExit(__doc__)
