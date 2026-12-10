"""Fine-tuning de CamemBERT (modèle BERT français) pour la classification.

    python -m ml.camembert                 # entraîne sur le jeu faible, évalue (comparable à ml.train)
    python -m ml.camembert --final         # entraîne sur jeu faible + gold dev, sauvegarde le modèle
    python -m ml.camembert --epochs 1 --limit 200   # essai rapide

Entrée : « titre | catégories | mots-clés | description » tronqué à 256 jetons
(le titre est en tête, il n'est donc jamais coupé).
Perte : entropie croisée pondérée par classe (racine de l'inverse de la
fréquence) pour ne pas sacrifier les petits domaines.
Fonctionne sur CPU (≈ 30-60 min) ; utilise le GPU si torch le voit.
"""

from __future__ import annotations

import argparse
import json
import math
import time

import numpy as np
import pandas as pd
import torch
from torch.utils.data import DataLoader, TensorDataset

from .dataset import build, full_text, gold_frame, training_frame
from .labels import DOMAINS
from .train import MODELS_DIR, RESULTS_DIR, SEED, evaluate, save_reports, split

MODEL_NAME = "camembert-base"
MAX_LEN = 256
LABELS = list(DOMAINS)
LABEL2ID = {lab: i for i, lab in enumerate(LABELS)}


def encode(tokenizer, texts: pd.Series) -> dict:
    return tokenizer(list(texts), truncation=True, max_length=MAX_LEN, padding="max_length",
                     return_tensors="pt")


@torch.no_grad()
def predict_proba(model, tokenizer, texts: pd.Series, device, batch_size: int = 32) -> np.ndarray:
    model.eval()
    out = []
    for i in range(0, len(texts), batch_size):
        enc = tokenizer(list(texts.iloc[i:i + batch_size]), truncation=True, max_length=MAX_LEN,
                        padding=True, return_tensors="pt").to(device)
        out.append(torch.softmax(model(**enc).logits, dim=-1).cpu().numpy())
    return np.concatenate(out) if out else np.zeros((0, len(LABELS)))


def train_model(texts: pd.Series, labels: pd.Series, epochs: int, device, log_every: int = 20):
    from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

    torch.manual_seed(SEED)
    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    model = AutoModelForSequenceClassification.from_pretrained(
        MODEL_NAME, num_labels=len(LABELS), id2label=dict(enumerate(LABELS)), label2id=LABEL2ID).to(device)

    enc = encode(tokenizer, texts)
    y = torch.tensor(labels.map(LABEL2ID).to_numpy())
    loader = DataLoader(TensorDataset(enc["input_ids"], enc["attention_mask"], y), batch_size=16, shuffle=True)

    counts = np.bincount(y.numpy(), minlength=len(LABELS)).astype(float)
    w = np.where(counts > 0, 1 / np.sqrt(np.maximum(counts, 1)), 0)
    w = w / w[counts > 0].mean()
    loss_fn = torch.nn.CrossEntropyLoss(weight=torch.tensor(w, dtype=torch.float).to(device))

    optim = torch.optim.AdamW(model.parameters(), lr=4e-5, weight_decay=0.01)
    total = epochs * len(loader)
    sched = get_linear_schedule_with_warmup(optim, int(0.06 * total), total)
    step, t0 = 0, time.time()
    for epoch in range(epochs):
        model.train()
        for ids, mask, yb in loader:
            ids, mask, yb = ids.to(device), mask.to(device), yb.to(device)
            # on coupe le rembourrage inutile du lot pour aller plus vite
            keep = int(mask.sum(1).max())
            loss = loss_fn(model(input_ids=ids[:, :keep], attention_mask=mask[:, :keep]).logits, yb)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optim.step(), sched.step(), optim.zero_grad()
            step += 1
            if step % log_every == 0 or step == total:
                el = time.time() - t0
                print(f"époque {epoch + 1}/{epochs} pas {step}/{total} perte {loss.item():.3f} "
                      f"({el / 60:.1f} min, reste ≈ {el / step * (total - step) / 60:.0f} min)", flush=True)
    return model, tokenizer


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--final", action="store_true", help="ajoute le gold dev à l'entraînement et sauvegarde")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--limit", type=int, default=None, help="limite le nombre d'exemples (essai)")
    args = ap.parse_args()

    torch.set_num_threads(max(1, torch.get_num_threads()))
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    df = build()
    train_all = training_frame(df)
    gold_dev, gold_test = gold_frame(df, "dev"), gold_frame(df, "test")

    if args.final:
        # gold dev ajouté deux fois : labels humains, plus fiables que les labels faibles
        texts = pd.concat([full_text(train_all), full_text(gold_dev), full_text(gold_dev)], ignore_index=True)
        labels = pd.concat([train_all["weak"], gold_dev["label"], gold_dev["label"]], ignore_index=True)
        evals = {"gold_test": gold_test}
    else:
        tr, va = split(train_all)
        texts, labels = full_text(tr).reset_index(drop=True), tr["weak"].reset_index(drop=True)
        va = va.assign(label=va["weak"])
        evals = {"val_faible": va, "gold_dev": gold_dev, "gold_test": gold_test}
    if args.limit:
        idx = texts.sample(min(args.limit, len(texts)), random_state=SEED).index
        texts, labels = texts.loc[idx].reset_index(drop=True), labels.loc[idx].reset_index(drop=True)
    print(f"{len(texts)} exemples d'entraînement, {args.epochs} époques, appareil {device}", flush=True)

    t0 = time.time()
    model, tokenizer = train_model(texts, labels, args.epochs, device,
                                   log_every=max(1, math.ceil(len(texts) / 16 / 10)))
    train_min = (time.time() - t0) / 60

    tag = "camembert_final" if args.final else "camembert"
    rows = []
    for jeu, g in evals.items():
        proba = predict_proba(model, tokenizer, full_text(g).reset_index(drop=True), device)
        pred = np.array(LABELS)[proba.argmax(1)]
        rows.append({"modele": "CamemBERT" + (" — final (faible + gold dev)" if args.final else ""),
                     "jeu": jeu, **evaluate(g["label"], pred), "temps_s": round(train_min * 60)})
        print(rows[-1], flush=True)
        if jeu == "gold_test":
            save_reports(g["label"], pred, tag)
            pd.DataFrame({"id": g["id"], "titre": g["titre"], "label": g["label"], "pred": pred}).to_csv(
                RESULTS_DIR / f"predictions_gold_test_{tag}.csv", index=False)
    RESULTS_DIR.mkdir(exist_ok=True)
    pd.DataFrame(rows).to_csv(RESULTS_DIR / f"comparaison_{tag}.csv", index=False)

    if args.final and not args.limit:
        out = MODELS_DIR / "camembert"
        model.save_pretrained(out)
        tokenizer.save_pretrained(out)
        (out / "meta.json").write_text(json.dumps(
            {"gold_test": rows[-1], "n_train": len(texts), "epochs": args.epochs,
             "date": time.strftime("%Y-%m-%d %H:%M")}, ensure_ascii=False, indent=2), "utf-8")
        print(f"Modèle sauvegardé dans {out}")


if __name__ == "__main__":
    main()
