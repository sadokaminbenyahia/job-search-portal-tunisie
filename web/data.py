"""Accès aux offres pour le site : cache en mémoire rechargé dès que la base change.

La base fait quelques milliers d'offres : on la garde en mémoire dans un
DataFrame et on filtre avec pandas. Une requête SQL très légère (« empreinte »)
détecte toute modification (nouvelle offre, classification, désactivation) :
le site affiche donc les nouvelles offres dès que le pipeline les a écrites.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

from ml.labels import DOMAINS
from scrapers.common import connect, normalize

SOURCES = {"keejob": "Keejob", "tanitjobs": "Tanitjobs", "farojob": "Farojob"}
CONTRATS = ["CDI", "CDD", "SIVP", "Karama", "Stage", "Freelance", "Temps partiel", "Intérim"]
PERIODES = {"1": "Dernières 24 h", "7": "7 derniers jours", "30": "30 derniers jours"}
PAGE_SIZE = 20

_FINGERPRINT_SQL = ("SELECT COUNT(*), MAX(date_maj), SUM(actif), COUNT(domaine_predit), "
                    "COUNT(doublon_de), TOTAL(domaine_score), COUNT(gouvernorat) FROM offres")


class OfferStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fingerprint = None
        self._df = pd.DataFrame()

    def _load(self) -> pd.DataFrame:
        conn = connect()
        df = pd.read_sql_query("SELECT * FROM offres", conn)
        conn.close()
        for col in ("titre", "entreprise", "metiers", "mots_cles", "description", "ville", "lieu"):
            df[col] = df[col].fillna("")
        df["date_pub"] = pd.to_datetime(df["date_publication"], errors="coerce")
        df["search"] = (df["titre"] + " " + df["entreprise"] + " " + df["metiers"] + " " + df["mots_cles"]
                        + " " + df["ville"] + " " + df["description"].str[:4000]).map(normalize)
        df["search_titre"] = (df["titre"] + " " + df["mots_cles"]).map(normalize)
        df["domaine_label"] = df["domaine_predit"].map(DOMAINS).fillna("Non classé")
        df["source_label"] = df["source"].map(SOURCES).fillna(df["source"])
        return df

    def get(self) -> pd.DataFrame:
        conn = connect()
        fp = tuple(conn.execute(_FINGERPRINT_SQL).fetchone())
        conn.close()
        with self._lock:
            if fp != self._fingerprint:
                self._df = self._load()
                self._fingerprint = fp
            return self._df


store = OfferStore()


@dataclass
class Filters:
    q: str = ""
    domaine: str = ""
    gouvernorat: str = ""
    contrat: str = ""
    source: str = ""
    periode: str = ""
    salaire: bool = False
    teletravail: bool = False
    archives: bool = False   # inclure les offres expirées
    tri: str = "date"        # date | salaire | pertinence
    page: int = 1
    extra: dict = field(default_factory=dict)

    def query_string(self, **override) -> str:
        from urllib.parse import urlencode
        values = {"q": self.q, "domaine": self.domaine, "gouvernorat": self.gouvernorat,
                  "contrat": self.contrat, "source": self.source, "periode": self.periode,
                  "salaire": "1" if self.salaire else "", "teletravail": "1" if self.teletravail else "",
                  "archives": "1" if self.archives else "", "tri": self.tri if self.tri != "date" else ""}
        values.update({k: v for k, v in override.items()})
        return urlencode({k: v for k, v in values.items() if v not in ("", None)})


def visible(df: pd.DataFrame, archives: bool = False) -> pd.DataFrame:
    """Offres affichées par défaut : actives, sans les doublons d'un autre site."""
    out = df[df["doublon_de"].isna()]
    return out if archives else out[out["actif"] == 1]


_search_cache: dict = {}


def _matches(df: pd.DataFrame, q: str) -> pd.Series:
    """Offres contenant tous les mots de la recherche (début de mot, sans accents).
    Mis en cache : la même recherche sert à la liste et aux 4 compteurs de filtres."""
    key = (id(df), q)
    if key not in _search_cache:
        if len(_search_cache) > 64:
            _search_cache.clear()
        mask = pd.Series(True, index=df.index)
        for t in normalize(q).split():
            mask &= df["search"].str.contains(rf"\b{t}", regex=True)
        _search_cache[key] = mask
    return _search_cache[key]


def apply_filters(df: pd.DataFrame, f: Filters, skip: str | None = None) -> pd.DataFrame:
    """skip : nom d'un filtre à ignorer (pour compter les facettes de ce filtre)."""
    out = visible(df, f.archives)
    if f.q:
        out = out[_matches(df, f.q).loc[out.index]]
    if f.domaine and skip != "domaine":
        out = out[out["domaine_predit"] == f.domaine]
    if f.gouvernorat and skip != "gouvernorat":
        out = out[out["gouvernorat"] == f.gouvernorat]
    if f.contrat and skip != "contrat":
        out = out[out["type_contrat"].fillna("").str.contains(f.contrat, case=False, regex=False)]
    if f.source and skip != "source":
        out = out[out["source"] == f.source]
    if f.periode in PERIODES:
        since = pd.Timestamp(date.today() - timedelta(days=int(f.periode)))
        out = out[out["date_pub"] >= since]
    if f.salaire:
        out = out[out["salaire_min"].notna() | out["salaire_max"].notna()]
    if f.teletravail:
        out = out[out["mode_travail"].fillna("").str.contains("lé|distance|ybride", regex=True)]
    return out


def sort(df: pd.DataFrame, f: Filters) -> pd.DataFrame:
    if f.tri == "salaire":
        key = df["salaire_max"].fillna(df["salaire_min"])
        return df.assign(_k=key).sort_values(["_k", "date_pub"], ascending=[False, False], na_position="last")
    if f.tri == "pertinence" and f.q:
        terms = normalize(f.q).split()
        score = sum(df["search_titre"].str.contains(rf"\b{t}", regex=True).astype(int) for t in terms)
        return df.assign(_k=score).sort_values(["_k", "date_pub"], ascending=[False, False])
    return df.sort_values(["date_pub", "date_scraping"], ascending=[False, False], na_position="last")


def facets(df: pd.DataFrame, f: Filters) -> dict:
    """Nombre d'offres par valeur de chaque filtre, compte tenu des AUTRES filtres."""
    dom = apply_filters(df, f, skip="domaine")["domaine_predit"].value_counts()
    gouv = apply_filters(df, f, skip="gouvernorat")["gouvernorat"].value_counts()
    src = apply_filters(df, f, skip="source")["source"].value_counts()
    ctr_base = apply_filters(df, f, skip="contrat")["type_contrat"].fillna("")
    return {
        "domaine": [(k, DOMAINS[k], int(dom.get(k, 0))) for k in DOMAINS],
        "gouvernorat": [(k, k, int(v)) for k, v in gouv.items()],
        "source": [(k, SOURCES.get(k, k), int(src.get(k, 0))) for k in SOURCES],
        "contrat": [(c, c, int(ctr_base.str.contains(c, case=False, regex=False).sum())) for c in CONTRATS],
    }


def format_salary(row) -> str | None:
    lo, hi = row.get("salaire_min"), row.get("salaire_max")
    per = {"an": " / an", "heure": " / heure"}.get(row.get("salaire_periode") or "", " / mois")

    def fmt(x):
        return f"{x:,.0f}".replace(",", " ")

    if pd.notna(lo) and pd.notna(hi) and lo != hi:
        return f"{fmt(lo)} – {fmt(hi)} TND{per}"
    if pd.notna(lo) and pd.notna(hi):
        return f"{fmt(lo)} TND{per}"
    if pd.notna(lo):
        return f"à partir de {fmt(lo)} TND{per}"
    if pd.notna(hi):
        return f"jusqu'à {fmt(hi)} TND{per}"
    return None


def last_update() -> dict | None:
    conn = connect()
    try:
        row = conn.execute("SELECT debut, fin, statut, details FROM mises_a_jour "
                           "ORDER BY id DESC LIMIT 1").fetchone()
    except Exception:
        row = None
    conn.close()
    if not row:
        return None
    return {"debut": row[0], "fin": row[1], "statut": row[2],
            "details": json.loads(row[3]) if row[3] else {}}
