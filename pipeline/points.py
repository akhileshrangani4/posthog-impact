"""The fixed rule that turns the three facts about a project into points: size x reach x live."""

SIZE = {"new_product": 3, "new_capability": 2, "improvement": 1, "upkeep": 0.5}
REACH = {"most_customers": 2, "all_engineers": 2, "some_customers": 1, "one_team": 0.5, "unclear": 0.5}
LIVE = {"live_for_users": 1, "behind_flag_or_partial": 0.5, "not_shown": 0.5}

NEXT_PROJECT_SHARE = 0.7  # each further project counts 30% less than the one before


def project_points(project, size=SIZE, reach=REACH):
    facts = project["facts"]
    return size[facts["size"]["value"]] * reach[facts["reach"]["value"]] * LIVE[facts["live"]["value"]]


def shipped_points(projects, size=SIZE, reach=REACH, next_share=NEXT_PROJECT_SHARE):
    best_first = sorted((project_points(project, size, reach) for project in projects), reverse=True)
    return sum(points * next_share**position for position, points in enumerate(best_first))


def level(points):
    """3 is company-wide, 2 is high impact, 1 is smaller. The steps follow PostHog's compensation handbook."""
    if points >= 4:
        return 3
    if points >= 2:
        return 2
    return 1
