"""Construction du jeu de données pour la classification par domaine.

- Texte d'entrée : titre, catégories du site, mots-clés et description.
- Label d'entraînement : label faible (ml/labels.py).
- Groupes de doublons : deux offres identiques (même empreinte, doublon entre
  sites, ou même début de description) appartiennent au même groupe. Un groupe
  entier va soit dans l'entraînement, soit dans la validation : sinon le modèle
  serait évalué sur des offres qu'il a déjà vues.
- Les offres du jeu gold (annoté à la main) et tous leurs doublons sont retirés
  de l'entraînement.
"""

from __future__ import annotations

import pandas as pd

from scrapers.common import connect, normalize

from .gold import all_gold_ids, load_gold
from .labels import weak_label

DESC_MAX_CHARS = 3000


def load_offers() -> pd.DataFrame:
    conn = connect()
    df = pd.read_sql_query(
        "SELECT id, source, titre, entreprise, metiers, mots_cles, description, "
        "dedup_hash, doublon_de, date_publication, actif FROM offres", conn)
    conn.close()
    for col in ("titre", "metiers", "mots_cles", "description"):
        df[col] = df[col].fillna("")
    return df


def title_text(df: pd.DataFrame) -> pd.Series:
    """Partie courte et très informative : titre + catégories du site."""
    return df["titre"] + " | " + df["metiers"]


def body_text(df: pd.DataFrame) -> pd.Series:
    return df["mots_cles"] + "\n" + df["description"].str[:DESC_MAX_CHARS]


def full_text(df: pd.DataFrame, max_chars: int = 1500) -> pd.Series:
    """Texte unique pour CamemBERT (le titre en premier : il est tronqué en dernier)."""
    return (df["titre"] + " | " + df["metiers"] + " | " + df["mots_cles"] + " | "
            + df["description"].str[:max_chars])


def _duplicate_groups(df: pd.DataFrame) -> pd.Series:
    """Union-find sur trois signaux de doublon ; renvoie un identifiant de groupe."""
    parent = {i: i for i in df["id"]}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    fingerprint = df["description"].map(lambda d: normalize(d)[:300])
    for key in (df["dedup_hash"], fingerprint.where(fingerprint.str.len() >= 100)):
        first: dict[str, str] = {}
        for oid, k in zip(df["id"], key):
            if not isinstance(k, str) or not k:
                continue
            if k in first:
                union(first[k], oid)
            else:
                first[k] = oid
    for oid, other in zip(df["id"], df["doublon_de"]):
        if isinstance(other, str) and other in parent:
            union(oid, other)
    return df["id"].map(find)


def build() -> pd.DataFrame:
    """Toutes les offres avec label faible, origine du label, groupe et statut gold."""
    df = load_offers()
    labels = [weak_label(t, m, d) for t, m, d in zip(df.titre, df.metiers, df.description)]
    df["weak"] = [lab for lab, _ in labels]
    df["weak_origin"] = [orig for _, orig in labels]
    df["group"] = _duplicate_groups(df)
    gold_ids = all_gold_ids()
    gold_groups = set(df.loc[df["id"].isin(gold_ids), "group"])
    df["in_gold_group"] = df["group"].isin(gold_groups)
    return df


def training_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Offres utilisables pour l'entraînement : avec label, hors gold, un seul
    représentant par groupe de doublons (évite de sur-pondérer les annonces
    republiées)."""
    train = df[df["weak"].notna() & ~df["in_gold_group"]]
    return train.drop_duplicates("group")


def gold_frame(df: pd.DataFrame, which: str) -> pd.DataFrame:
    gold = load_gold(which)
    out = df.set_index("id").loc[gold["id"]].reset_index()
    out["label"] = gold["label"].values
    return out


if __name__ == "__main__":
    d = build()
    t = training_frame(d)
    print(f"{len(d)} offres, {d['weak'].notna().sum()} avec label faible, "
          f"{d['group'].nunique()} groupes de doublons")
    print(f"entraînement : {len(t)} offres (une par groupe, hors gold)")
    print(t["weak_origin"].value_counts().to_string())
    print(t["weak"].value_counts().to_string())
    print(d.groupby("source")["weak"].apply(lambda s: f"{s.notna().mean():.0%}").to_string())
