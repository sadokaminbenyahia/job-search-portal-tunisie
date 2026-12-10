"""Classe les offres de la base dans un domaine (colonne domaine_predit).

    python -m ml.predict              # offres pas encore classées
    python -m ml.predict --all        # toutes les offres (après ré-entraînement)
    python -m ml.predict --model tfidf|camembert

Par défaut on prend le modèle qui a le meilleur F1 macro sur le gold test
(d'après models/*.json) ; à défaut, le modèle TF-IDF.
"""

from __future__ import annotations

import argparse
import json
import logging
from functools import lru_cache

import numpy as np
import pandas as pd

from scrapers.common import connect

from .dataset import full_text
from .labels import DOMAINS
from .train import MODELS_DIR, prepare

log = logging.getLogger("ml.predict")


def _score(path) -> float:
    try:
        meta = json.loads(path.read_text("utf-8"))
        return float(meta["gold_test"]["f1_macro"])
    except (OSError, KeyError, ValueError, TypeError):
        return -1.0


def best_model_name() -> str:
    scores = {"tfidf": _score(MODELS_DIR / "tfidf_classifier.json"),
              "camembert": _score(MODELS_DIR / "camembert" / "meta.json")}
    return max(scores, key=scores.get)


@lru_cache(maxsize=2)
def _load(name: str):
    if name == "tfidf":
        import joblib
        return joblib.load(MODELS_DIR / "tfidf_classifier.joblib")
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    path = MODELS_DIR / "camembert"
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    return {"model": AutoModelForSequenceClassification.from_pretrained(path).to(device).eval(),
            "tokenizer": AutoTokenizer.from_pretrained(path), "device": device}


def classify(df: pd.DataFrame, name: str | None = None) -> tuple[np.ndarray, np.ndarray, str]:
    """df doit contenir titre, metiers, mots_cles, description.
    Renvoie (domaines, confiances, nom du modèle)."""
    name = name or best_model_name()
    df = df.copy()
    for col in ("titre", "metiers", "mots_cles", "description"):
        df[col] = df[col].fillna("")
    if len(df) == 0:
        return np.array([]), np.array([]), name
    bundle = _load(name)
    if name == "tfidf":
        pipe = bundle["pipeline"]
        X = prepare(df)
        pred = np.asarray(pipe.predict(X))
        clf = pipe.named_steps["clf"]
        if hasattr(pipe, "predict_proba") and hasattr(clf, "predict_proba"):
            conf = pipe.predict_proba(X).max(1)
        else:  # SVM : pas de probabilité, on normalise les scores de décision (softmax)
            dec = pipe.decision_function(X)
            e = np.exp((dec - dec.max(1, keepdims=True)) * 3)
            conf = (e / e.sum(1, keepdims=True)).max(1)
        return pred, conf, name
    from .camembert import LABELS, predict_proba
    proba = predict_proba(bundle["model"], bundle["tokenizer"], full_text(df).reset_index(drop=True),
                          bundle["device"])
    return np.array(LABELS)[proba.argmax(1)], proba.max(1), name


def classify_db(all_offers: bool = False, name: str | None = None) -> int:
    conn = connect()
    where = "" if all_offers else "WHERE domaine_predit IS NULL"
    df = pd.read_sql_query(f"SELECT id, titre, metiers, mots_cles, description FROM offres {where}", conn)
    if df.empty:
        conn.close()
        return 0
    pred, conf, used = classify(df, name)
    conn.executemany("UPDATE offres SET domaine_predit=?, domaine_score=?, domaine_modele=? WHERE id=?",
                     [(p, round(float(c), 4), used, i) for p, c, i in zip(pred, conf, df["id"])])
    conn.commit()
    conn.close()
    log.info("%d offres classées avec le modèle %s", len(df), used)
    return len(df)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--model", choices=["tfidf", "camembert"])
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    n = classify_db(args.all, args.model)
    conn = connect()
    counts = conn.execute("SELECT domaine_predit, COUNT(*) FROM offres GROUP BY 1 ORDER BY 2 DESC").fetchall()
    conn.close()
    print(f"{n} offres classées")
    for dom, c in counts:
        print(f"  {DOMAINS.get(dom, dom):45s} {c}")


if __name__ == "__main__":
    main()
