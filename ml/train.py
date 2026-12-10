"""Entraînement et comparaison des modèles TF-IDF.

    python -m ml.train            # compare les modèles, sauvegarde le meilleur
    python -m ml.train --quick    # sans RandomForest / XGBoost (plus rapide)

Protocole :
- entraînement sur les labels faibles (hors gold et doublons du gold) ;
- validation « faible » : 20 % des groupes de doublons mis de côté, label faible ;
- gold DEV (300 offres annotées) : sert à CHOISIR le modèle ;
- gold TEST (230 offres annotées, jamais utilisées pour régler quoi que ce
  soit) : score final rapporté.
Métrique principale : F1 macro (moyenne des F1 par domaine), car les domaines
sont déséquilibrés (industrie ≫ data/IA).

Représentation : deux TF-IDF concaténés
- titre + catégories : mots (1-2 grammes) et n-grammes de caractères (2-5),
  robustes aux variantes « développeur / developpeuse / dev » ;
- mots-clés + description : mots (1-2 grammes), 50 000 au plus.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_selection import SelectKBest, chi2
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder
from sklearn.svm import LinearSVC

from scrapers.common import ROOT, normalize

from .dataset import body_text, build, gold_frame, title_text, training_frame
from .labels import DOMAINS

MODELS_DIR = ROOT / "models"
RESULTS_DIR = ROOT / "results"
SEED = 42


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"title": title_text(df).map(normalize), "body": body_text(df).map(normalize)})


def features() -> ColumnTransformer:
    return ColumnTransformer([
        ("title_word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1), "title"),
        ("title_char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True,
                                       min_df=2, max_features=40000), "title"),
        ("body_word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=2,
                                      max_df=0.5, max_features=50000), "body"),
    ], transformer_weights={"title_word": 1.0, "title_char": 1.0, "body_word": 1.0})


def candidate_models(quick: bool) -> dict:
    models = {
        "Naive Bayes (Complement)": ComplementNB(alpha=0.1),
        "Régression logistique": LogisticRegression(C=3, max_iter=3000, class_weight="balanced"),
        # (un SVM calibré par CalibratedClassifierCV a été essayé pour avoir une
        # probabilité : F1 gold dev 0,80 contre 0,87 ; on garde le SVM brut)
        "SVM linéaire": LinearSVC(C=0.1, class_weight="balanced"),
    }
    if not quick:
        from xgboost import XGBClassifier
        models["Random Forest"] = RandomForestClassifier(
            n_estimators=500, class_weight="balanced_subsample", n_jobs=-1, random_state=SEED)
        # XGBoost sur 130 000 colonnes creuses prend ~10 min : on garde les
        # 5 000 colonnes les plus liées au domaine (test du chi²) avant les arbres.
        models["XGBoost"] = Pipeline([
            ("select", SelectKBest(chi2, k=5000)),
            ("xgb", XGBClassifier(n_estimators=300, max_depth=6, learning_rate=0.1, subsample=0.8,
                                  colsample_bytree=0.5, tree_method="hist", n_jobs=-1, random_state=SEED)),
        ])
    return models


def evaluate(y_true, y_pred) -> dict:
    return {"accuracy": round(accuracy_score(y_true, y_pred), 4),
            "f1_macro": round(f1_score(y_true, y_pred, average="macro", labels=sorted(set(y_true)),
                                       zero_division=0), 4)}


def split(train_df: pd.DataFrame):
    gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=SEED)
    tr, va = next(gss.split(train_df, train_df["weak"], groups=train_df["group"]))
    return train_df.iloc[tr], train_df.iloc[va]


def sample_weights(y: pd.Series) -> np.ndarray:
    """Poids « balanced » pour les modèles sans class_weight (NB, XGBoost)."""
    counts = y.value_counts()
    return y.map(len(y) / (len(counts) * counts)).to_numpy()


def fit(model, X: pd.DataFrame, y: pd.Series, encoder: LabelEncoder, weights=None) -> Pipeline:
    """weights : poids supplémentaires par exemple (ex. offres annotées à la main)."""
    pipe = Pipeline([("features", features()), ("clf", model)])
    final_step = model.steps[-1][1] if isinstance(model, Pipeline) else model
    kind = type(final_step).__name__
    weight_param = "clf__xgb__sample_weight" if isinstance(model, Pipeline) else "clf__sample_weight"
    w = None
    if kind in ("XGBClassifier", "ComplementNB"):  # pas de class_weight : on équilibre ici
        w = sample_weights(y)
    if weights is not None:
        w = (w if w is not None else np.ones(len(y))) * weights
    target = encoder.transform(y) if kind == "XGBClassifier" else y
    if w is None:
        pipe.fit(X, target)
    else:
        pipe.fit(X, target, **{weight_param: w})
    return pipe


def predict(pipe: Pipeline, X: pd.DataFrame, encoder: LabelEncoder) -> np.ndarray:
    pred = pipe.predict(X)
    if np.issubdtype(np.asarray(pred).dtype, np.integer):
        pred = encoder.inverse_transform(pred)
    return np.asarray(pred)


def save_reports(y_true, y_pred, tag: str) -> None:
    """Rapport par domaine (CSV) et matrice de confusion (PNG) sur le gold test."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.metrics import classification_report, confusion_matrix

    RESULTS_DIR.mkdir(exist_ok=True)
    labels = [d for d in DOMAINS if d in set(y_true) | set(y_pred)]
    rep = pd.DataFrame(classification_report(y_true, y_pred, labels=labels, output_dict=True,
                                             zero_division=0)).T
    rep.round(3).to_csv(RESULTS_DIR / f"rapport_par_domaine_{tag}.csv")
    cm = confusion_matrix(y_true, y_pred, labels=labels)
    fig, ax = plt.subplots(figsize=(9, 8))
    ax.imshow(cm, cmap="Blues")
    ax.set_xticks(range(len(labels)), labels, rotation=60, ha="right")
    ax.set_yticks(range(len(labels)), labels)
    for i in range(len(labels)):
        for j in range(len(labels)):
            if cm[i, j]:
                ax.text(j, i, cm[i, j], ha="center", va="center",
                        color="white" if cm[i, j] > cm.max() / 2 else "black", fontsize=8)
    ax.set_xlabel("Domaine prédit")
    ax.set_ylabel("Domaine réel (annotation)")
    ax.set_title(f"Matrice de confusion — gold test ({tag})")
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / f"confusion_{tag}.png", dpi=120)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()

    df = build()
    train_all = training_frame(df)
    tr, va = split(train_all)
    gold_dev, gold_test = gold_frame(df, "dev"), gold_frame(df, "test")
    encoder = LabelEncoder().fit(list(DOMAINS))
    print(f"train {len(tr)} | val faible {len(va)} | gold dev {len(gold_dev)} | gold test {len(gold_test)}")

    # Référence : les règles de labels faibles elles-mêmes, appliquées au gold
    rows = []
    for name, g in (("gold_dev", gold_dev), ("gold_test", gold_test)):
        pred = g["weak"].fillna("autres")  # pas de label = on répond « autres »
        rows.append({"modele": "Règles (labels faibles)", "jeu": name, **evaluate(g["label"], pred)})

    X_tr, X_va = prepare(tr), prepare(va)
    X_dev, X_test = prepare(gold_dev), prepare(gold_test)
    fitted = {}
    for name, model in candidate_models(args.quick).items():
        t0 = time.time()
        pipe = fit(model, X_tr, tr["weak"], encoder)
        secs = time.time() - t0
        fitted[name] = pipe
        for jeu, X, y in (("val_faible", X_va, va["weak"]), ("gold_dev", X_dev, gold_dev["label"]),
                          ("gold_test", X_test, gold_test["label"])):
            rows.append({"modele": name, "jeu": jeu, **evaluate(y, predict(pipe, X, encoder)),
                         "temps_s": round(secs, 1)})
        r = [x for x in rows if x["modele"] == name]
        print(f"{name:28s} {secs:6.1f}s  " + "  ".join(f"{x['jeu']} F1={x['f1_macro']:.3f}" for x in r))

    res = pd.DataFrame(rows)
    RESULTS_DIR.mkdir(exist_ok=True)
    res.to_csv(RESULTS_DIR / "comparaison_tfidf.csv", index=False)
    table = res.pivot_table(index="modele", columns="jeu", values="f1_macro")
    print("\nF1 macro\n" + table.round(3).to_string())

    # Choix sur le gold DEV uniquement. Le modèle final est ré-entraîné sur
    # tout le jeu faible + les 300 offres du gold dev (labels humains, poids 3) :
    # elles corrigent des erreurs des règles et renforcent les petits domaines.
    # Le gold TEST reste intact pour la mesure finale.
    dev_scores = res[res.jeu == "gold_dev"].set_index("modele")["f1_macro"].drop("Règles (labels faibles)")
    best = dev_scores.idxmax()
    print(f"\nMeilleur sur gold dev : {best}")
    X_final = pd.concat([prepare(train_all), X_dev], ignore_index=True)
    y_final = pd.concat([train_all["weak"], gold_dev["label"]], ignore_index=True)
    w_final = np.r_[np.ones(len(train_all)), np.full(len(gold_dev), 3.0)]
    final = fit(candidate_models(args.quick)[best], X_final, y_final, encoder, weights=w_final)
    test_pred = predict(final, X_test, encoder)
    final_scores = evaluate(gold_test["label"], test_pred)
    rows.append({"modele": f"{best} — final (faible + gold dev)", "jeu": "gold_test", **final_scores})
    pd.DataFrame(rows).to_csv(RESULTS_DIR / "comparaison_tfidf.csv", index=False)
    print(f"Modèle final (faible + gold dev) -> gold test : {final_scores}")
    save_reports(gold_test["label"], test_pred, "tfidf")

    MODELS_DIR.mkdir(exist_ok=True)
    joblib.dump({"pipeline": final, "encoder": encoder, "name": best}, MODELS_DIR / "tfidf_classifier.joblib")
    pd.DataFrame({"id": gold_test["id"], "titre": gold_test["titre"], "label": gold_test["label"],
                  "pred": test_pred}).to_csv(RESULTS_DIR / "predictions_gold_test_tfidf.csv", index=False)
    meta = {"modele": best, "gold_test": final_scores, "n_train": len(train_all) + len(gold_dev),
            "date": time.strftime("%Y-%m-%d %H:%M")}
    (MODELS_DIR / "tfidf_classifier.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
    print(f"Modèle sauvegardé dans {MODELS_DIR / 'tfidf_classifier.joblib'}")


if __name__ == "__main__":
    main()
