const TMDB_IMG = "https://image.tmdb.org/t/p/w342";
const showId = new URLSearchParams(location.search).get("id");

const posterEl = document.getElementById("poster");
const titleEl = document.getElementById("showTitle");
const metaEl = document.getElementById("showMeta");
const seasonsEl = document.getElementById("seasons");
const markShowBtn = document.getElementById("markShowWatched");
const archivedBtn = document.getElementById("toggleArchived");
const seasonTemplate = document.getElementById("season-template");
const episodeTemplate = document.getElementById("episode-template");

let showData = null;

async function load() {
  const res = await fetch(`/api/shows/${showId}`);
  if (!res.ok) {
    titleEl.textContent = "Show not found";
    return;
  }
  showData = await res.json();
  renderHeader();
  renderSeasons();
}

function renderHeader() {
  const s = showData.show;
  if (s.poster_path) posterEl.src = `${TMDB_IMG}${s.poster_path}`;
  posterEl.alt = s.title;
  titleEl.textContent = s.title;
  metaEl.textContent = [s.status, s.is_anime ? "Anime" : null].filter(Boolean).join(" · ");
  archivedBtn.textContent = s.is_archived ? "Unarchive" : "Archive";
}

function renderSeasons() {
  seasonsEl.innerHTML = "";
  for (const season of showData.seasons) {
    const node = seasonTemplate.content.cloneNode(true);
    const label = season.season_number === 0 ? "Specials" : `Season ${season.season_number}`;
    node.querySelector(".season-header h2").textContent = label;
    const list = node.querySelector(".episode-list");
    const markSeasonBtn = node.querySelector(".mark-season-btn");
    markSeasonBtn.addEventListener("click", () => markSeasonWatched(season.season_number, markSeasonBtn));

    for (const ep of season.episodes) {
      list.appendChild(renderEpisode(ep));
    }
    seasonsEl.appendChild(node);
  }
}

function renderEpisode(ep) {
  const node = episodeTemplate.content.cloneNode(true);
  const row = node.querySelector(".episode-row");
  const toggle = node.querySelector(".watched-toggle");
  const numberEl = node.querySelector(".episode-number");
  const titleEl2 = node.querySelector(".episode-title");
  const airDateEl = node.querySelector(".air-date");
  const rewatchBtn = node.querySelector(".rewatch-btn");
  const rewatchCount = node.querySelector(".rewatch-count");

  row.dataset.episodeId = ep.id;
  numberEl.textContent = `E${ep.episode_number}`;
  titleEl2.textContent = ep.title || `Episode ${ep.episode_number}`;
  airDateEl.textContent = ep.air_date || "";
  applyWatchedState(row, toggle, rewatchBtn, rewatchCount, ep.watch_count);

  toggle.addEventListener("click", () => onToggleWatched(ep.id, row, toggle, rewatchBtn, rewatchCount));
  rewatchBtn.addEventListener("click", () => onRewatch(ep.id, rewatchCount));

  return node;
}

function applyWatchedState(row, toggle, rewatchBtn, rewatchCount, watchCount) {
  const watched = watchCount > 0;
  row.classList.toggle("watched", watched);
  toggle.classList.toggle("watched", watched);
  rewatchBtn.hidden = !watched;
  if (watched && watchCount > 1) {
    rewatchCount.textContent = watchCount;
  } else {
    rewatchCount.textContent = "";
  }
}

async function onToggleWatched(episodeId, row, toggle, rewatchBtn, rewatchCount) {
  const currentlyWatched = row.classList.contains("watched");
  if (currentlyWatched) {
    await fetch(`/api/episodes/${episodeId}/watch`, { method: "DELETE" });
    applyWatchedState(row, toggle, rewatchBtn, rewatchCount, 0);
  } else {
    await fetch(`/api/episodes/${episodeId}/watch`, { method: "POST" });
    applyWatchedState(row, toggle, rewatchBtn, rewatchCount, 1);
  }
}

async function onRewatch(episodeId, rewatchCount) {
  const res = await fetch(`/api/episodes/${episodeId}/rewatch`, { method: "POST" });
  if (res.ok) {
    const data = await res.json();
    rewatchCount.textContent = data.rewatch_index + 1;
  }
}

async function markSeasonWatched(seasonNumber, btn) {
  btn.disabled = true;
  await fetch(`/api/shows/${showId}/seasons/${seasonNumber}/mark-watched`, { method: "POST" });
  await load();
}

markShowBtn.addEventListener("click", async () => {
  markShowBtn.disabled = true;
  await fetch(`/api/shows/${showId}/mark-watched`, { method: "POST" });
  await load();
  markShowBtn.disabled = false;
});

archivedBtn.addEventListener("click", async () => {
  const newState = !showData.show.is_archived;
  await fetch(`/api/shows/${showId}/follow`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_archived: newState }),
  });
  showData.show.is_archived = newState ? 1 : 0;
  archivedBtn.textContent = newState ? "Unarchive" : "Archive";
});

load();
