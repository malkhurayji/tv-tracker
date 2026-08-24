const TMDB_IMG = "https://image.tmdb.org/t/p/w342";

const grid = document.getElementById("grid");
const empty = document.getElementById("empty");
const searchInput = document.getElementById("search");
const sortSelect = document.getElementById("sort");
const includeArchived = document.getElementById("includeArchived");
const cardTemplate = document.getElementById("card-template");

let debounceTimer = null;

async function loadLibrary() {
  const params = new URLSearchParams({
    sort: sortSelect.value,
    include_archived: includeArchived.checked,
  });
  if (searchInput.value.trim()) params.set("q", searchInput.value.trim());

  const res = await fetch(`/api/library?${params}`);
  const data = await res.json();
  render(data.items);
}

function render(items) {
  grid.innerHTML = "";
  empty.hidden = items.length > 0;

  for (const show of items) {
    const node = cardTemplate.content.cloneNode(true);
    const card = node.querySelector(".card");
    const img = node.querySelector(".poster img");
    const badge = node.querySelector(".anime-badge");
    const title = node.querySelector(".title");
    const fill = node.querySelector(".progress-fill");
    const label = node.querySelector(".progress-label");

    card.href = `/show.html?id=${show.id}`;
    if (show.poster_path) {
      img.src = `${TMDB_IMG}${show.poster_path}`;
      img.alt = show.title;
    } else {
      img.alt = show.title;
    }
    if (show.is_anime) badge.hidden = false;
    title.textContent = show.title;

    const pct = Math.round(show.progress_ratio * 100);
    fill.style.width = `${pct}%`;
    label.textContent = show.total_aired > 0
      ? `${show.watched_count} / ${show.total_aired}`
      : "Not yet aired";

    grid.appendChild(node);
  }
}

searchInput.addEventListener("input", () => {
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(loadLibrary, 200);
});
sortSelect.addEventListener("change", loadLibrary);
includeArchived.addEventListener("change", loadLibrary);

loadLibrary();
loadBadge();

async function loadBadge() {
  const res = await fetch("/api/notifications/badge-count");
  const data = await res.json();
  const badge = document.getElementById("badge");
  if (data.count > 0) {
    badge.textContent = data.count > 99 ? "99+" : data.count;
    badge.hidden = false;
  } else {
    badge.hidden = true;
  }
}

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
