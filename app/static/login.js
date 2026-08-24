const heading = document.getElementById("heading");
const subtext = document.getElementById("subtext");
const form = document.getElementById("pinForm");
const pinInput = document.getElementById("pin");
const errorEl = document.getElementById("error");

let mode = "login"; // or "setup"

async function init() {
  const res = await fetch("/api/auth/status");
  const data = await res.json();
  if (!data.pin_set) {
    mode = "setup";
    heading.textContent = "Set a PIN";
    subtext.textContent = "Choose a PIN to protect this app. You'll enter it each time you open it.";
  } else {
    mode = "login";
    heading.textContent = "Enter PIN";
    subtext.textContent = "";
  }
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  errorEl.hidden = true;
  const pin = pinInput.value;
  const endpoint = mode === "setup" ? "/api/auth/setup" : "/api/auth/login";
  const res = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin }),
  });
  if (res.ok) {
    const params = new URLSearchParams(location.search);
    location.href = params.get("next") || "/";
  } else {
    const data = await res.json().catch(() => ({}));
    errorEl.textContent = data.detail || "Something went wrong.";
    errorEl.hidden = false;
    pinInput.value = "";
    pinInput.focus();
  }
});

init();
