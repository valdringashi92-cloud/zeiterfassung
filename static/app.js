let currentEntryId = null;
const $ = (id) => document.getElementById(id);

function fmtTime(iso) {
  if (!iso) return "—";
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return iso;
  }
}

function secondsToHhmm(sec) {
  sec = Number(sec || 0);
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return `${h}h ${String(m).padStart(2, "0")}m`;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "Fehler");
  return data;
}

async function loadMe() {
  const me = await api("/api/me");
  $("me").textContent = me.user.name;
}

async function loadSites() {
  const data = await api("/api/sites");
  const sel = $("siteSelect");
  sel.innerHTML = "";
  for (const s of data.sites) {
    const opt = document.createElement("option");
    opt.value = s.id;
    opt.textContent = s.location ? `${s.name} — ${s.location}` : s.name;
    sel.appendChild(opt);
  }
}

async function loadStatus() {
  const data = await api("/api/status");
  const e = data.entry;
  if (!e) {
    currentEntryId = null;
    $("statusLine").textContent = "Keine laufende Zeit";
    return;
  }
  currentEntryId = e.id;
  const st = e.status;
  const site = `${e.site_name}${e.site_location ? " — " + e.site_location : ""}`;
  $("statusLine").textContent = `${st} | ${site} | Start: ${fmtTime(e.start_time)} | Pause: ${secondsToHhmm(e.paused_seconds)}`;
}

async function loadTodayEntries() {
  const data = await api("/api/today");
  const box = $("entries");
  box.innerHTML = "";

  let totalWorkedSec = 0;

  for (const e of data.entries) {
    if (e.start_time && e.end_time && e.status === "DONE") {
      const t0 = new Date(e.start_time).getTime();
      const t1 = new Date(e.end_time).getTime();
      const raw = Math.max(0, Math.floor((t1 - t0) / 1000));
      const worked = Math.max(0, raw - Number(e.paused_seconds || 0));
      totalWorkedSec += worked;
    }

    const div = document.createElement("div");
    div.className = "entry";
    div.innerHTML = `
      <div class="entryTitle">${e.site_name} <span class="muted">${e.site_location || ""}</span></div>
      <div class="entryMeta">
        Status: <b>${e.status}</b> |
        Start: ${fmtTime(e.start_time)} |
        Ende: ${fmtTime(e.end_time)} |
        Pause: ${secondsToHhmm(e.paused_seconds)}
      </div>
    `;
    box.appendChild(div);
  }

  $("todaySum").textContent = `Gearbeitet: ${secondsToHhmm(totalWorkedSec)} (nur abgeschlossene Einträge)`;
}

async function refreshAll() {
  await loadSites();
  await loadStatus();
  await loadTodayEntries();
}

function showApp() {
  $("loginBox").classList.add("hidden");
  $("appBox").classList.remove("hidden");
}

function showLogin() {
  $("loginBox").classList.remove("hidden");
  $("appBox").classList.add("hidden");
}

$("btnLogin").addEventListener("click", async () => {
  $("loginErr").textContent = "";
  try {
    await api("/api/login", {
      method: "POST",
      body: JSON.stringify({ name: $("name").value, pin: $("pin").value }),
    });
    showApp();
    await loadMe();
    await refreshAll();
  } catch (e) {
    $("loginErr").textContent = e.message;
  }
});

$("btnLogout").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST", body: "{}" });
  showLogin();
});

$("btnStart").addEventListener("click", async () => {
  const siteId = Number($("siteSelect").value);
  await api("/api/start", {
    method: "POST",
    body: JSON.stringify({ site_id: siteId }),
  });
  await loadStatus();
  await loadTodayEntries();
});

$("btnPause").addEventListener("click", async () => {
  if (!currentEntryId) return alert("Keine laufende Zeit zum Pausieren");
  await api("/api/pause", {
    method: "POST",
    body: JSON.stringify({ entry_id: currentEntryId }),
  });
  await loadStatus();
  await loadTodayEntries();
});

$("btnStop").addEventListener("click", async () => {
  if (!currentEntryId) return alert("Keine laufende Zeit zum Stoppen");
  await api("/api/stop", {
    method: "POST",
    body: JSON.stringify({ entry_id: currentEntryId }),
  });
  await loadStatus();
  await loadTodayEntries();
});

(async () => {
  try {
    const me = await api("/api/me");
    if (me.ok) {
      showApp();
      await loadMe();
      await refreshAll();
    }
  } catch {
    showLogin();
  }
})();
