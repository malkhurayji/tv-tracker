const TMDB_IMG = "https://image.tmdb.org/t/p/w154";

const qInput = document.getElementById("q");
const results = document.getElementById("results");
const empty = document.getElementById("empty");
const loading = document.getElementById("loading");
const sectionLabel = document.getElementById("sectionLabel");
const template = document.getElementById("result-template");

let debounceTimer = null;

qInput.addEventListener("input", () => {
  clearTimeout(debounceTimer);
  const query = qInput.value.trim();
  if (!query) {
    sectionLabel.textContent = "Recommended for you";
    loadRecommendations();
    return;
  }
  sectionLabel.textContent = `Results for "${query}"`;
  debounceTimer = setTimeout(() => runSearch(query), 300);
});

async function runSearch(query) {
  results.innerHTML = "";
  loading.hidden = true;
  const res = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
  const data = await res.json();
  render(data.items);
}

async function loadRecommendations() {
  results.innerHTML = "";
  empty.hidden = true;
  loading.hidden = false;
  const res = await fetch("/api/recommendations");
  const data = await res.json();
  loading.hidden = true;
  render(data.items.map((r) => ({
    tmdb_id: r.tmdb_id, media_type: "tv", title: r.title, date: r.first_air_date,
    poster_path: r.poster_path, overview: r.overview, already_added: false,
  })));
}

function render(items) {
  results.innerHTML = "";
  empty.hidden = items.length > 0;

  for (const item of items) {
    const node = template.content.cloneNode(true);
    const poster = node.querySelector(".poster");
    const title = node.querySelector(".title");
    const sub = node.querySelector(".sub");
    const overview = node.querySelector(".overview");
    const btn = node.querySelector(".add-btn");

    if (item.poster_path) poster.src = `${TMDB_IMG}${item.poster_path}`;
    poster.alt = item.title;
    title.textContent = item.title;
    const year = item.date ? item.date.slice(0, 4) : "";
    sub.textContent = [item.media_type === "tv" ? "TV" : "Movie", year].filter(Boolean).join(" · ");
    overview.textContent = item.overview || "";

    setButtonState(btn, item);
    btn.addEventListener("click", () => onAdd(item, btn));

    results.appendChild(node);
  }
}

function setButtonState(btn, item) {
  if (item.already_added) {
    btn.textContent = "Added";
    btn.disabled = true;
  } else {
    btn.textContent = item.media_type === "tv" ? "Follow" : "Add";
    btn.disabled = false;
  }
}

async function onAdd(item, btn) {
  btn.disabled = true;
  btn.textContent = "...";
  try {
    if (item.media_type === "tv") {
      await fetch(`/api/search/shows/${item.tmdb_id}/follow`, { method: "POST" });
    } else {
      await fetch(`/api/search/movies/${item.tmdb_id}/add?mark_watched=false`, { method: "POST" });
    }
    item.already_added = true;
    setButtonState(btn, item);
  } catch (e) {
    btn.textContent = "Failed";
    btn.disabled = false;
  }
}

loadRecommendations();
