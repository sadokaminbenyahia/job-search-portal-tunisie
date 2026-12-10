# Explication de la présentation — les idées de chaque diapo

Présentation : [presentation/Job_Search_Portal.pptx](presentation/Job_Search_Portal.pptx) · 11 diapos · ≈ 11 min

---

## Diapo 1 — Titre

**Sujet :** présentation du projet.

- Sujet 3 du TP : un portail d'offres d'emploi pour la Tunisie.
- Trois objectifs :
  - collecter les offres ;
  - les afficher sur un site à jour ;
  - les classer par domaine.
- À droite : une capture du site réalisé.

## Diapo 2 — Quatre étapes, un pipeline

**Sujet :** l'architecture générale du projet.

- Collecter : un programme par site (Tanitjobs, Keejob, Farojob).
- Stocker : base SQLite, nettoyage, doublons retirés.
- Classer : un modèle attribue 1 domaine sur 15.
- Présenter : un site web mis à jour chaque heure.
- Chiffres :
  - **4 355** offres collectées ;
  - **3 568** visibles (actives et sans doublon) ;
  - **15** domaines.

## Diapo 3 — Notre méthode : CRISP-DM

**Sujet :** la méthode suivie pour mener le projet.

- CRISP-DM : la méthode standard d'un projet de data science, avec 6 phases qui forment un cycle.
- Les 6 phases appliquées au projet :
  1. Métier : classer les offres d'emploi tunisiennes par domaine ;
  2. Données : 3 sites, aucun domaine fourni, 28 % de salaires ;
  3. Préparation : nettoyage, doublons, labels faibles, TF-IDF ;
  4. Modélisation : 6 modèles comparés, SVM linéaire retenu ;
  5. Évaluation : F1 macro, gold dev pour choisir, gold test pour le score final (0,811) ;
  6. Déploiement : portail web mis à jour chaque heure.
- C'est un cycle, pas une ligne droite : l'évaluation sur le gold dev nous a fait revenir à la préparation pour corriger les règles (flèche rouge en pointillés).
- La suite de la présentation suit ces phases dans l'ordre.

## Diapo 4 — La collecte sur trois sites

**Sujet :** comment on récupère les offres.

- Le graphique compte les offres par site :
  - Tanitjobs est la plus grosse source ;
  - Farojob n'a presque que des archives.
- 1,5 s d'attente entre deux requêtes, pour ne pas surcharger les sites.
- Coupe-circuit : arrêt propre si un site nous bloque.
- JSON-LD : un format standard de données caché dans les pages, plus fiable que le HTML.
- Farojob bloque après ≈ 340 requêtes.
- LinkedIn et Facebook sont exclus : ils interdisent le scraping.

## Diapo 5 — Des données propres et utiles

**Sujet :** le nettoyage des données et un premier résultat.

- Le graphique montre le salaire médian par domaine :
  - l'informatique et la data paient le plus (≈ 1 500 TND) ;
  - l'enseignement paie le moins (≈ 750 TND).
- Seules **28 %** des offres actives affichent un salaire.
- Les lieux sont ramenés aux **24 gouvernorats**.
- **76** doublons entre sites ont été détectés et retirés.

## Diapo 6 — Le défi : pas de labels

**Sujet :** le problème principal du projet, et comment on l'a contourné.

- Les offres n'ont pas de domaine dans notre liste : impossible d'entraîner un modèle directement.
- Solution : des **labels faibles**, automatiques mais imparfaits, attribués dans cet ordre :
  1. règles sur le titre ;
  2. sinon, la catégorie du site ;
  3. sinon, pas de label.
- **4 264 / 4 355** offres étiquetées automatiquement.
- Deux jeux vérifiés à la main :
  - **Gold dev (300)** : corriger les règles et choisir le modèle ;
  - **Gold test (230)** : le score final, utilisé une seule fois.
- Les règles font 0,93 sur le dev et 0,82 sur le test : le jeu qui sert à régler est trop optimiste.

## Diapo 7 — Du texte aux modèles

**Sujet :** comment un texte devient quelque chose qu'un modèle peut lire.

- ① **TF-IDF** transforme le texte en nombres. Exemple : « Développeur Full Stack ».
  - Mots du titre : « developpeur », « full stack ».
  - Morceaux de lettres : « dev », « velo »… les fautes sont tolérées.
  - Mots de la description : « react », « api »…
- Résultat : **≈ 79 000 nombres par offre**. Un mot pèse lourd s'il est fréquent dans l'offre et rare ailleurs.
- ② **6 modèles comparés**, qui prédisent chacun 1 domaine sur 15.
  - Le SVM linéaire est retenu.
  - CamemBERT lit directement le texte, sans TF-IDF.
- Évaluer sans tricher :
  - une offre republiée reste d'un seul côté du découpage ;
  - le gold test ne sert jamais à apprendre ;
  - F1 macro : chaque domaine compte autant.

## Diapo 8 — Notre démarche, étape par étape

**Sujet :** l'ordre du travail, c'est-à-dire sur quoi chaque modèle apprend et sur quoi il est noté.

- Les 3 jeux de données :
  - labels faibles (3 372) : pour apprendre ;
  - gold dev (300) : pour corriger et choisir ;
  - gold test (230) : sous clé jusqu'à la fin.
- Étape 1, comparer 6 modèles :
  - ils apprennent sur les labels faibles et sont notés sur le gold dev ;
  - SVM 0,852 contre Naive Bayes 0,823, donc on garde le SVM.
- Étape 2, ré-entraîner le SVM :
  - il apprend sur les labels faibles + le gold dev (poids × 3) ;
  - c'est le modèle final, celui qui classe le site.
- Étape 3, mesure finale : le SVM est noté une seule fois sur le gold test, **F1 macro 0,811**.
- Idée clé : toutes les décisions sont prises sur le dev, le test ne sert qu'à la fin.

## Diapo 9 — Le SVM linéaire l'emporte

**Sujet :** les résultats sur le gold test.

- SVM final : **F1 macro 0,811**, soit **81,7 %** des offres bien classées.
- Le modèle fait mieux que les règles qui l'ont entraîné (0,768), car il lit aussi la description.
- Les modèles linéaires gagnent ; les arbres (Random Forest, XGBoost) apprennent le bruit des labels.
- CamemBERT passe de 0,695 à 0,796 avec 300 labels humains : la qualité des labels compte plus que le modèle.
- Naive Bayes fait jeu égal sur le test (0,812), mais le choix s'est fait sur le dev, et l'écart est dans la marge d'erreur.

## Diapo 10 — Ce que disent les erreurs

**Sujet :** où le modèle se trompe, et pourquoi.

- Le graphique montre le F1 par domaine :
  - presque parfait quand le vocabulaire est typé (Enseignement 1,00, Hôtellerie 0,96) ;
  - plus faible pour Commercial, Service client et Data & IA (0,50).
- Confusions fréquentes :
  - BTP → Industrie (génie civil en usine) ;
  - Commercial ↔ Marketing ;
  - Data & IA → Développement (« développeur IA »).
- Ce sont des frontières ambiguës, même pour un humain.
- Data & IA est le plus petit domaine : chaque erreur pèse lourd sur son score.

## Diapo 11 — Un portail quasi temps réel

**Sujet :** le site web, et sa mise à jour automatique.

- La capture montre le site filtré sur « Data & IA » : recherche, filtres, tri, domaine prédit.
- La mise à jour se fait en 4 étapes :
  1. collecte des nouvelles offres toutes les 60 min ;
  2. offres expirées et doublons retirés ;
  3. nouvelles offres classées par le SVM ;
  4. un bandeau « nouvelles offres » s'affiche sur la page.
- Conclusion à dire à l'oral :
  - une chaîne complète, de la collecte au site ;
  - un F1 macro de 0,811 sur des offres jamais vues.
