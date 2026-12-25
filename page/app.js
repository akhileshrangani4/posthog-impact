const { meta, people, rule } = JSON.parse(document.getElementById("data").textContent);

const MEASURES = [
  { key: "shipped", label: "Shipped" },
  { key: "builtN", label: "Built on" },
  { key: "helpedN", label: "Helped others" },
];
const LEVEL_NAMES = { 3: "Company-wide", 2: "High impact", 1: "Smaller" };
const FACT_NAMES = { reach: "Who it reaches", size: "What it is", live: "Is it live" };
const ANSWER_NAMES = {
  reach: {
    most_customers: "most customers",
    some_customers: "some customers",
    all_engineers: "most of engineering",
    one_team: "one team",
    unclear: "reach unclear",
  },
  size: {
    new_product: "a new product area",
    new_capability: "a new capability",
    improvement: "an improvement",
    upkeep: "upkeep",
  },
  live: {
    live_for_users: "live",
    behind_flag_or_partial: "behind a flag or partly released",
    not_shown: "release not stated",
  },
};
const TABS = [
  { label: "Shipped", count: (person) => person.ini.length, render: renderShipped },
  { label: "Built on by", count: (person) => person.built, render: renderBuiltOn },
  { label: "Helped", count: (person) => person.helped, render: renderHelped },
  { label: "Did it hold up?", render: renderLaterFixes },
];
const ONE_COLUMN_WIDTH = 1080;

let weights = [1, 1, 1];
let selectedLogin;
let openTab = 0;

// Text helpers

function byId(id) {
  return document.getElementById(id);
}

function escapeHtml(text) {
  const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(text ?? "").replace(/[&<>"']/g, (character) => entities[character]);
}

function formatNumber(number) {
  return number.toLocaleString("en-US");
}

function countOf(number, noun) {
  return `${formatNumber(number)} ${noun}${number === 1 ? "" : "s"}`;
}

function percent(share, digits = 0) {
  return `${(share * 100).toFixed(digits)}%`;
}

function firstName(person) {
  return escapeHtml(person.name.split(" ")[0]);
}

function prLink(number, title) {
  const link = `<a href="https://github.com/PostHog/posthog/pull/${Number(number)}" target="_blank" rel="noopener">#${Number(number)}</a>`;
  return title ? `${link} ${escapeHtml(title)}` : link;
}

// Ranking

function score(person) {
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  return MEASURES.reduce((sum, measure, i) => sum + weights[i] * person[measure.key], 0) / total;
}

function rankedPeople() {
  return [...people].sort((a, b) => score(b) - score(a) || a.name.localeCompare(b.name));
}

function weightsAreEqual() {
  return weights.every((weight) => weight === weights[0]);
}

// Left side: top five, sliders and the people just outside

function renderRanking() {
  const ranked = rankedPeople();
  const topFive = ranked.slice(0, 5);
  byId("table-title").textContent = weightsAreEqual()
    ? "Top 5, all three weighted equally"
    : "Top 5 with your weights";
  byId("rows").innerHTML = topFive.map(renderRow).join("");
  byId("others").innerHTML = renderOthers(ranked);
}

function renderRow(person, index) {
  const reason = person.why || person.ini[0]?.what;
  return `
    <button class="row" data-person="${escapeHtml(person.login)}" aria-pressed="${person.login === selectedLogin}">
      <span class="rank">${index + 1}</span>
      <img class="avatar" alt="" src="${person.av || ""}">
      <span class="who">
        <span class="name">${escapeHtml(person.name)}</span>
        <span class="note">top 5 in ${percent(person.hold)} of tests</span>
        <span class="reason">${escapeHtml(reason)}</span>
      </span>
      ${renderMeter(person.shipPts.toFixed(1), "points shipped", person.shipped)}
      ${renderMeter(person.built, "built on it", person.builtN)}
      ${renderMeter(person.helped, "helped", person.helpedN)}
      <span class="pr-rank">#${person.prRank}<small>${formatNumber(person.prs)} PRs</small></span>
    </button>`;
}

function renderMeter(value, label, share) {
  const width = share ? Math.max(share * 100, 2) : 0;
  return `
    <span class="meter">
      <b>${value}</b><small>${label}</small>
      <span class="bar"><i style="width:${width}%"></i></span>
    </span>`;
}

function renderOthers(ranked) {
  const topFive = ranked.slice(0, 5);
  const personButton = (person) =>
    `<button data-person="${escapeHtml(person.login)}">${escapeHtml(person.name)}</button>`;
  const nextInLine = ranked.slice(5, 11).map(personButton);
  const mostPrs = [...people]
    .sort((a, b) => a.prRank - b.prRank)
    .filter((person) => !topFive.includes(person))
    .slice(0, 2)
    .map((person) => {
      const place = ranked.indexOf(person) + 1;
      return `${personButton(person)} (${formatNumber(person.prs)}, ranks #${place} here)`;
    });
  const stabilityNote = weightsAreEqual()
    ? "<div>Each test re-ranks everyone with different weights and points. Fourth and fifth are close calls: Phil Haack leads on helping others but not on shipping.</div>"
    : "";
  return `
    ${stabilityNote}
    <div>Next in line: ${nextInLine.join(", ")}</div>
    <div>Most PRs outside the top 5: ${mostPrs.join(", ")}</div>`;
}

function renderSliders() {
  const highest = Math.max(...weights);
  byId("sliders").innerHTML = MEASURES.map(
    ({ label }, i) => `
      <label>
        <span>${label}<b id="weight-${i}"></b></span>
        <input type="range" min="0" max="100" value="${(weights[i] / highest) * 100}" data-weight="${i}" aria-label="Weight for ${label}">
      </label>`,
  ).join("");
  renderWeightShares();
}

function renderWeightShares() {
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  weights.forEach((weight, i) => {
    byId(`weight-${i}`).textContent = percent(weight / total);
  });
}

// Right side: the evidence for one person

function renderDetail() {
  const person = people.find(({ login }) => login === selectedLogin);
  const tabs = TABS.map(({ label, count }, i) => {
    const text = count ? `${label} (${count(person)})` : label;
    return `<button role="tab" data-tab="${i}" aria-selected="${i === openTab}">${text}</button>`;
  });
  byId("detail").innerHTML = `
    <div class="detail-head">
      <h2><a href="https://github.com/${encodeURIComponent(person.login)}" target="_blank" rel="noopener">${escapeHtml(person.name)}</a></h2>
      <p>Makes the top 5 in ${percent(person.hold)} of ${formatNumber(meta.N)} tests with different weights and points. ${percent(person.auto)} of their PRs say an agent worked on its own.</p>
    </div>
    <div class="tabs" role="tablist">${tabs.join("")}</div>
    <div class="pane" role="tabpanel" tabindex="0">${TABS[openTab].render(person)}</div>`;
}

function renderShipped(person) {
  return `
    <p class="lead">Projects found in this person's PRs. AI reads and quotes the PRs, and a fixed rule gives each project points. They add up to ${person.shipPts.toFixed(1)}, with each further project counting 30% less. Open one to see why.</p>
    ${person.ini.map(renderProject).join("")}`;
}

function renderProject(project) {
  const quotes = Object.keys(FACT_NAMES)
    .filter((fact) => project.facts[fact].quote)
    .map((fact) => {
      const { quote, pr, agree, runs } = project.facts[fact];
      return `<p>${FACT_NAMES[fact]}: <q>${escapeHtml(quote)}</q> ${prLink(pr)}, ${agree} of ${runs} readings agree</p>`;
    });
  return `
    <details>
      <summary>
        <span class="level level-${project.level}">${LEVEL_NAMES[project.level]}</span>
        <span>
          <b>${escapeHtml(project.name)}</b>
          <span class="note">${project.pts} pt${project.pts === 1 ? "" : "s"}</span>
          <em>${escapeHtml(project.what)}</em>
        </span>
      </summary>
      <div class="evidence">
        <p>${project.pts} points: ${["size", "reach", "live"].map((fact) => explainFact(project, fact)).join(" × ")}</p>
        ${quotes.join("")}
        <p>${countOf(project.n, "PR")} in this project. The ${project.prs.length} read closely:</p>
        <ul>${project.prs.map((pr) => `<li>${prLink(pr.n, pr.t)}</li>`).join("")}</ul>
      </div>
    </details>`;
}

function explainFact(project, fact) {
  const answer = project.facts[fact].value;
  return `${ANSWER_NAMES[fact][answer]} (${rule[fact][answer]})`;
}

function renderBuiltOn(person) {
  const rows = person.builtBy.map(
    ({ who, n, ev }) => `
      <div class="item"><b>${escapeHtml(who)}</b>, ${countOf(n, "time")}
        <div>${prLink(ev.by, ev.byT)}<br>built on ${prLink(ev.on, ev.t)}</div>
      </div>`,
  );
  return `
    <p class="lead">${countOf(person.built, "other engineer")} later added features to files ${firstName(person)} created, or said their PR builds on one of theirs. Fixes don't count.</p>
    ${rows.join("")}`;
}

function renderHelped(person) {
  const rows = person.helpedWho.map(({ who, n, prs, t }) => {
    const links = prs.map((number, i) => prLink(number, i === 0 ? t : ""));
    const more = n > prs.length ? ` and ${n - prs.length} more` : "";
    return `
      <div class="item"><b>${escapeHtml(who)}</b>, ${countOf(n, "PR")}
        <div>${links.join(", ")}${more}</div>
      </div>`;
  });
  return `
    <p class="lead">${countOf(person.helped, "engineer")} changed their code after ${firstName(person)} commented on it or requested changes. Plain approvals and agent-written reviews don't count.</p>
    ${rows.join("")}`;
}

function renderLaterFixes(person) {
  const share = percent(person.troubleN / person.prs, 1);
  const verb = person.troubleN === 1 ? "was" : "were";
  const summary = person.troubleN
    ? `${countOf(person.troubleN, "PR")} of ${formatNumber(person.prs)} (${share}) ${verb} named by a revert or fix within 14 days as where a problem started. Across everyone it is ${percent(meta.troubleShare, 1)}.`
    : "No PR was named by a revert or fix within 14 days as where a problem started.";
  const rows = person.trouble.map(
    ({ n, t, by }) => `
      <div class="item">${prLink(n, t)}
        <div>followed by ${by.map((number) => prLink(number)).join(", ")}</div>
      </div>`,
  );
  return `
    <p class="lead">${summary} This is context and never changes the ranking, because busy areas get more fixes.</p>
    ${rows.join("")}`;
}

// Events

function selectPerson(login) {
  selectedLogin = login;
  openTab = 0;
  renderRanking();
  renderDetail();
  if (window.innerWidth <= ONE_COLUMN_WIDTH) {
    byId("detail").scrollIntoView({ behavior: "smooth" });
  }
}

document.addEventListener("click", (event) => {
  const personButton = event.target.closest("[data-person]");
  if (personButton) {
    selectPerson(personButton.dataset.person);
    return;
  }
  const tabButton = event.target.closest("[data-tab]");
  if (tabButton) {
    openTab = Number(tabButton.dataset.tab);
    renderDetail();
  }
});

byId("sliders").addEventListener("input", (event) => {
  const index = Number(event.target.dataset.weight);
  weights[index] = Number(event.target.value);
  const allZero = weights.every((weight) => weight === 0);
  if (allZero) weights[index] = 1;
  renderWeightShares();
  renderRanking();
});

byId("reset").addEventListener("click", () => {
  weights = [1, 1, 1];
  renderSliders();
  renderRanking();
});

byId("open-method").addEventListener("click", () => byId("method").showModal());
byId("method").addEventListener("click", (event) => {
  const clickedOutside = event.target === byId("method");
  if (clickedOutside || event.target.closest(".close")) byId("method").close();
});

selectedLogin = rankedPeople()[0].login;
renderSliders();
renderRanking();
renderDetail();
