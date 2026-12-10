"""Contrôle qualité de la base d'offres et export CSV.

Utilisation :
    python -m scrapers.report                 # statistiques dans le terminal
    python -m scrapers.report --csv           # + export data/offres.csv
"""

from __future__ import annotations

import argparse

import pandas as pd

from .common import DB_PATH, ROOT, connect

FIELDS = [
    "titre", "entreprise", "secteur_entreprise", "metiers", "mots_cles", "gouvernorat",
    "type_contrat", "mode_travail", "experience", "niveau_etude", "langues",
    "salaire_min", "date_publication", "date_expiration", "description",
]


def load() -> pd.DataFrame:
    conn = connect()
    df = pd.read_sql_query("SELECT * FROM offres", conn)
    conn.close()
    return df


def report(df: pd.DataFrame) -> None:
    print(f"Base : {DB_PATH}")
    print(f"{len(df)} offres, dont {int(df['actif'].sum())} actives\n")
    print("Par source :")
    print(df["source"].value_counts().to_string(), "\n")

    print("Taux de remplissage des champs (% par source) :")
    sub = df[FIELDS]
    filled = sub.notna() & sub.apply(lambda col: col.astype(str).str.strip() != "")
    table = (filled.groupby(df["source"]).mean() * 100).round(0).astype(int).T
    print(table.to_string(), "\n")

    print("Secteurs d'entreprise (top 15) :")
    print(df["secteur_entreprise"].value_counts().head(15).to_string(), "\n")

    for source, part in df.groupby("source"):
        # Keejob sépare les métiers par « | », Tanitjobs par des virgules.
        metiers = part["metiers"].dropna().str.split(r"\s*(?:\||,)\s*").explode()
        metiers = metiers[metiers != ""]
        print(f"Catégories métier {source} : {metiers.nunique()} distinctes (top 12) :")
        print(metiers.value_counts().head(12).to_string(), "\n")

    print("Gouvernorats (top 10) :")
    print(df["gouvernorat"].value_counts().head(10).to_string(), "\n")

    sal = df.dropna(subset=["salaire_min"])
    print(f"Salaire renseigné : {len(sal)} offres ({len(sal) / max(len(df), 1):.0%})")
    if len(sal):
        mensuel = sal[sal["salaire_periode"] == "mois"]["salaire_min"]
        print(f"  salaire mensuel min : médiane {mensuel.median():.0f} TND, "
              f"de {mensuel.min():.0f} à {mensuel.max():.0f} TND\n")

    lengths = df["description"].fillna("").str.len()
    print(f"Longueur des descriptions : médiane {lengths.median():.0f} caractères, "
          f"{(lengths < 200).sum()} offres de moins de 200 caractères\n")

    dups = df[df.duplicated("dedup_hash", keep=False)]
    print(f"Doublons exacts (même titre + entreprise + gouvernorat) : "
          f"{dups['dedup_hash'].nunique()} groupes, {len(dups)} offres")
    if "doublon_de" in df:
        print(f"Doublons entre sites (python -m scrapers.dedup --apply) : "
              f"{df['doublon_de'].notna().sum()} offres")

    dates = pd.to_datetime(df["date_publication"], errors="coerce")
    print(f"Dates de publication : du {dates.min():%Y-%m-%d} au {dates.max():%Y-%m-%d}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Statistiques de la base d'offres")
    parser.add_argument("--csv", action="store_true", help="exporter data/offres.csv")
    args = parser.parse_args()
    df = load()
    if df.empty:
        print("La base est vide : lancez d'abord un scraper.")
        return
    report(df)
    if args.csv:
        out = ROOT / "data" / "offres.csv"
        df.to_csv(out, index=False, encoding="utf-8-sig")  # utf-8-sig : lisible dans Excel
        print(f"\nExport : {out}")


if __name__ == "__main__":
    main()
