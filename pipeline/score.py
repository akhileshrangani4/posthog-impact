"""Choose whose projects the AI reads, then rank them and write the data for the page.

`shortlist` writes shortlist.json. `rank` writes page.json.
"""

import json
import random
import sys
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass

import measures
import points
from pull_requests import DATA, agent_worked_alone, is_person, load, read_commits

RANKING_TESTS = 9000


@dataclass
class Evidence:
    prs: dict  # PR number -> PR
    prs_by_engineer: dict  # login -> [PR]
    pr_count: Counter
    built_on: dict  # login -> {other engineer: [evidence]}
    helped: dict  # login -> {engineer helped: [PR numbers]}
    later_fixes: dict  # PR number -> [PR numbers]
    agent_written_reviews: int


def gather_evidence():
    prs, threads, engineers = load()
    built_on = measures.built_on(prs)
    helped, agent_written_reviews = measures.helped(prs, threads)
    later_fixes = measures.later_fixes(prs)

    prs_by_engineer = defaultdict(list)
    for pr in prs.values():
        if pr["owner"] not in engineers:
            pr["owner"] = None
        else:
            prs_by_engineer[pr["owner"]].append(pr)
    return Evidence(
        prs=prs,
        prs_by_engineer=prs_by_engineer,
        pr_count=Counter({login: len(own_prs) for login, own_prs in prs_by_engineer.items()}),
        built_on=keep_engineers(built_on, engineers),
        helped=keep_engineers(helped, engineers),
        later_fixes=later_fixes,
        agent_written_reviews=agent_written_reviews,
    )


def keep_engineers(links, engineers):
    """Drop outside contributors from both sides."""
    return {
        login: {other: items for other, items in others.items() if other in engineers}
        for login, others in links.items()
        if login in engineers
    }


def write_shortlist():
    """Pick everyone who could plausibly be in the top five, so that the AI does not have to read all 178."""
    evidence = gather_evidence()
    everyone = list(evidence.pr_count)
    features, areas = {}, {}
    for login, own_prs in evidence.prs_by_engineer.items():
        feature_prs = [pr for pr in own_prs if pr["kind"] == "feat"]
        features[login] = len(feature_prs)
        prs_per_area = Counter(pr["scope"] for pr in feature_prs if pr["scope"])
        areas[login] = sum(count >= 2 for count in prs_per_area.values())
    built_on = {login: len(others) for login, others in evidence.built_on.items()}
    helped = {login: len(others) for login, others in evidence.helped.items()}

    by_built_on, by_helped = percentiles(built_on, everyone), percentiles(helped, everyone)
    by_features, by_areas = percentiles(features, everyone), percentiles(areas, everyone)
    overall = {
        login: (by_built_on[login] + by_helped[login] + (by_features[login] + by_areas[login]) / 2) / 3
        for login in everyone
    }
    shortlist = {
        *leaders(overall, 28),
        *leaders(built_on, 8),
        *leaders(helped, 8),
        *leaders(features, 8),
        *leaders(evidence.pr_count, 6),
        *leaders(areas, 6),
    }
    json.dump(sorted(shortlist), open(DATA / "shortlist.json", "w"))
    print(f"shortlisted {len(shortlist)} of {len(everyone)} engineers")


def percentiles(counts, logins):
    ascending = sorted(counts.get(login, 0) for login in logins)
    return {login: bisect_left(ascending, counts.get(login, 0)) / len(ascending) for login in logins}


def leaders(values, how_many):
    return sorted(values, key=lambda login: (-values[login], login))[:how_many]


def write_ranking():
    evidence = gather_evidence()
    projects = json.load(open(DATA / "projects.json"))
    logins = list(projects)
    built_on = {login: len(evidence.built_on.get(login, {})) for login in logins}
    helped = {login: len(evidence.helped.get(login, {})) for login in logins}

    shipped = {login: points.shipped_points(projects[login]) for login in logins}
    shares = [share_of_best(shipped), share_of_best(built_on), share_of_best(helped)]
    average = {login: sum(share[login] for share in shares) / 3 for login in logins}
    top_five_rate = test_ranking(projects, built_on, helped)
    names = display_names(evidence.prs)

    people = []
    for login in sorted(logins, key=lambda login: -average[login]):
        summary = {
            "login": login,
            "name": names.get(login, login),
            "prs": evidence.pr_count[login],
            "prRank": 1 + sum(count > evidence.pr_count[login] for count in evidence.pr_count.values()),
            "shipped": round(shares[0][login], 4),
            "shipPts": round(shipped[login], 1),
            "built": built_on[login],
            "builtN": round(shares[1][login], 4),
            "helped": helped[login],
            "helpedN": round(shares[2][login], 4),
            "hold": round(top_five_rate[login], 3),
        }
        people.append(summary | supporting_prs(login, projects[login], evidence, names))

    page = {"meta": describe_data(evidence, len(logins)), "people": people}
    json.dump(page, open(DATA / "page.json", "w"), separators=(",", ":"))
    for rank, person in enumerate(people[:5], 1):
        print(rank, person["name"], person["shipPts"], person["built"], person["helped"], f"{person['hold']:.0%}")


def share_of_best(values):
    best = max(values.values()) or 1
    return {login: value / best for login, value in values.items()}


def share_of_people_beaten(values):
    return {
        login: sum(other < value for other in values.values()) / (len(values) - 1) for login, value in values.items()
    }


def test_ranking(projects, built_on, helped):
    """Rank everyone again with random weights and other scoring choices. Return how often each makes the top 5."""
    flatter_size = {"new_product": 2, "new_capability": 1.5, "improvement": 1, "upkeep": 0.5}
    steeper_size = {"new_product": 4, "new_capability": 2, "improvement": 1, "upkeep": 0}
    point_rules = [
        (points.SIZE, points.REACH),
        (steeper_size, points.REACH | {"most_customers": 3, "all_engineers": 3}),
        (flatter_size, points.REACH | {"most_customers": 1.5, "all_engineers": 1.5}),
    ]
    scorings = []
    for size, reach in point_rules:
        for next_share in (0.5, 0.7, 0.9):
            shipped = {
                login: points.shipped_points(own_projects, size, reach, next_share)
                for login, own_projects in projects.items()
            }
            for scale in (share_of_best, share_of_people_beaten):
                scorings.append([scale(shipped), scale(built_on), scale(helped)])

    rng = random.Random(11)
    times_in_top_five = Counter()
    for test in range(RANKING_TESTS):
        scoring = scorings[test % len(scorings)]
        weights = [rng.expovariate(1) for _ in scoring]
        total = {login: sum(w * share[login] for w, share in zip(weights, scoring)) for login in projects}
        times_in_top_five.update(sorted(projects, key=lambda login: -total[login])[:5])
    return {login: times_in_top_five[login] / RANKING_TESTS for login in projects}


def display_names(prs):
    """Use the name each person puts on their commits most often."""
    names = defaultdict(Counter)
    for commit in read_commits():
        pr = prs.get(commit["pr"])
        if pr and is_person(pr["author"]):
            names[pr["author"]["login"]][commit["author"]] += 1
    return {login: counts.most_common(1)[0][0] for login, counts in names.items()}


def supporting_prs(login, projects, evidence, names):
    """Everything the page lists when you open a person."""
    prs, own_prs = evidence.prs, evidence.prs_by_engineer[login]

    def with_title(number):
        return {"n": number, "t": prs[number]["title"]}

    def most_first(others):
        return sorted(others.items(), key=lambda other: -len(other[1]))

    fixed_later = [pr["number"] for pr in own_prs if pr["number"] in evidence.later_fixes]
    strongest_first = sorted(projects, key=lambda project: (-points.project_points(project), -len(project["prs"])))
    return {
        "auto": round(sum(agent_worked_alone(pr) for pr in own_prs) / len(own_prs), 3),
        "trouble": [with_title(number) | {"by": evidence.later_fixes[number]} for number in fixed_later[:30]],
        "troubleN": len(fixed_later),
        "ini": [
            {
                "name": project["name"],
                "what": project["what"],
                "level": project["level"],
                "pts": points.project_points(project),
                "n": len(project["prs"]),
                "prs": [with_title(number) for number in project["read_prs"]],
                "facts": project["facts"],
            }
            for project in strongest_first
        ],
        "builtBy": [
            {
                "who": names.get(other, other),
                "n": len(items),
                "ev": items[0] | {"t": prs[items[0]["on"]]["title"], "byT": prs[items[0]["by"]]["title"]},
            }
            for other, items in most_first(evidence.built_on.get(login, {}))
        ],
        "helpedWho": [
            {"who": names.get(other, other), "n": len(numbers), "prs": numbers[:4], "t": prs[numbers[0]]["title"]}
            for other, numbers in most_first(evidence.helped.get(login, {}))
        ],
    }


def describe_data(evidence, people_read):
    prs = evidence.prs.values()
    merge_times = [pr["mergedAt"] for pr in prs]
    return {
        "prs": len(prs),
        "engineers": len(evidence.pr_count),
        "read": people_read,
        "first": min(merge_times),
        "last": max(merge_times),
        "noOwner": sum(pr["owner"] is None for pr in prs),
        "bot": sum(not is_person(pr["author"]) for pr in prs),
        "autoShare": round(sum(agent_worked_alone(pr) for pr in prs) / len(prs), 3),
        "agentReviews": evidence.agent_written_reviews,
        "N": RANKING_TESTS,
        "troubleShare": round(len(evidence.later_fixes) / len(prs), 5),
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["shortlist"]:
        write_shortlist()
    elif sys.argv[1:] == ["rank"]:
        write_ranking()
    else:
        raise SystemExit(__doc__)
