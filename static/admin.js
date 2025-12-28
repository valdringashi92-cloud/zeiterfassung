const $ = (id) => document.getElementById(id);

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

function showAdmin() {
  $("adminArea").classList.remove("hidden");
}

$("btnAdminAuth").addEventListener("click", async () => {
  $("adminErr").textContent = "";
  try {
    await api("/api/admin/auth", {
      method: "POST",
      body: JSON.stringify({ pin: $("adminPin").value }),
    });
    showAdmin();
  } catch (e) {
    $("adminErr").textContent = e.message;
  }
});

$("btnCreateUser").addEventListener("click", async () => {
  try {
    await api("/api/admin/create_user", {
      method: "POST",
      body: JSON.stringify({ name: $("uName").value, pin: $("uPin").value }),
    });
    alert("User erstellt");
    $("uName").value = "";
    $("uPin").value = "";
  } catch (e) {
    alert(e.message);
  }
});

$("btnCreateSite").addEventListener("click", async () => {
  try {
    await api("/api/admin/create_site", {
      method: "POST",
      body: JSON.stringify({ name: $("sName").value, location: $("sLoc").value }),
    });
    alert("Baustelle erstellt");
    $("sName").value = "";
    $("sLoc").value = "";
  } catch (e) {
    alert(e.message);
  }
});

$("btnExport").addEventListener("click", async () => {
  const from = $("from").value.trim();
  const to = $("to").value.trim();
  const params = new URLSearchParams();
  if (from) params.set("from", from);
  if (to) params.set("to", to);

  window.location.href = "/api/admin/export.csv" + (params.toString() ? "?" + params.toString() : "");
});
