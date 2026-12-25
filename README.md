# PostHog engineering impact

Who are the most impactful engineers at PostHog, and why?

**[Open the dashboard](https://posthog-impact-tawny.vercel.app)**

![The dashboard, with the top five engineers on the left and the evidence for one of them on the right](screenshot.png)

## What impact means here

Impact is what changed for other people because this engineer was here. The dashboard measures it in three ways:

| Measure | What it counts |
| --- | --- |
| **Shipped** | Points for each project, from its size, who it reaches, and whether it is live |
| **Built on** | Different engineers who later added features on top of this person's work |
| **Helped** | Different engineers whose code changed after this person reviewed it |

Each measure is a share of the highest person's result, and the three shares are averaged. You can change the weights on the page. The number of PRs, commits and lines never affects the score. The engineer with the most PRs has 3,821 and does not make the top five.

## Where the data comes from

The data covers all 22,750 PRs merged to `PostHog/posthog` from September 10 to December 9, 2026. PostHog [moved to a private repo](https://github.com/PostHog/posthog/issues/150537) on December 9, so these are the last 90 days of public work. The list of PRs comes from both git history and GitHub search, and the two are checked against each other.

## What the AI does

The AI reads PRs and reports facts. It never scores anyone.

1. It sorts each shortlisted engineer's PRs into projects.
2. For each project it answers three questions: what kind of change it is, who it reaches, and whether it is live. Every answer needs a quote from a PR, and the code checks that the quote is really there.
3. It answers the three questions three times in a different order, with the engineer's username hidden. The middle answer counts.
4. A fixed rule in [`points.py`](pipeline/points.py) turns the answers into points.

## How stable the ranking is

The code ranks everyone again 9,000 times with random weights, different points and two ways of scaling. The page shows how often each person makes the top five. The first three make it in 100%, 92% and 77% of tests. Fourth and fifth are close calls at 30% and 61%, and the next two people in line make it in 35% and 34%.

## Code

Read the files in this order:

| File | What it does |
| --- | --- |
| [`pipeline/pull.py`](pipeline/pull.py) | Downloads the PRs, reviews and commits from GitHub |
| [`pipeline/pull_requests.py`](pipeline/pull_requests.py) | Loads them and decides who gets the credit for each PR |
| [`pipeline/measures.py`](pipeline/measures.py) | Counts who built on whose work, and who helped whom |
| [`pipeline/read_projects.py`](pipeline/read_projects.py) | Asks the AI for projects and facts, and checks its quotes |
| [`pipeline/points.py`](pipeline/points.py) | Holds the rule that turns facts into points |
| [`pipeline/score.py`](pipeline/score.py) | Picks the shortlist, ranks people and tests the ranking |
| [`pipeline/render.py`](pipeline/render.py) | Combines the results and `page/` into one HTML file |

The results are in `data/`, and the built page is `site/index.html`. The one-line reasons in [`page/reasons.json`](page/reasons.json) were written with AI help while building the page, from the results in `data/`. The pipeline does not generate them, so check them again after a new run.

## Run it

You need Python 3.12 or later. There are no packages to install.

To rebuild the page from the saved results, run this command:

```sh
python3 pipeline/render.py
```

To rebuild everything from GitHub, sign in to the `gh` and `claude` CLIs first. The AI step uses your Claude account. Then run this command:

```sh
./run.sh
```

A new run asks the AI again, so some facts and points can come out slightly different.

## Known limits

- Private repos, incident response, design, support and mentoring are not visible in this data. Use the page to start a conversation, not to review performance.
- The AI read the projects of 33 engineers out of 178. They rank high overall or on at least one count.
- "Built on" only covers files created since September 10, plus PRs from this period that another PR names. Building on older code earns its creator nothing here.
- Work from September has had longer to be built on than work from December.
- Some review comments are written by an AI agent without saying so. Those still count.
- Whether something is live comes from the PR text, because real usage is not public.
