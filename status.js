const REFRESH_MS = 5 * 60_000;
const BUCKET_MS = 30 * 60_000;
const DAY_MS = 24 * 60 * 60_000;
const STALE_MS = 20 * 60_000;

const hero = document.getElementById("hero");
const headline = document.getElementById("headline");
const detail = document.getElementById("detail");
const checkedAt = document.getElementById("checked-at");
const checksEl = document.getElementById("checks");

let loading = false;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function formatTime(value) {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "unknown time";
  return `${date.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

function formatAge(ms) {
  const minutes = Math.max(0, Math.floor(ms / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} hr ago`;
  return `${Math.floor(hours / 24)} days ago`;
}

function linkLabel(value) {
  try {
    const url = new URL(value);
    if (url.protocol !== "https:") return null;
    return `${url.hostname}${url.pathname === "/" ? "" : url.pathname}`;
  } catch {
    return null;
  }
}

function observationsFor(check, history) {
  return history
    .filter((entry) => entry && entry.results && typeof entry.results[check.id] === "boolean")
    .map((entry) => ({ at: Date.parse(entry.at), ok: entry.results[check.id] === true }))
    .filter((entry) => Number.isFinite(entry.at));
}

function addBars(container, observations, endMs) {
  const buckets = Math.round(DAY_MS / BUCKET_MS);
  let passed = 0;
  let failed = 0;

  for (let index = 0; index < buckets; index += 1) {
    const from = endMs - DAY_MS + index * BUCKET_MS;
    const to = from + BUCKET_MS;
    const inWindow = observations.filter((entry) =>
      index === buckets - 1
        ? entry.at >= from && entry.at <= to
        : entry.at >= from && entry.at < to,
    );
    const bar = el("span", "bar");

    if (inWindow.length === 0) {
      bar.classList.add("is-none");
      bar.title = `${formatTime(new Date(from))} · no check recorded`;
    } else if (inWindow.every((entry) => entry.ok)) {
      bar.classList.add("is-ok");
      passed += 1;
      bar.title = `${formatTime(new Date(from))} · OK`;
    } else {
      bar.classList.add("is-down");
      failed += 1;
      bar.title = `${formatTime(new Date(from))} · a check failed`;
    }

    container.append(bar);
  }

  container.setAttribute("role", "img");
  container.setAttribute(
    "aria-label",
    `Last 24 hours: ${passed} of ${passed + failed} recorded 30-minute windows OK${
      failed ? `, ${failed} with a failed check` : ""
    }.`,
  );
}

function renderCheck(check, history, endMs) {
  const ok = check.ok === true;
  const observations = observationsFor(check, history);
  const passed = observations.filter((entry) => entry.ok).length;
  const pct = observations.length ? (100 * passed) / observations.length : null;

  const card = el("article", `check ${ok ? "is-ok" : "is-down"}`);
  const heading = el("div", "check-head");
  const dot = el("span", "check-dot");
  dot.setAttribute("aria-hidden", "true");
  heading.append(dot, el("h3", "check-name", check.label), el("span", "check-state", ok ? "Operational" : "Down"));

  let message = typeof check.detail === "string" && check.detail ? check.detail : "";
  if (!message) {
    message = typeof check.status === "number" ? `HTTP ${check.status}` : "No response";
  }
  if (typeof check.latencyMs === "number") message += ` · ${Math.round(check.latencyMs)} ms`;

  const barRow = el("div", "uptime-row");
  barRow.append(
    el("span", "uptime", pct === null ? "Awaiting history" : `${pct.toFixed(1)}% uptime`),
    el(
      "span",
      "uptime-note",
      observations.length
        ? `${observations.length} ${observations.length === 1 ? "check" : "checks"} · last 24h`
        : "last 24h",
    ),
  );

  const bars = el("div", "bars");
  addBars(bars, observations, endMs);

  const href = typeof check.url === "string" ? linkLabel(check.url) : null;
  if (href) {
    const link = el("a", "check-link", `${href} \u2197`);
    link.href = check.url;
    link.target = "_blank";
    link.rel = "noreferrer";
    card.append(heading, el("p", "check-detail", message), barRow, bars, link);
  } else {
    card.append(heading, el("p", "check-detail", message), barRow, bars);
  }
  return card;
}

function showStatus(state, title, description) {
  hero.dataset.state = state;
  headline.textContent = title;
  detail.textContent = description;
}

function emptyChecks(message) {
  checksEl.replaceChildren(el("p", "empty", message));
  checksEl.setAttribute("aria-busy", "false");
}

function render(status) {
  const checks = Array.isArray(status.checks) ? status.checks.filter((check) => check && check.id) : [];
  const history = Array.isArray(status.history) ? status.history : [];
  const generated = Date.parse(status.generatedAt);
  const generatedValid = Number.isFinite(generated);
  const age = generatedValid ? Math.max(0, Date.now() - generated) : Infinity;
  const failed = checks.filter((check) => check.ok !== true);

  if (!generatedValid) {
    checkedAt.textContent = "Last checked \u2014";
  } else {
    checkedAt.textContent = `Last checked ${formatTime(new Date(generated))} \u00b7 ${formatAge(age)}`;
  }

  if (checks.length === 0) {
    showStatus("loading", "Waiting for the first check", "Monitoring is starting. This page will update when the first run completes.");
    emptyChecks("No checks recorded yet.");
    return;
  }

  if (!generatedValid || age > STALE_MS) {
    showStatus(
      "delayed",
      "Status is delayed",
      generatedValid
        ? `The last check was ${formatAge(age)} ago. These are its results.`
        : "The latest check has no readable timestamp.",
    );
  } else if (failed.length === 0) {
    showStatus("ok", "All systems operational", `All ${checks.length} public checks passed in the latest run.`);
  } else {
    showStatus(
      "down",
      "Some systems are down",
      failed.length === 1
        ? `${failed[0].label} did not answer as expected.`
        : `${failed.length} checks did not answer as expected.`,
    );
  }

  const fragment = document.createDocumentFragment();
  for (const check of checks) fragment.append(renderCheck(check, history, generatedValid ? generated : Date.now()));
  checksEl.replaceChildren(fragment);
  checksEl.setAttribute("aria-busy", "false");
}

async function load() {
  if (loading) return;
  loading = true;
  checksEl.setAttribute("aria-busy", "true");
  try {
    const response = await fetch(`./status.json?ts=${Date.now()}`, { cache: "no-store" });
    if (!response.ok) throw new Error("status feed unavailable");
    render(await response.json());
  } catch {
    showStatus("delayed", "Status unavailable", "We could not load the status feed. This page retries automatically.");
    checkedAt.textContent = "Last checked \u2014";
    emptyChecks("The status feed did not load. Try refreshing in a moment.");
  } finally {
    loading = false;
  }
}

load();
window.setInterval(load, REFRESH_MS);
