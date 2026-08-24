async function load() {
  const [overview, byYear, byGenre] = await Promise.all([
    fetch("/api/stats/overview").then((r) => r.json()),
    fetch("/api/stats/by-year").then((r) => r.json()),
    fetch("/api/stats/by-genre").then((r) => r.json()),
  ]);
  renderOverview(overview);
  renderYears(byYear.years);
  renderGenres(byGenre.genres);
}

function renderOverview(o) {
  const cards = [
    { value: o.episodes_watched.toLocaleString(), label: "Episodes watched" },
    { value: o.movies_watched.toLocaleString(), label: "Movies watched" },
    { value: o.hours_watched.toLocaleString(), label: "Hours watched" },
    { value: o.rewatch_events.toLocaleString(), label: "Rewatches" },
  ];
  const container = document.getElementById("overviewCards");
  container.innerHTML = "";
  for (const c of cards) {
    const div = document.createElement("div");
    div.className = "stat-card";
    div.innerHTML = `<div class="value">${c.value}</div><div class="label">${c.label}</div>`;
    container.appendChild(div);
  }
}

function renderYears(years) {
  const container = document.getElementById("yearChart");
  container.innerHTML = "";
  const maxHours = Math.max(...years.map((y) => y.hours_watched), 1);

  for (const y of years) {
    const row = document.createElement("div");
    row.className = "year-row";
    const pct = Math.round((y.hours_watched / maxHours) * 100);
    row.innerHTML = `
      <span>${y.year}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
      <span class="year-hours">${y.hours_watched}h</span>
    `;
    container.appendChild(row);
  }
}

function renderGenres(genres) {
  const container = document.getElementById("genreList");
  container.innerHTML = "";
  for (const g of genres.slice(0, 12)) {
    const row = document.createElement("div");
    row.className = "genre-row";
    row.innerHTML = `<span>${g.genre}</span><span class="genre-hours">${g.hours_watched}h</span>`;
    container.appendChild(row);
  }
}

load();
