const TMDB_IMG = "https://image.tmdb.org/t/p/w92";

const list = document.getElementById("list");
const empty = document.getElementById("empty");
const template = document.getElementById("row-template");

async function load() {
  const res = await fetch("/api/up-next");
  const data = await res.json();
  render(data.items);
}

function render(items) {
  list.innerHTML = "";
  empty.hidden = items.length > 0;

  for (const item of items) {
    const node = template.content.cloneNode(true);
    const card = node.querySelector(".row-card");
    const poster = node.querySelector(".poster");
    const title = node.querySelector(".title");
    const sub = node.querySelector(".sub");
    const markBtn = node.querySelector(".mark-btn");

    card.href = `/show.html?id=${item.show_id}`;
    if (item.poster_path) poster.src = `${TMDB_IMG}${item.poster_path}`;
    poster.alt = item.title;
    title.textContent = item.title;
    sub.textContent = `S${item.season_number}E${item.episode_number} · ${item.episode_title || ""} · ${item.air_date}`;

    markBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      onMarkWatched(item.episode_id, card, markBtn);
    });

    list.appendChild(node);
  }
}

async function onMarkWatched(episodeId, card, btn) {
  btn.disabled = true;
  await fetch(`/api/episodes/${episodeId}/watch`, { method: "POST" });
  card.remove();
  if (!list.children.length) empty.hidden = false;
}

load();
