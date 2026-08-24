// Shared bottom nav, injected on every page. Keeps markup out of each HTML
// file so adding a screen means editing one place.
const NAV_ITEMS = [
  { href: "/", label: "Library", match: "/" },
  { href: "/upnext.html", label: "Up Next", match: "/upnext.html" },
  { href: "/calendar.html", label: "Calendar", match: "/calendar.html" },
  { href: "/stats.html", label: "Stats", match: "/stats.html" },
  { href: "/search.html", label: "Add", match: "/search.html" },
];

function renderNav() {
  const nav = document.createElement("nav");
  nav.className = "bottom-nav";
  const path = location.pathname;
  for (const item of NAV_ITEMS) {
    const a = document.createElement("a");
    a.href = item.href;
    a.textContent = item.label;
    if (path === item.match) a.classList.add("active");
    nav.appendChild(a);
  }
  document.body.appendChild(nav);
}

document.addEventListener("DOMContentLoaded", renderNav);
