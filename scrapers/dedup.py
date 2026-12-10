"""Détection des offres publiées sur plusieurs sites.

L'empreinte dedup_hash (titre + entreprise + gouvernorat identiques) ne suffit
pas entre deux sites : Tanitjobs rallonge les titres (« Pâtissier(ère) (H/F) –
bar à jus et desserts… ») et les noms d'entreprise varient (« Farmavans » /
« LABORATOIRE FARMAVANS »). On compare donc par recouvrement de mots.

Deux offres de sources différentes sont considérées comme la même annonce si :
- même gouvernorat ;
- dates de publication à 7 jours d'écart au plus ;
- noms d'entreprise compatibles (mots en commun, ou une des deux anonyme) ;
- titres proches : au moins 50 % des mots du titre le plus court se retrouvent
  dans l'autre ;
- descriptions proches : indice de Jaccard des mots ≥ 0,5 (les vraies paires
  sont entre 0,6 et 1, les fausses sous 0,35).

Utilisation :
    python -m scrapers.dedup            # affiche les paires trouvées
    python -m scrapers.dedup --apply    # remplit la colonne doublon_de
"""

from __future__ import annotations

import argparse
from itertools import combinations

import pandas as pd

from .common import connect, normalize

STOPWORDS = {
    "h", "f", "hf", "de", "du", "des", "la", "le", "les", "et", "en", "a", "au", "aux",
    "un", "une", "pour", "sur", "avec", "d", "l", "e", "s", "ne", "re", "ere", "eur",
    "euse", "trice", "the", "and", "of", "in", "for", "poste", "postes", "recrute",
    "recrutement", "tunis", "tunisie", "ans", "experience", "minimum", "cdi", "cdd",
    "sivp", "civp", "confirme", "junior", "senior",
}
ANONYMOUS = {"", "entreprise anonyme", "anonyme", "confidentiel", "societe anonyme"}


def _tokens(text: str | None) -> set[str]:
    return {w for w in normalize(text).split() if len(w) > 1 and w not in STOPWORDS}


def _containment(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _same_company(a: str | None, b: str | None) -> bool | None:
    """True / False, ou None si l'une des deux entreprises est anonyme."""
    na, nb = normalize(a), normalize(b)
    if na in ANONYMOUS or nb in ANONYMOUS:
        return None
    return _containment(_tokens(a), _tokens(b)) >= 0.5 or na.replace(" ", "") == nb.replace(" ", "")


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def find_cross_duplicates(df: pd.DataFrame, max_days: int = 7,
                          min_title: float = 0.5, min_desc: float = 0.5) -> pd.DataFrame:
    """Renvoie les paires d'offres en double entre sources.

    Le titre et l'entreprise ne servent qu'à repérer des candidats : un titre
    d'un mot (« Comptable ») chez une « Entreprise Anonyme » ressemble à des
    dizaines d'offres. C'est la similarité des descriptions (Jaccard sur les
    mots) qui décide : mesurée sur les données, elle vaut 0,6 à 1 pour les vrais
    doublons et moins de 0,35 pour les faux."""
    df = df.copy()
    df["pub_date"] = pd.to_datetime(df["date_publication"], errors="coerce")
    df["title_tokens"] = df["titre"].map(_tokens)
    df["desc_tokens"] = df["description"].map(_tokens)
    pairs = []
    # On ne compare que des offres d'un même gouvernorat : beaucoup moins de paires.
    for _, group in df.groupby(df["gouvernorat"].fillna("").map(normalize)):
        rows = list(group.itertuples())
        for a, b in combinations(rows, 2):
            if a.source == b.source:
                continue
            if pd.notna(a.pub_date) and pd.notna(b.pub_date) and abs((a.pub_date - b.pub_date).days) > max_days:
                continue
            company = _same_company(a.entreprise, b.entreprise)
            if company is False:
                continue
            title_score = _containment(a.title_tokens, b.title_tokens)
            if title_score < min_title:
                continue
            desc_score = _jaccard(a.desc_tokens, b.desc_tokens)
            if desc_score >= min_desc:
                pairs.append({"id_a": a.id, "id_b": b.id,
                              "score_titre": round(title_score, 2),
                              "score_desc": round(desc_score, 2),
                              "titre_a": a.titre, "titre_b": b.titre,
                              "entreprise_a": a.entreprise, "entreprise_b": b.entreprise})
    return pd.DataFrame(pairs)


def apply_cross_duplicates(conn) -> int:
    """Recalcule la colonne doublon_de. On garde l'offre Keejob (texte souvent
    plus complet, salaire plus fréquent), puis Tanitjobs, et on marque l'autre."""
    df = pd.read_sql_query("SELECT * FROM offres WHERE actif = 1", conn)
    pairs = find_cross_duplicates(df)
    priority = {"keejob": 0, "tanitjobs": 1, "farojob": 2}
    conn.execute("UPDATE offres SET doublon_de = NULL")
    for p in pairs.itertuples():
        keep, drop = sorted([p.id_a, p.id_b], key=lambda i: priority.get(i.split(":")[0], 9))
        conn.execute("UPDATE offres SET doublon_de = ? WHERE id = ?", (keep, drop))
    conn.commit()
    return len(pairs)


def main() -> None:
    parser = argparse.ArgumentParser(description="Doublons entre sites d'emploi")
    parser.add_argument("--apply", action="store_true",
                        help="enregistrer les doublons dans la colonne doublon_de")
    args = parser.parse_args()

    conn = connect()
    df = pd.read_sql_query("SELECT * FROM offres WHERE actif = 1", conn)
    pairs = find_cross_duplicates(df)
    print(f"{len(pairs)} paires d'offres en double entre sites")
    with pd.option_context("display.max_colwidth", 60, "display.width", 200):
        if len(pairs):
            print(pairs[["score_titre", "score_desc", "titre_a", "titre_b", "entreprise_a", "entreprise_b"]]
                  .sort_values("score_desc").head(60).to_string(index=False))

    if args.apply:
        apply_cross_duplicates(conn)
        print("Colonne doublon_de mise à jour.")
    conn.close()


if __name__ == "__main__":
    main()
