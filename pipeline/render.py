"""Build site/index.html from page.json and the files in page/. The result needs no other files or requests."""

import base64
import json
import urllib.request
from string import Template

import points
from pull_requests import DATA, parse_time

ROOT = DATA.parent
PAGE = ROOT / "page"
AVATARS = DATA / "avatars"


def main():
    data = json.load(open(DATA / "page.json"))
    reasons = json.load(open(PAGE / "reasons.json"))
    people, meta = data["people"], data["meta"]
    for person in people:
        person["av"] = avatar(person["login"])
        if person["login"] in reasons:
            person["why"] = reasons[person["login"]]
    data["rule"] = {"size": points.SIZE, "reach": points.REACH, "live": points.LIVE}

    html = fill(
        "index.html",
        style=(PAGE / "style.css").read_text(),
        script=(PAGE / "app.js").read_text(),
        data=json_for_html(data),
        method=render_method(people, meta),
        pr_count=f"{meta['prs']:,}",
        engineer_count=meta["engineers"],
        first_day=short_date(meta["first"]),
        last_day=short_date(meta["last"]),
    )
    output = ROOT / "site" / "index.html"
    output.parent.mkdir(exist_ok=True)
    output.write_text(html)
    print(f"wrote {output}, {len(html.encode()) // 1000} KB")


def fill(file_name, **values):
    return Template((PAGE / file_name).read_text()).substitute(values)


def render_method(people, meta):
    """Fill in the "How this is calculated" window."""
    facts = [fact for person in people for project in person["ini"] for fact in project["facts"].values()]
    agreed = sum(fact["agree"] == fact["runs"] for fact in facts)
    return fill(
        "method.html",
        agreement=f"{agreed / len(facts):.0%}",
        agent_reviews=f"{meta['agentReviews']:,}",
        agent_alone_share=f"{meta['autoShare']:.0%}",
        bot_prs=f"{meta['bot']:,}",
        uncredited_prs=f"{meta['noOwner']:,}",
        ranking_tests=f"{meta['N']:,}",
        first_day=short_date(meta["first"]),
        people_read=meta["read"],
        people_not_read=meta["engineers"] - meta["read"],
        rows="\n".join(render_table_row(rank, person) for rank, person in enumerate(people, 1)),
    )


def render_table_row(rank, person):
    levels = [project["level"] for project in person["ini"]]
    average = (person["shipped"] + person["builtN"] + person["helpedN"]) / 3
    cells = [
        rank,
        person["name"],
        levels.count(3),
        levels.count(2),
        f"{person['shipPts']:.1f}",
        f"{person['shipped']:.2f}",
        person["built"],
        f"{person['builtN']:.2f}",
        person["helped"],
        f"{person['helpedN']:.2f}",
        f"{average:.2f}",
        f"{person['prs']:,}",
        f"{person['hold']:.0%}",
    ]
    return "<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"


def avatar(login):
    """Return the person's GitHub picture as a data URL, so that the page does not have to request it."""
    saved = AVATARS / login
    if not saved.exists():
        AVATARS.mkdir(exist_ok=True)
        saved.write_bytes(urllib.request.urlopen(f"https://github.com/{login}.png?size=72", timeout=20).read())
    image = saved.read_bytes()
    image_type = "png" if image.startswith(b"\x89PNG") else "jpeg"
    return f"data:image/{image_type};base64,{base64.b64encode(image).decode()}"


def json_for_html(data):
    """Escape "</" so that no PR title can close the script tag."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def short_date(text):
    date = parse_time(text)
    return f"{date:%b} {date.day}"


if __name__ == "__main__":
    main()
