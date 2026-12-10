"""Jeu de test annoté à la main (« gold standard »).

Les labels faibles (ml/labels.py) servent à ENTRAÎNER. Pour savoir si le
modèle classe vraiment bien, il faut un jeu de test dont le label a été vérifié
par une personne, indépendamment des règles.

    python -m ml.gold sample dev    # échantillon -> data/gold_dev_a_annoter.csv
    python -m ml.gold sample test   # échantillon -> data/gold_test_a_annoter.csv
    python -m ml.gold stats         # résumé des fichiers annotés

Fichiers d'annotation data/gold_{dev,test}_labels.csv : colonnes id, label.
L'échantillon est stratifié selon le label faible (≈ 20 offres par domaine,
plus des offres sans label) pour avoir assez d'exemples des petites classes ;
les scores sont donc rapportés en F1 macro (moyenne par classe).

Les offres du jeu gold et leurs doublons sont EXCLUS de l'entraînement.
"""

from __future__ import annotations

import sys

import pandas as pd

from scrapers.common import ROOT, connect

from .labels import DOMAINS, weak_label

# Deux jeux annotés à la main, sans recouvrement :
# - « dev » (300 offres) : a servi à corriger les règles de labels faibles ;
# - « test » (230 offres) : tiré APRÈS avoir figé les règles, jamais regardé
#   pendant la mise au point. C'est lui qui donne le score final.
GOLD_FILES = {"dev": ROOT / "data" / "gold_dev_labels.csv",
              "test": ROOT / "data" / "gold_test_labels.csv"}
TO_ANNOTATE = {"dev": ROOT / "data" / "gold_dev_a_annoter.csv",
               "test": ROOT / "data" / "gold_test_a_annoter.csv"}


def load_gold(which: str = "test") -> pd.DataFrame:
    path = GOLD_FILES[which]
    gold = pd.read_csv(path, dtype=str)
    unknown = set(gold["label"]) - set(DOMAINS)
    if unknown:
        raise ValueError(f"labels inconnus dans {path.name} : {unknown}")
    return gold


def all_gold_ids() -> set[str]:
    return {i for w, p in GOLD_FILES.items() if p.exists() for i in load_gold(w)["id"]}


def sample(which: str = "dev", per_class: int = 20, unlabeled: int = 20, seed: int = 42) -> pd.DataFrame:
    conn = connect()
    df = pd.read_sql_query(
        "SELECT id, source, titre, metiers, description FROM offres "
        "WHERE source IN ('keejob', 'tanitjobs')", conn)
    conn.close()
    df = df[~df["id"].isin(all_gold_ids())]
    df["weak"] = [weak_label(t, m, d)[0] for t, m, d in zip(df.titre, df.metiers, df.description)]
    parts = [g.sample(min(len(g), per_class), random_state=seed)
             for _, g in df[df.weak.notna()].groupby("weak")]
    parts.append(df[df.weak.isna()].sample(min(unlabeled, df.weak.isna().sum()), random_state=seed))
    out = pd.concat(parts).sample(frac=1, random_state=seed)  # mélangé : on n'annote pas par bloc
    out["extrait"] = out["description"].fillna("").str.replace(r"\s+", " ", regex=True).str[:220]
    out[["id", "source", "titre", "extrait"]].to_csv(TO_ANNOTATE[which], index=False, encoding="utf-8-sig")
    return out


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stats"
    if cmd == "sample":
        which = sys.argv[2] if len(sys.argv) > 2 else "dev"
        out = sample(which, per_class=14 if which == "test" else 20, seed=7 if which == "test" else 42)
        print(f"{len(out)} offres -> {TO_ANNOTATE[which]}")
    else:
        for which in GOLD_FILES:
            if GOLD_FILES[which].exists():
                gold = load_gold(which)
                print(f"== {which} : {len(gold)} offres annotées")
                print(gold["label"].map(DOMAINS).value_counts().to_string())


if __name__ == "__main__":
    main()
