# Job Search Portal – Tunisie

Projet de machine learning (Sujet 3) :
1. **collecte** des offres d'emploi de Keejob, Tanitjobs et Farojob ;
2. **classification** automatique de chaque offre dans un domaine métier
   (TF-IDF + SVM / Naive Bayes / Random Forest / XGBoost, et CamemBERT) ;
3. **site web** de recherche avec filtres et tableau de bord, mis à jour en continu.

**Réalisé par :** Sadok Amin Ben Yahia et Abdelaziz Kammoun (RT4) — encadrement : Hazar Mliki.

Le rapport complet (méthode, résultats, limites) est dans [RAPPORT.md](RAPPORT.md),
la présentation dans [presentation/](presentation/) et l'analyse dans
[notebooks/analyse.ipynb](notebooks/analyse.ipynb).

## Démarrage rapide

```powershell
pip install -r requirements.txt
python -m web
```

Puis ouvrir http://127.0.0.1:8000. La base `data/jobs.db` et le modèle
`models/tfidf_classifier.joblib` sont déjà fournis. Le modèle CamemBERT
(442 Mo) n'est pas dans le dépôt : `python -m ml.camembert --final` le régénère.

Pour que le site se mette à jour tout seul (scraping + classification toutes les heures) :

```powershell
python -m web --update-every 60
```

ou, dans deux terminaux séparés : `python -m web` et `python pipeline.py --loop`.

## Toutes les commandes

| Étape | Commande | Effet |
|---|---|---|
| Collecte | `python -m scrapers.keejob` | nouvelles offres Keejob (`--limit 20` pour tester, `--refresh` pour tout re-télécharger) |
| | `python -m scrapers.tanitjobs` | idem Tanitjobs |
| | `python -m scrapers.farojob --since 2025-01-01` | offres Farojob publiées depuis une date |
| | `python -m scrapers.dedup --apply` | repère les offres publiées sur plusieurs sites (`doublon_de`) |
| | `python -m scrapers.report --csv` | rapport de qualité + export `data/offres.csv` |
| | `python -m scrapers.maintenance salaires` | recalcule les salaires sans re-télécharger |
| | `python -m scrapers.maintenance gouvernorats` | uniformise les noms de gouvernorats |
| Labels | `python -m ml.dataset` | statistiques du jeu d'entraînement (labels faibles) |
| | `python -m ml.gold stats` | résumé des jeux annotés à la main |
| Modèles | `python -m ml.train` | compare les modèles TF-IDF, sauvegarde le meilleur (≈ 2 min) |
| | `python -m ml.camembert --final` | fine-tuning de CamemBERT (≈ 1 h 30 sur CPU) |
| | `python -m ml.predict --all` | classe toutes les offres de la base |
| Mise à jour | `python pipeline.py` | un passage : scraping incrémental → doublons → classification |
| | `python pipeline.py --loop --interval 60` | passage toutes les 60 min |
| Site | `python -m web` | site sur le port 8000 (`--update-every 60` pour la mise à jour automatique) |

API JSON : `/api/offres?q=...&domaine=...`, `/api/offres/{id}`, `/api/stats`,
`/api/etat`, `POST /api/classer` ; documentation interactive sur `/api/docs`.

## Organisation

```
scrapers/      collecte : client poli (robots.txt, pauses), un module par site,
               doublons entre sites, rapport de qualité, maintenance
ml/            labels.py (domaines + labels faibles), gold.py (jeux annotés),
               dataset.py, train.py (TF-IDF), camembert.py, predict.py
ml/annotations annotations manuelles des jeux gold
web/           site FastAPI : app.py, data.py, templates/, static/
pipeline.py    mise à jour périodique
data/          jobs.db (SQLite), gold_*_labels.csv, journaux
models/        modèles entraînés
results/       comparaisons, matrices de confusion, rapports par domaine
```

## Sources

| Site | Méthode |
|---|---|
| Keejob | `llms-full.txt` pour la liste, page HTML (JSON-LD + champs) pour le détail |
| Tanitjobs | `sitemap.xml` + 1ʳᵉ page de `/jobs/`, page HTML (JSON-LD + `<dl>` + mots-clés) |
| Farojob | sitemaps `noo_job-sitemap*.xml` (offres récentes + archives utilisées pour l'entraînement) |

Sources exclues : Optioncarriere (captcha Cloudflare), LinkedIn (crawl interdit
par robots.txt, connexion requise), groupes Facebook (connexion obligatoire).

Bonnes pratiques : respect de `robots.txt`, 1,5 s minimum entre deux requêtes,
pause puis abandon si le site refuse nos requêtes en série, User-Agent qui
s'identifie comme projet étudiant, e-mails et téléphones masqués dans les descriptions.

## Champs collectés

`titre`, `entreprise`, `secteur_entreprise`, `metiers` (catégories du site),
`mots_cles`, `lieu`, `ville`, `gouvernorat`, `type_contrat`, `mode_travail`,
`experience`, `niveau_etude`, `langues`, `disponibilite`, `salaire_texte`,
`salaire_min`, `salaire_max`, `salaire_periode`, `date_publication`,
`date_expiration`, `description`, `dedup_hash`, `doublon_de`, `domaine_predit`,
`domaine_score`, `domaine_modele`, `actif`, `date_scraping`, `date_maj`.
