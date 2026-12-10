"""Portail d'offres d'emploi (FastAPI + Jinja2).

    python -m web                       # http://127.0.0.1:8000
    python -m web --update-every 60     # + mise à jour automatique toutes les heures
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from ml.labels import DOMAINS
from scrapers.common import ROOT, normalize
from scrapers.dedup import ANONYMOUS

from . import data
from .data import Filters, apply_filters, facets, format_salary, last_update, sort, store, visible

HERE = Path(__file__).parent
app = FastAPI(title="Portail emploi Tunisie", docs_url="/api/docs")
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")

DOMAIN_COLORS = {
    "dev_logiciel": "#2563eb", "data_ia": "#7c3aed", "infra_it": "#0891b2", "finance_compta": "#047857",
    "commercial": "#ea580c", "marketing_com": "#db2777", "service_client": "#ca8a04", "rh_admin": "#4f46e5",
    "industrie": "#475569", "btp_archi": "#a16207", "logistique": "#0f766e", "sante": "#dc2626",
    "hotellerie": "#c2410c", "enseignement": "#65a30d", "autres": "#6b7280",
}


def _relative_day(ts) -> str:
    if pd.isna(ts):
        return ""
    days = (date.today() - ts.date()).days
    if days <= 0:
        return "aujourd'hui"
    if days == 1:
        return "hier"
    if days < 30:
        return f"il y a {days} jours"
    return ts.strftime("%d/%m/%Y")


templates.env.globals.update(DOMAINS=DOMAINS, COLORS=DOMAIN_COLORS, SOURCES=data.SOURCES,
                             PERIODES=data.PERIODES, relative_day=_relative_day, salary=format_salary)


def _filters(q, domaine, gouvernorat, contrat, source, periode, salaire, teletravail, archives, tri, page) -> Filters:
    return Filters(q=q.strip(), domaine=domaine if domaine in DOMAINS else "", gouvernorat=gouvernorat,
                   contrat=contrat, source=source if source in data.SOURCES else "",
                   periode=periode if periode in data.PERIODES else "", salaire=bool(salaire),
                   teletravail=bool(teletravail), archives=bool(archives),
                   tri=tri if tri in ("date", "salaire", "pertinence") else "date", page=max(1, page))


def _search(request_args: dict):
    f = _filters(**request_args)
    df = store.get()
    result = sort(apply_filters(df, f), f)
    pages = max(1, math.ceil(len(result) / data.PAGE_SIZE))
    f.page = min(f.page, pages)
    page_rows = result.iloc[(f.page - 1) * data.PAGE_SIZE: f.page * data.PAGE_SIZE]
    return f, df, result, page_rows, pages


@app.get("/", response_class=HTMLResponse)
def index(request: Request, q: str = "", domaine: str = "", gouvernorat: str = "", contrat: str = "",
          source: str = "", periode: str = "", salaire: str = "", teletravail: str = "",
          archives: str = "", tri: str = "date", page: int = 1):
    f, df, result, rows, pages = _search(dict(q=q, domaine=domaine, gouvernorat=gouvernorat, contrat=contrat,
                                              source=source, periode=periode, salaire=salaire,
                                              teletravail=teletravail, archives=archives, tri=tri, page=page))
    vis = visible(df)
    return templates.TemplateResponse(request, "index.html", {
        "f": f, "offres": rows.to_dict("records"), "total": len(result), "pages": pages,
        "facets": facets(df, f), "n_actives": len(vis),
        "n_nouvelles": int((vis["date_pub"] >= pd.Timestamp(date.today() - timedelta(days=1))).sum()),
        "derniere_scrape": df["date_scraping"].max() if len(df) else "", "maj": last_update(),
    })


@app.get("/offre/{offre_id:path}", response_class=HTMLResponse)
def offre(request: Request, offre_id: str):
    df = store.get()
    match = df[df["id"] == offre_id]
    if match.empty:
        raise HTTPException(404, "Offre introuvable")
    o = match.iloc[0].to_dict()
    vis = visible(df)
    similaires = vis[(vis["domaine_predit"] == o["domaine_predit"]) & (vis["id"] != o["id"])]
    if o.get("gouvernorat"):
        same_region = similaires[similaires["gouvernorat"] == o["gouvernorat"]]
        similaires = same_region if len(same_region) >= 3 else similaires
    similaires = similaires.sort_values("date_pub", ascending=False).head(5)
    autres_sites = df[df["doublon_de"] == o["id"]].to_dict("records")
    original = df[df["id"] == o["doublon_de"]].to_dict("records") if isinstance(o.get("doublon_de"), str) else []
    return templates.TemplateResponse(request, "offre.html", {
        "o": o, "similaires": similaires.to_dict("records"), "autres_sites": autres_sites, "original": original,
    })


def _model_results() -> dict:
    res = {}
    for name, path in (("tfidf", ROOT / "results" / "comparaison_tfidf.csv"),
                       ("camembert", ROOT / "results" / "comparaison_camembert.csv"),
                       ("camembert_final", ROOT / "results" / "comparaison_camembert_final.csv")):
        if path.exists():
            res[name] = pd.read_csv(path)
    if not res:
        return {"table": [], "jeux": []}
    allres = pd.concat(res.values(), ignore_index=True)
    table = allres.pivot_table(index="modele", columns="jeu", values="f1_macro", aggfunc="last")
    jeux = [j for j in ("val_faible", "gold_dev", "gold_test") if j in table.columns]
    table = table[jeux].sort_values(jeux[-1], ascending=False)
    return {"table": [(m, [None if pd.isna(v) else round(v, 3) for v in row]) for m, row in table.iterrows()],
            "jeux": jeux}


def compute_stats() -> dict:
    df = store.get()
    vis = visible(df)
    by_dom = vis["domaine_predit"].value_counts()
    sal = vis.assign(s=vis[["salaire_min", "salaire_max"]].mean(axis=1))
    sal = sal[sal["salaire_periode"].fillna("mois") == "mois"]
    sal_dom = sal.groupby("domaine_predit")["s"].agg(["median", "count"])
    since = pd.Timestamp(date.today() - timedelta(days=59))
    per_day = (vis[vis["date_pub"] >= since].groupby(vis["date_pub"].dt.date).size()
               .reindex([(since + pd.Timedelta(days=i)).date() for i in range(60)], fill_value=0))
    named = ~vis["entreprise"].map(normalize).isin(ANONYMOUS)
    top_companies = vis.loc[named, "entreprise"].value_counts().head(12)
    meta_path = ROOT / "models" / "tfidf_classifier.json"
    cam_path = ROOT / "models" / "camembert" / "meta.json"
    used = df["domaine_modele"].dropna().value_counts()
    return {
        "n_actives": len(vis), "n_total": len(df), "n_doublons": int(df["doublon_de"].notna().sum()),
        "n_entreprises": int(vis["entreprise"].nunique()),
        "par_domaine": [(k, DOMAINS.get(k, k), int(v)) for k, v in by_dom.items()],
        "par_source": [(data.SOURCES.get(k, k), int(v)) for k, v in vis["source"].value_counts().items()],
        "par_source_total": [(data.SOURCES.get(k, k), int(v)) for k, v in df["source"].value_counts().items()],
        "par_gouvernorat": [(k, int(v)) for k, v in vis["gouvernorat"].value_counts().head(15).items()],
        "par_jour": [(d.isoformat(), int(v)) for d, v in per_day.items()],
        "salaires": [(k, DOMAINS.get(k, k), round(r["median"]), int(r["count"]))
                     for k, r in sal_dom[sal_dom["count"] >= 5].sort_values("median", ascending=False).iterrows()],
        "taux_salaire": round(100 * (vis["salaire_min"].notna() | vis["salaire_max"].notna()).mean()) if len(vis) else 0,
        "top_entreprises": [(k, int(v)) for k, v in top_companies.items()],
        "modele_utilise": used.index[0] if len(used) else None,
        "modele_tfidf": json.loads(meta_path.read_text("utf-8")) if meta_path.exists() else None,
        "modele_camembert": json.loads(cam_path.read_text("utf-8")) if cam_path.exists() else None,
        "resultats": _model_results(),
        "maj": last_update(),
    }


@app.get("/stats", response_class=HTMLResponse)
def stats(request: Request):
    return templates.TemplateResponse(request, "stats.html", {"s": compute_stats()})


@app.get("/a-propos", response_class=HTMLResponse)
def a_propos(request: Request):
    return templates.TemplateResponse(request, "a_propos.html", {"DOMAINS": DOMAINS})


# ------------------------------------------------------------------ API JSON
API_FIELDS = ["id", "source", "url", "titre", "entreprise", "gouvernorat", "ville", "type_contrat",
              "mode_travail", "experience", "niveau_etude", "salaire_min", "salaire_max", "salaire_periode",
              "date_publication", "domaine_predit", "domaine_score", "actif"]


def _clean(records: list[dict]) -> list[dict]:
    return [{k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in r.items()} for r in records]


@app.get("/api/offres")
def api_offres(q: str = "", domaine: str = "", gouvernorat: str = "", contrat: str = "", source: str = "",
               periode: str = "", salaire: str = "", teletravail: str = "", archives: str = "",
               tri: str = "date", page: int = 1):
    f, _, result, rows, pages = _search(dict(q=q, domaine=domaine, gouvernorat=gouvernorat, contrat=contrat,
                                             source=source, periode=periode, salaire=salaire,
                                             teletravail=teletravail, archives=archives, tri=tri, page=page))
    return {"total": len(result), "page": f.page, "pages": pages,
            "offres": _clean(rows[API_FIELDS].to_dict("records"))}


@app.get("/api/offres/{offre_id:path}")
def api_offre(offre_id: str):
    df = store.get()
    match = df[df["id"] == offre_id]
    if match.empty:
        raise HTTPException(404, "Offre introuvable")
    return _clean(match[API_FIELDS + ["description", "mots_cles", "metiers"]].to_dict("records"))[0]


@app.get("/api/stats")
def api_stats():
    s = compute_stats()
    s.pop("resultats", None)
    return JSONResponse(json.loads(json.dumps(s, default=str)))


@app.get("/api/etat")
def api_etat():
    """Interrogé régulièrement par la page pour signaler les nouvelles offres."""
    df = store.get()
    return {"derniere_scrape": df["date_scraping"].max() if len(df) else None,
            "n_actives": len(visible(df)), "maj": last_update()}


@app.post("/api/classer")
def api_classer(payload: dict):
    """Classe un texte d'offre libre : {"titre": ..., "description": ...}."""
    from ml.predict import classify
    row = pd.DataFrame([{"titre": payload.get("titre", ""), "metiers": payload.get("categories", ""),
                         "mots_cles": payload.get("mots_cles", ""), "description": payload.get("description", "")}])
    pred, conf, used = classify(row)
    return {"domaine": pred[0], "libelle": DOMAINS[pred[0]], "confiance": round(float(conf[0]), 3), "modele": used}
