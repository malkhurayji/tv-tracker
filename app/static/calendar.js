const TMDB_IMG = "https://image.tmdb.org/t/p/w92";

const list = document.getElementById("list");
const empty = document.getElementById("empty");
const template = document.getElementById("row-template");

function formatDateGroup(dateStr) {
  const today = new Date().toISOString().slice(0, 10);
  if (dateStr === today) return "Today";
  const d = new Date(dateStr + "T00:00:00");
  return d.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });
}

async function load() {
  const res = await fetch("/api/calendar?days_ahead=30&days_behind=7");
  const data = await res.json();
  render(data.items);
}

function render(items) {
  list.innerHTML = "";
  empty.hidden = items.length > 0;

  let lastDate = null;
  for (const item of items) {
    if (item.air_date !== lastDate) {
      const header = document.createElement("div");
      header.className = "date-group";
      header.textContent = formatDateGroup(item.air_date);
      list.appendChild(header);
      lastDate = item.air_date;
    }

    const node = template.content.cloneNode(true);
    const card = node.querySelector(".row-card");
    const poster = node.querySelector(".poster");
    const title = node.querySelector(".title");
    const sub = node.querySelector(".sub");

    card.href = `/show.html?id=${item.show_id}`;
    if (item.poster_path) poster.src = `${TMDB_IMG}${item.poster_path}`;
    poster.alt = item.title;
    title.textContent = item.title;
    sub.textContent = `S${item.season_number}E${item.episode_number} · ${item.episode_title || ""}`;

    list.appendChild(node);
  }
}

load();

// Visiting Calendar is the natural "I've seen what's new" moment -- clears
// the badge shown on Library. Fire-and-forget; no need to block the page on it.
fetch("/api/notifications/dismiss", { method: "POST" }).catch(() => {});
