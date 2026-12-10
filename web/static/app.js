// Filtres : appliqués dès qu'on change une option (le formulaire reste utilisable sans JS).
const filterForm = document.getElementById("filter-form");
if (filterForm) {
  filterForm.addEventListener("change", () => {
    // URL plus lisible : on n'envoie pas les filtres vides
    for (const el of filterForm.elements) if (el.name && !el.value) el.disabled = true;
    filterForm.submit();
  });
}

// Temps réel : toutes les 60 s on demande au serveur la date de la dernière offre
// collectée ; si elle a changé depuis l'ouverture de la page, on affiche un bandeau.
const status = document.getElementById("live-status");
if (status) {
  const initial = status.dataset.last;
  const banner = document.getElementById("live-banner");
  const text = document.getElementById("live-text");
  let initialCount = null;
  async function poll() {
    try {
      const r = await fetch("/api/etat", { cache: "no-store" });
      if (!r.ok) return;
      const etat = await r.json();
      if (initialCount === null) initialCount = etat.n_actives;
      if (etat.derniere_scrape && initial && etat.derniere_scrape > initial) {
        const diff = etat.n_actives - initialCount;
        text.textContent = diff > 0
          ? `${diff} nouvelle${diff > 1 ? "s" : ""} offre${diff > 1 ? "s" : ""} depuis l'ouverture de la page.`
          : "Les offres ont été mises à jour.";
        banner.hidden = false;
      }
    } catch (e) { /* hors ligne : on réessaiera */ }
  }
  poll();
  setInterval(poll, 60000);
}

// Page Méthode : essai du classifieur
const classifyForm = document.getElementById("classify-form");
if (classifyForm) {
  classifyForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const out = document.getElementById("classify-result");
    out.textContent = "Classement…";
    const body = Object.fromEntries(new FormData(classifyForm));
    try {
      const r = await fetch("/api/classer", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      const res = await r.json();
      out.innerHTML = "";
      const strong = document.createElement("strong");
      strong.textContent = res.libelle;
      out.append("Domaine prédit : ", strong, ` (confiance ${Math.round(res.confiance * 100)} %, modèle ${res.modele})`);
    } catch (e) {
      out.textContent = "Le classement a échoué. Réessayez.";
    }
  });
}

// Retour arrière : le navigateur peut restaurer la page avec les champs désactivés
window.addEventListener("pageshow", () => {
  if (filterForm) for (const el of filterForm.elements) el.disabled = false;
});
