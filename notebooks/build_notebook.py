"""Génère notebooks/analyse.ipynb (exécuter ensuite avec nbconvert --execute)."""
import nbformat as nbf
from pathlib import Path

nb = nbf.v4.new_notebook()
md, code = nbf.v4.new_markdown_cell, nbf.v4.new_code_cell
nb.cells = [
md("""# Job Search Portal – Tunisie : analyse des données et des modèles

Ce notebook reprend les étapes du projet sur la base réelle (`data/jobs.db`) :
exploration des offres collectées, qualité des labels faibles, comparaison des
modèles et analyse des erreurs. Les scripts complets sont dans `scrapers/` et `ml/`."""),
code("""import os, sys
from pathlib import Path
ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
os.chdir(ROOT); sys.path.insert(0, str(ROOT))
import warnings; warnings.filterwarnings("ignore")
import pandas as pd, numpy as np, matplotlib.pyplot as plt
from ml.labels import DOMAINS
from ml.dataset import build, gold_frame
pd.set_option("display.max_colwidth", 80)
df = build()
print(len(df), "offres")
df.groupby("source").agg(offres=("id", "size"), actives=("actif", "sum"))"""),
md("## 1. Exploration des offres\n### Taux de remplissage des champs par site"),
code("""fields = ["entreprise", "metiers", "mots_cles", "gouvernorat", "type_contrat", "experience",
          "niveau_etude", "salaire_min", "date_publication", "description"]
full = pd.read_sql_query("SELECT * FROM offres", __import__("scrapers.common", fromlist=["connect"]).connect())
fill = full.groupby("source")[fields].agg(lambda s: s.replace("", np.nan).notna().mean() * 100).round(0).T
fill"""),
md("### Répartition par gouvernorat et par mois de publication"),
code("""fig, ax = plt.subplots(1, 2, figsize=(14, 4.5))
act = full[(full.actif == 1) & full.doublon_de.isna()]
act["gouvernorat"].value_counts().head(12).plot.barh(ax=ax[0], color="#b91c1c"); ax[0].invert_yaxis()
ax[0].set_title("Offres actives par gouvernorat (top 12)")
pd.to_datetime(full["date_publication"], errors="coerce").dt.to_period("M").value_counts().sort_index().tail(12).plot.bar(ax=ax[1], color="#57534e")
ax[1].set_title("Offres en base par mois de publication (12 derniers mois)")
plt.tight_layout(); plt.show()"""),
md("### Salaires proposés (TND / mois)\nSeule une partie des offres affiche un salaire ; on prend le milieu de la fourchette."),
code("""s = act.assign(sal=act[["salaire_min", "salaire_max"]].mean(axis=1))
s = s[(s.salaire_periode.fillna("mois") == "mois") & s.sal.notna()]
print(f"{len(s)} offres actives avec salaire ({len(s)/len(act):.0%}) ; médiane {s.sal.median():.0f} TND")
order = s.groupby("domaine_predit").sal.median().sort_values().index
fig, ax = plt.subplots(figsize=(10, 5))
ax.boxplot([s[s.domaine_predit == d].sal for d in order], vert=False, showfliers=False)
ax.set_yticklabels([DOMAINS[d] for d in order]); ax.set_xlabel("TND / mois"); ax.set_title("Salaire proposé par domaine prédit")
plt.tight_layout(); plt.show()"""),
md("""## 2. Labels faibles

Les sites n'utilisent pas nos 15 domaines. On fabrique des labels automatiquement (`ml/labels.py`) :
règles sur le titre d'abord, puis catégories du site. Leur qualité est mesurée sur deux jeux annotés à la main :
**gold dev** (300 offres, utilisé pour corriger les règles) et **gold test** (230 offres, tiré après avoir figé les règles)."""),
code("""print(df.weak_origin.value_counts(normalize=True).round(3))
from sklearn.metrics import f1_score
for w in ["dev", "test"]:
    g = gold_frame(df, w); m = g.weak.notna()
    print(f"gold {w}: couverture {m.mean():.1%}, exactitude {(g.weak == g.label)[m].mean():.1%}, "
          f"F1 macro {f1_score(g.label[m], g.weak[m], average='macro'):.3f}")"""),
code("""df[df.weak.notna()].weak.map(DOMAINS).value_counts().plot.barh(figsize=(8, 5), color="#475569")
plt.gca().invert_yaxis(); plt.title("Labels faibles par domaine (toute la base)"); plt.show()"""),
md("## 3. Comparaison des modèles\nF1 macro ; *val_faible* = 20 % des offres (groupes de doublons séparés) avec label faible."),
code("""res = pd.concat([pd.read_csv(p) for p in sorted(Path("results").glob("comparaison_*.csv"))], ignore_index=True)
table = res.pivot_table(index="modele", columns="jeu", values="f1_macro", aggfunc="last")
table = table[[c for c in ["val_faible", "gold_dev", "gold_test"] if c in table]].sort_values("gold_test", ascending=False)
table.round(3)"""),
code("""table["gold_test"].sort_values().plot.barh(figsize=(8, 4.5), color="#b91c1c")
plt.xlabel("F1 macro sur le gold test"); plt.xlim(0.5, 1); plt.title("Comparaison des modèles"); plt.tight_layout()
plt.savefig("results/comparaison_modeles.png", dpi=120); plt.show()"""),
md("## 4. Analyse des erreurs du modèle retenu"),
code("""from IPython.display import Image, display
for p in ["results/confusion_tfidf.png", "results/confusion_camembert_final.png"]:
    if Path(p).exists(): display(Image(p))"""),
code("""pred = pd.read_csv("results/predictions_gold_test_tfidf.csv")
pd.read_csv("results/rapport_par_domaine_tfidf.csv", index_col=0).round(2)"""),
code("""err = pred[pred.label != pred.pred]
print(len(err), "erreurs sur", len(pred))
err.assign(label=err.label.map(DOMAINS), pred=err.pred.map(DOMAINS))[["titre", "label", "pred"]].head(25)"""),
md("## 5. Démonstration"),
code("""from ml.predict import classify
ex = pd.DataFrame({"titre": ["Développeur Full Stack React / Node.js", "Comptable confirmé", "Téléconseiller francophone",
                             "Data Analyst Power BI", "Chef de chantier bâtiment", "Infirmier de nuit"],
                   "metiers": "", "mots_cles": "", "description": ""})
p, c, m = classify(ex)
ex.assign(domaine=[DOMAINS[x] for x in p], score=np.round(c, 2))[["titre", "domaine", "score"]]"""),
]
nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
nbf.write(nb, Path(__file__).with_name("analyse.ipynb"))
