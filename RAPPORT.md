# Rapport – Sujet 3 : Job Search Portal (Tunisie)

**Réalisé par :** Sadok Amin Ben Yahia et Abdelaziz Kammoun — classe RT4
**Encadrement :** Hazar Mliki
**Matière :** Machine Learning — décembre 2026

> Projet de Machine Learning : collecte d'offres d'emploi tunisiennes, portail web
> mis à jour automatiquement, et classification de chaque offre dans un domaine.
> Tous les chiffres ci-dessous proviennent de la base réelle `data/jobs.db`
> (état au 10/12/2026) et des fichiers du dossier `results/`.

## 1. Objectifs

| Exigence du sujet | Réalisation |
|---|---|
| Scraper Tanitjobs, Keejob, Farojob | 3 scrapers dans `scrapers/` (4 355 offres collectées) |
| LinkedIn / Facebook (optionnel) | Non fait, volontairement (voir § 2.4) |
| Date, salaire, secteur, entreprise, etc. | 20+ champs normalisés (§ 3) |
| Présentation en « temps réel » | Portail FastAPI + pipeline de mise à jour périodique (§ 7) |
| Classification en domaines | 15 domaines ; TF-IDF + NB / LogReg / SVM / RF / XGBoost, et CamemBERT (§ 5–6) |

## 2. Collecte des données (scraping)

### 2.1 Règles de politesse (`scrapers/common.py`)
- Respect de `robots.txt` (vérifié avant chaque requête).
- Délai minimal entre deux requêtes (1,5 s par défaut, réglable avec `--delay`).
- Nouvelles tentatives avec attente croissante en cas d'erreur réseau ou d'erreur 5xx.
- Coupe-circuit : après 5 refus consécutifs (HTTP 400/403), le scraper fait une pause de 5 minutes. Après 2 pauses, il s'arrête proprement (`BlockedError`) au lieu d'insister.
- User-Agent identifiable, sans donnée personnelle.
- Les pages expirées ou supprimées sont mémorisées dans la table `pages_ignorees` pour ne pas être redemandées.

### 2.2 Les trois sites

| Site | Méthode | Offres | Actives | Avec salaire |
|---|---|---|---|---|
| Tanitjobs | sitemap.xml + 1re page de /jobs/, puis fiche (JSON-LD + blocs libellé/valeur) | 2 784 | 2 777 | 573 |
| Keejob | fichier llms-full.txt (repli : liste paginée), puis fiche (JSON-LD + blocs) | 891 | 862 | 469 |
| Farojob | sitemaps WordPress, puis fiche (HTML, pas de JSON-LD) | 680 | 5 | 21 |
| **Total** | | **4 355** | **3 644** | **1 063** |

Après dédoublonnage, **3 568 offres** sont visibles sur le portail (actives et non doublons).

### 2.3 Dédoublonnage (`scrapers/dedup.py`)
- **Sur un même site** : une empreinte de la description (`dedup_hash`, les 300 premiers caractères normalisés) regroupe les réannonces.
- **Entre sites** : une même offre publiée sur plusieurs sites (même entreprise, titre proche, dates proches) est rattachée à une offre de référence (`doublon_de`). La priorité est keejob > tanitjobs > farojob. Résultat : 81 paires, 76 offres marquées comme doublons.
- Les employeurs anonymes (« Confidentiel », « Société… ») ne sont jamais utilisés pour rapprocher deux offres.

### 2.4 Limites rencontrées
- **Farojob limite le débit.** Après environ 340 requêtes, le site répond HTTP 400 à tout. Même avec un délai de 4 s, le blocage est revenu ; le coupe-circuit a alors arrêté le scraper proprement. Farojob ne contient donc que 680 offres, presque toutes anciennes : seules 5 sont encore dans la fenêtre « active ». En production, le pipeline ne demande que les offres récentes (300 au maximum par passage), ce qui reste sous le seuil de blocage.
- **LinkedIn et Facebook ne sont pas scrapés.** Leurs conditions d'utilisation interdisent la collecte automatisée, les pages exigent une connexion et elles sont protégées contre les robots. Une intégration légale passerait par leurs API officielles, qui exigent un partenariat.
- Le salaire n'est indiqué que dans 24 % des offres collectées (28 % des offres actives). Quand le champ dédié est vide, on le cherche aussi dans la description (« salaire : 1200 – 1500 DT »).

## 3. Données obtenues

Table `offres` (SQLite) : identifiant `source:id`, titre, entreprise, gouvernorat (normalisé sur les 24 gouvernorats + « Autre / étranger »), type de contrat, expérience, niveau d'étude, salaire min/max/période (TND), date de publication et d'expiration, secteur/métiers du site, mots-clés, description, URL, dates de collecte, état actif, doublon, et domaine prédit avec son score et le modèle qui l'a produit.

L'export CSV se fait avec `python -m scrapers.report --csv` (→ `data/offres.csv`). Le notebook `notebooks/analyse.ipynb` contient l'exploration : taux de remplissage des champs par site, gouvernorats, volume par mois, salaires par domaine.

## 4. Les 15 domaines

| Code | Domaine | Offres visibles |
|---|---|---|
| industrie | Industrie, Ingénierie & Maintenance | 897 |
| commercial | Commercial & Vente | 616 |
| finance_compta | Finance, Comptabilité & Banque | 369 |
| logistique | Logistique, Achats & Transport | 301 |
| rh_admin | RH, Administration & Juridique | 259 |
| service_client | Service Client & Call Center | 220 |
| marketing_com | Marketing & Communication | 193 |
| btp_archi | BTP, Architecture & Immobilier | 172 |
| sante | Santé & Pharmacie | 117 |
| dev_logiciel | Développement Web & Logiciel | 103 |
| hotellerie | Hôtellerie, Restauration & Tourisme | 98 |
| enseignement | Enseignement & Formation | 82 |
| infra_it | Réseaux, Systèmes & Support IT | 66 |
| data_ia | Data & IA | 43 |
| autres | Autres métiers (sécurité, nettoyage, services) | 32 |

Le tableau compte les offres visibles par domaine prédit. Les classes sont très déséquilibrées : il y a 28 fois plus d'offres en industrie qu'en « autres ». C'est pourquoi la métrique principale est le **F1 macro**, qui donne le même poids à chaque domaine.

## 5. Méthode de classification

### 5.1 Le problème des labels
Les sites ont chacun leur propre nomenclature de secteurs, différente de nos 15 domaines et souvent imprécise (« Autre », « Services »). Annoter 4 000 offres à la main est impossible dans le temps du TP. On a donc utilisé une **supervision faible** (`ml/labels.py`) :
1. **Règles sur le titre** : des expressions régulières ordonnées sont d'abord appliquées à la partie principale du titre (avant « – », « | », « : », « (H/F) »), puis au titre complet. Exemples : *téléconseiller* → service client, *comptable* → finance, *business developer* → commercial (et non développement logiciel).
2. **Sinon**, correspondance entre les catégories du site et nos domaines.
3. **Sinon**, l'offre reste sans label et ne sert pas à l'entraînement.

Résultat : 4 264 offres sur 4 355 ont un label faible. Après dédoublonnage et exclusion des offres gold, il reste 3 372 offres d'entraînement.

### 5.2 Jeux annotés à la main (gold)
Mesurer un modèle contre des labels faibles mesure surtout sa capacité à imiter les règles. On a donc constitué deux jeux annotés manuellement (`ml/gold.py`, `data/gold_*_labels.csv`) :
- **gold dev** : 300 offres tirées de façon stratifiée. Il a servi à corriger les règles et à choisir le modèle.
- **gold test** : 230 offres tirées *après* avoir figé les règles et le choix du modèle (graine 7, environ 14 offres par domaine). Il sert uniquement au chiffre final.

> ⚠️ **À vérifier par l'étudiant** : ces 530 annotations ont été produites par l'assistant
> IA (Claude) qui a aidé au projet, en lisant le titre et la description de chaque offre. Elles doivent être
> relues avant la soutenance. Les fichiers `ml/annotations/*.txt` (format « index label »)
> permettent de les corriger, puis de relancer `python -m ml.train`.

Qualité des labels faibles mesurée sur les jeux gold :

| Jeu | Couverture | Exactitude (offres couvertes) | F1 macro |
|---|---|---|---|
| gold dev | 98,3 % | 92,5 % | 0,927 |
| gold test | 91,3 % | 82,4 % | 0,821 |

Avant les corrections faites avec le dev, l'exactitude n'était que de 70,4 %. L'écart entre dev et test (0,93 → 0,82) montre l'effet du sur-ajustement des règles au jeu qui a servi à les écrire. C'est exactement ce qui justifie un jeu de test séparé.

### 5.3 Protocole d'évaluation (`ml/dataset.py`, `ml/train.py`)
- **Séparation par groupes** : les réannonces et doublons entre sites sont réunis en groupes (union-find sur `dedup_hash` et `doublon_de`). Un groupe est entièrement en train ou entièrement en validation (`GroupShuffleSplit`), sinon le modèle « reconnaît » des textes quasi identiques.
- Les groupes qui contiennent une offre gold sont retirés de l'entraînement.
- Dans un groupe d'entraînement, une seule offre est gardée.
- Trois mesures :
  - *val_faible* : 20 % des groupes, contre leur label faible ;
  - *gold_dev* : sert à la sélection du modèle ;
  - *gold_test* : chiffre final.

### 5.4 Représentations et modèles
- **TF-IDF** (`ColumnTransformer`) :
  - titre + métiers : mots de 1 à 2 grammes (15 696 variables), plus morceaux de 2 à 5 caractères (12 912 variables, plafond fixé à 40 000), robustes aux fautes et au franglais ;
  - corps (mots-clés + 3 000 premiers caractères de la description) : mots de 1 à 2 grammes (50 000 variables, le plafond fixé) ;
  - au total, environ 78 600 variables par offre.
- **Modèles** :
  - Naive Bayes complément (α = 0,1) ;
  - régression logistique (C = 3) ;
  - SVM linéaire (C = 0,1) ;
  - Random Forest (500 arbres) ;
  - XGBoost (sur les 5 000 meilleures variables selon χ², pour ramener l'entraînement de 568 s à environ 80 s).
- Les classes sont pondérées (`class_weight="balanced"` ou poids d'échantillon équivalents).
- **CamemBERT** (`ml/camembert.py`, `camembert-base`) : fine-tuning complet sur CPU, 256 tokens (titre + métiers + description), 3 époques, lr 4e-5, entropie croisée pondérée par classe.
- **Modèle final** : le meilleur modèle sur gold dev est ré-entraîné sur les labels faibles **plus** le gold dev (poids 3, c'est-à-dire que chaque offre du dev compte trois fois). Il est ensuite évalué une seule fois sur le gold test.

## 6. Résultats

### 6.1 Comparaison (F1 macro)

| Modèle | val_faible | gold_dev | gold_test | Temps d'entraînement |
|---|---|---|---|---|
| Règles (labels faibles) | – | 0,905 | 0,768 | – |
| Naive Bayes (complément) | 0,765 | 0,823 | 0,812 | 2 s |
| Régression logistique | 0,850 | 0,795 | 0,772 | 8 s |
| SVM linéaire | 0,847 | 0,852 | 0,776 | 2 s |
| Random Forest | 0,732 | 0,648 | 0,637 | 4 s |
| XGBoost | 0,812 | 0,763 | 0,729 | 82 s |
| CamemBERT (labels faibles seuls) | 0,733 | 0,741 | 0,695 | 80 min |
| **SVM linéaire – final (faible + gold dev)** | – | – | **0,811** (acc. 0,817) | 3 s |
| CamemBERT – final (faible + gold dev) | – | – | 0,796 (acc. 0,804) | 109 min |

Graphique : `results/comparaison_modeles.png`. Matrices de confusion : `results/confusion_tfidf.png`, `results/confusion_camembert_final.png`.

### 6.2 Lecture des résultats
- **Le modèle retenu est le SVM linéaire final** : F1 macro 0,811 et exactitude 81,7 % sur un test jamais vu. Il est meilleur que les règles qui ont produit ses labels (0,768) : en apprenant du vocabulaire de la description, il généralise mieux que des expressions régulières sur le titre.
- **Choix sur le dev, pas sur le test.** Sur le gold test, Naive Bayes (entraîné sur les seuls labels faibles) obtient 0,812, à égalité avec le SVM final. Mais le choix a été fait sur le gold dev, où le SVM était nettement devant (0,852 contre 0,823). Choisir après coup le meilleur sur le test serait une fuite. L'écart de 0,001 est de toute façon bien inférieur à la marge d'erreur (± 0,05).
- **Les modèles linéaires dominent.** Avec environ 3 400 textes et 79 000 variables creuses, NB, LogReg et SVM sont rapides et performants. Random Forest et XGBoost s'adaptent mal à ce type de données (beaucoup de dimensions, peu d'exemples) et sur-apprennent le bruit des labels faibles.
- **CamemBERT ne dépasse pas le SVM**, pour quatre raisons :
  1. il est entraîné sur des labels faibles bruités : il apprend à imiter les règles, et ses erreurs avec ;
  2. le jeu est petit pour un fine-tuning complet ;
  3. le budget CPU impose 3 époques et 256 tokens ;
  4. le titre, qui porte l'essentiel de l'information, est noyé dans un texte long.
  
  L'ajout des 300 offres gold dev fait passer CamemBERT de 0,695 à 0,796, ce qui montre que **la qualité des labels compte plus que le modèle**. Avec un GPU et plus de données annotées, il deviendrait probablement le meilleur.
- **Le gold dev est optimiste.** Les règles y obtiennent 0,905 parce qu'elles ont été écrites en le regardant. Seul le gold test doit être cité comme performance réelle.
- Les deux modèles sont complémentaires. CamemBERT est meilleur sur finance (1,00 contre 0,88), service client (0,80 contre 0,67) et data/IA (0,70 contre 0,50). Le SVM est meilleur sur « autres » (0,90 contre 0,48) et réseaux/IT (0,82 contre 0,67). Une combinaison des deux serait une piste d'amélioration.

### 6.3 Scores par domaine (SVM final, gold test)

| Domaine | Précision | Rappel | F1 | Effectif |
|---|---|---|---|---|
| Enseignement | 1,00 | 1,00 | 1,00 | 14 |
| Hôtellerie | 0,93 | 1,00 | 0,96 | 13 |
| Autres | 1,00 | 0,81 | 0,90 | 16 |
| Finance | 0,88 | 0,88 | 0,88 | 16 |
| Logistique | 0,88 | 0,88 | 0,88 | 17 |
| Marketing | 0,78 | 0,93 | 0,85 | 15 |
| Santé | 1,00 | 0,73 | 0,85 | 15 |
| Dév. logiciel | 0,76 | 0,93 | 0,84 | 14 |
| Réseaux & IT | 0,85 | 0,79 | 0,82 | 14 |
| BTP | 0,92 | 0,71 | 0,80 | 17 |
| Industrie | 0,73 | 0,86 | 0,79 | 22 |
| RH & admin | 0,70 | 0,82 | 0,76 | 17 |
| Commercial | 0,72 | 0,65 | 0,68 | 20 |
| Service client | 0,67 | 0,67 | 0,67 | 12 |
| Data & IA | 0,50 | 0,50 | 0,50 | 8 |

### 6.4 Analyse des erreurs
Sur 230 offres, le SVM final en classe 42 dans le mauvais domaine. La plupart de ces erreurs se trouvent sur des frontières réellement ambiguës, où un humain hésiterait aussi :
- **BTP → industrie** (5 erreurs) : ingénieur génie civil dans une usine, technicien CVC, construction métallique. Le vocabulaire technique est commun aux deux domaines.
- **Commercial ↔ marketing** (3) : « chargé de développement commercial et marketing digital ».
- **Data & IA → dév. logiciel** (3) : « développeur IA », « ingénieur Python / machine learning ». La classe data_ia est aussi la plus petite (8 offres en test), donc chaque erreur pèse lourd sur son F1.
- **Commercial ↔ service client** : télévendeur, conseiller clientèle avec objectifs de vente.

Le détail des erreurs est listé dans le notebook (§ 4) et dans `results/predictions_gold_test_tfidf.csv`.

## 7. Portail web et mise à jour en temps réel

### 7.1 Site (`web/`, FastAPI + Jinja2)
Lancement : `python -m web --update-every 60`, puis ouvrir http://localhost:8000

- **Accueil** : liste paginée des offres, avec recherche plein texte et filtres. On filtre par domaine, site, gouvernorat, contrat, période de publication (24 h / 7 j / 30 j), « avec salaire uniquement », télétravail et archives. Les offres se trient par date, salaire ou pertinence. Le nombre d'offres s'affiche pour chaque valeur de filtre.
- **Fiche offre** : tous les champs, domaine prédit avec son score de confiance, lien vers l'annonce d'origine, et sources des doublons.
- **Statistiques** : offres par domaine, site, gouvernorat et jour ; salaire médian par domaine ; entreprises qui recrutent le plus ; tableau de comparaison des modèles.
- **À propos** : méthode, et formulaire pour tester le classifieur sur un titre ou une description saisis.
- **API JSON** :
  - `/api/offres` (mêmes filtres que la page d'accueil), `/api/offres/{id}`, `/api/stats` ;
  - `/api/etat` (date de la dernière mise à jour) ;
  - `POST /api/classer` (classification d'un texte).
- **« Temps réel » côté navigateur** : la page interroge `/api/etat` toutes les 60 s. Si de nouvelles offres sont arrivées, un bandeau propose de recharger. Côté serveur, les données sont mises en cache et ce cache est invalidé dès que la base change.

### 7.2 Pipeline de mise à jour (`pipeline.py`)
`python pipeline.py --loop --interval 60` (ou `python -m web --update-every 60`, qui fait tourner le pipeline dans un thread). À chaque passage :
1. collecte incrémentale sur chaque site : seules les nouvelles offres sont demandées, et les pages déjà vues ou ignorées sont sautées ;
2. désactivation des offres disparues des listes ou dont la date d'expiration est passée ;
3. dédoublonnage entre sites ;
4. classification des nouvelles offres par le meilleur modèle (choisi automatiquement d'après le score gold test enregistré) ;
5. journalisation dans la table `mises_a_jour` (début, fin, statut, détail par site).

Un site en échec (par exemple Farojob bloqué) n'interrompt pas les autres.

## 8. Limites et améliorations possibles
- **Annotations** : les jeux gold ont été annotés par l'assistant IA, sans vérification humaine ; il faut les relire. Avec 230 offres en test, un F1 de 0,81 a une marge d'incertitude d'environ ± 0,05. Il faudrait 500 offres ou plus pour un chiffre plus fiable.
- **Farojob** : il faudrait un délai plus long (10 s ou plus) et une collecte étalée sur plusieurs jours, ou un accord avec le site.
- **Modèles** : combiner SVM et CamemBERT ; fine-tuner CamemBERT sur GPU avec le titre séparé ; apprentissage actif (annoter en priorité les offres où les deux modèles ne sont pas d'accord).
- **Multi-label** : certaines offres relèvent vraiment de deux domaines (BTP/industrie, commercial/marketing). Une sortie « top 2 » serait plus honnête.
- **Déploiement** : passer à PostgreSQL, planifier le pipeline avec cron ou systemd plutôt qu'un thread, et mettre le site derrière un serveur web avec HTTPS.

## 9. Reproduire

```bash
pip install -r requirements.txt
python pipeline.py                    # collecte + dédoublonnage + classification
python -m ml.train                    # TF-IDF : comparaison, modèle final, rapports
python -m ml.camembert                # CamemBERT comparable (≈ 1 h 20 sur CPU)
python -m ml.camembert --final        # CamemBERT final (≈ 1 h 50 sur CPU)
python -m ml.predict --all            # reclasse toute la base avec le meilleur modèle
python notebooks/build_notebook.py    # régénère le notebook d'analyse
python -m web --update-every 60       # portail sur http://localhost:8000
```
