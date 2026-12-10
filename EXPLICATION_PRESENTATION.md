# Explication de la présentation, diapo par diapo

Pour chaque diapo :
- **Ce qu'on voit** : chaque élément, ce qu'il veut dire et d'où vient le chiffre ;
- **À comprendre** : les notions à maîtriser pour ne pas être pris de court ;
- **À dire** : un texte oral naturel, à adapter avec vos mots ;
- **Questions possibles** : avec une réponse courte ;
- **Transition** : la phrase qui amène la diapo suivante.

Présentation : [presentation/Job_Search_Portal.pptx](presentation/Job_Search_Portal.pptx), **10 diapos, ≈ 10 minutes**.

---

## Structure de la présentation

| # | Diapo | Durée |
|---|---|---|
| 1 | Titre | 30 s |
| 2 | Quatre étapes, un pipeline | 1 min |
| 3 | La collecte sur trois sites | 1 min |
| 4 | Des données propres et utiles | 1 min |
| 5 | Le défi : pas de labels | 1 min |
| 6 | Du texte aux modèles | 1 min |
| 7 | **Notre démarche, étape par étape** (nouvelle) | 1 min |
| 8 | Le SVM linéaire l'emporte | 1 min |
| 9 | Ce que disent les erreurs | 1 min |
| 10 | Un portail quasi temps réel, puis **conclusion orale** | 1 min 30 |

La diapo 7 a été ajoutée pour rendre la méthode claire : elle montre **dans l'ordre** sur quelles données chaque modèle apprend et sur quelles données il est noté. Comme elle explique le rôle du gold dev et du gold test, les diapos 5 et 8 peuvent être dites plus vite (1 min chacune).

Il n'y a plus de diapo « Limites et perspectives » ni de diapo « Merci / Questions » : la présentation se termine sur le portail (diapo 10).
- La **conclusion se dit à l'oral** sur la diapo 10 (texte prêt plus bas).
- Les **limites** sont à garder en tête pour les questions : si le professeur les demande, la réponse est dans la dernière partie de ce document.

## Répartition proposée (≈ 5 min chacun)

| Diapos | Qui | Thème | Durée |
|---|---|---|---|
| 1 à 5 | Sadok | Projet, collecte, données, labels | ≈ 5 min |
| 6 à 10 + conclusion | Abdelaziz | Modèles, démarche, résultats, erreurs, portail | ≈ 5 min 30 |

Changer d'orateur à la diapo 6 tombe bien : c'est là qu'on passe des **données** au **machine learning**.

---

## Diapo 1 — Titre : « Job Search Portal — Tunisie »

**Ce qu'on voit**
- L'étiquette rouge « Projet Machine Learning · Sujet 3 » : le numéro du sujet du TP.
- Le titre et le sous-titre, qui résument les trois parties du sujet :
  - **collecter** les offres ;
  - les **présenter** sur un portail en temps réel ;
  - les **classer** par domaine.
- À droite, une **vraie capture** du site que vous avez construit, filtré sur le domaine « Data & IA ».
- En bas, les noms, la classe (RT4) et l'encadrement.

**À comprendre**
- « Temps réel » veut dire ici **quasi temps réel** : le site se met à jour automatiquement toutes les heures, pas à la seconde. C'est suffisant, car les sites sources ne publient que quelques dizaines d'offres par heure.

**À dire (≈ 30 s)**
> « Bonjour. Notre projet répond au sujet 3 : un portail de recherche d'emploi pour la Tunisie. Il a trois objectifs : collecter automatiquement les offres de Tanitjobs, Keejob et Farojob, les afficher sur un site qui se met à jour tout seul, et classer chaque offre dans un domaine métier grâce au machine learning. À droite, vous voyez le portail que nous avons réalisé. »

**Transition** : « Voici d'abord l'architecture générale. »

---

## Diapo 2 — « Quatre étapes, un pipeline »

**Ce qu'on voit**
- Quatre cartes reliées par des flèches : c'est le **pipeline**, le chemin que suivent les données.

  | Étape | Rôle | Où dans le code |
  |---|---|---|
  | Collecter | télécharger les offres des 3 sites | `scrapers/` |
  | Stocker | ranger dans une base, nettoyer, retirer les doublons | `data/jobs.db` |
  | Classer | attribuer un des 15 domaines à chaque offre | `ml/` |
  | Présenter | afficher sur un site web | `web/` |

- Trois chiffres clés :
  - **4 355** offres collectées au total, archives et offres expirées comprises ;
  - **3 568** offres visibles sur le portail, c'est-à-dire **actives** (pas expirées) et **sans doublon** ;
  - **15** domaines métiers, définis par nous (liste dans `ml/labels.py`).

**À comprendre**
- **Pipeline** : une suite d'étapes où la sortie de l'une est l'entrée de la suivante.
- **SQLite** : une base de données dans un seul fichier, sans serveur à installer.
- Pourquoi 4 355 ≠ 3 568 : on garde en base les offres expirées et les archives, car elles servent à **entraîner** le modèle ; mais on ne les affiche pas.

**À dire (≈ 1 min)**
> « Le projet est une chaîne de quatre étapes, et chaque étape a son dossier dans le code. On collecte les offres avec un programme par site. On les stocke dans une base SQLite, où on nettoie les champs et retire les doublons. Un modèle de machine learning attribue ensuite un domaine à chaque offre. Enfin, un site web affiche le tout et se met à jour chaque heure. Au total, nous avons collecté 4 355 offres, dont 3 568 sont actives et uniques sur le portail. »

**Questions possibles**
- *Pourquoi SQLite et pas MySQL ?* Quelques milliers d'offres et un seul utilisateur qui écrit : SQLite suffit, et n'importe qui peut lancer le projet sans installer de serveur. Pour un vrai déploiement, on passerait à PostgreSQL.

**Transition** : « Commençons par la collecte. »

---

## Diapo 3 — « La collecte sur trois sites »

**Ce qu'on voit**
- **Graphique** : nombre d'offres par site, en rouge les **actives** et en gris les **archivées / expirées**.
  - Tanitjobs : 2 777 actives, 7 expirées → la plus grosse source.
  - Keejob : 862 actives, 29 expirées.
  - Farojob : 5 actives, 675 archives → surtout des **anciennes offres** (le site garde des archives depuis 2017). Une offre Farojob est « active » si elle a moins de 45 jours.
- **Trois points sur la collecte** :
  - **1,5 s entre deux requêtes** : on ne surcharge pas le serveur ; en cas d'erreur réseau ou de serveur saturé (erreurs 429/5xx), on réessaie en attendant de plus en plus longtemps ;
  - **coupe-circuit** : si le site refuse 5 fois de suite (erreur 400/403), on fait une pause de 5 minutes ; après 2 pauses, on s'arrête proprement ;
  - **données JSON-LD** : Tanitjobs et Keejob cachent dans leurs pages un bloc de données structurées au format standard *schema.org JobPosting* (fait pour Google). Pour Farojob, qui n'en a pas, on lit le HTML.
- **Note en bas** : Farojob nous bloque après environ 340 requêtes. LinkedIn et Facebook sont exclus.

**À comprendre**
- **Scraping** : télécharger des pages web et en extraire les informations automatiquement (bibliothèques `requests` + `BeautifulSoup`).
- **Collecte incrémentale** : on ne retélécharge jamais une offre déjà en base, on ne prend que les nouvelles.
- **robots.txt** (n'est plus sur la diapo, mais le code le respecte toujours) : ce fichier, présent sur chaque site, dit ce que les robots ont le droit de visiter ; le scraper le lit avant chaque page. Utile si on vous interroge sur la légalité.
- **Pourquoi JSON-LD est mieux que le HTML** : le HTML change quand le site change de design, alors que JSON-LD suit un format standard et stable.

**À dire (≈ 1 min)**
> « Chaque site a sa propre structure. Tanitjobs et Keejob publient des données structurées au format standard JSON-LD, ce qui est fiable. Pour Farojob, nous lisons directement le HTML. Notre scraping est respectueux : on attend 1,5 seconde entre deux requêtes, et un coupe-circuit arrête tout si le site nous refuse. Justement, Farojob nous bloque après environ 340 requêtes ; ses offres sont surtout des archives, que nous utilisons pour l'entraînement. LinkedIn et Facebook interdisent le scraping dans leurs conditions d'utilisation, donc nous ne l'avons pas fait. »

**Questions possibles**
- *Le scraping, c'est légal ?* On ne collecte que des pages publiques, en respectant robots.txt et sans surcharger les sites. Les e-mails et téléphones des recruteurs sont masqués dans les descriptions. Les sites qui l'interdisent (LinkedIn, Facebook) sont exclus.
- *Comment contourner le blocage de Farojob ?* On ne le contourne pas : on irait plus lentement (10 s entre requêtes, collecte étalée sur plusieurs jours) ou on demanderait l'accord du site.
- *Comment on sait qu'une offre a expiré ?* Elle disparaît de la liste du site, ou sa date limite est dépassée.

**Transition** : « Une fois collectées, il faut nettoyer ces données. »

---

## Diapo 4 — « Des données propres et utiles »

**Ce qu'on voit**
- **Graphique** : salaire **médian** proposé par domaine, en dinars par mois. On prend le milieu de la fourchette (pour « 1 200 – 1 500 DT », on compte 1 350). Seuls les domaines avec au moins 5 offres chiffrées sont affichés.
  - En haut : Réseaux & IT (1 550 TND) et Data & IA (1 500 TND).
  - En bas : Enseignement et Autres (750 TND).
- **28 %** : seule une offre active sur quatre environ indique un salaire.
- **24** : les lieux sont ramenés aux 24 gouvernorats officiels (« Tunis Centre », « TUNIS », « Ariana Ville »… deviennent le bon gouvernorat), plus une catégorie « Autre / étranger ».
- **76** : offres publiées sur deux sites à la fois, détectées et retirées de l'affichage.

**À comprendre**
- **Médiane** plutôt que moyenne : la médiane n'est pas faussée par quelques salaires extrêmes ou mal saisis.
- **Nettoyage du salaire** : des expressions régulières (regex) trouvent les montants, même dans la description. Les valeurs bidon saisies par les recruteurs (999, 9999…) sont ignorées.
- **Doublons entre sites** : on compare les offres du même gouvernorat, publiées à moins de 7 jours d'écart. Les titres doivent se ressembler, et la **similarité de Jaccard** des descriptions doit être d'au moins 0,5. Jaccard = mots en commun ÷ mots au total : 1 si les textes sont identiques, 0 s'ils n'ont aucun mot en commun.
- **Vie privée** : les e-mails et numéros de téléphone sont remplacés par `[email]` / `[tel]`.

**À dire (≈ 1 min)**
> « Pour chaque offre, on garde une vingtaine de champs. Le nettoyage est essentiel : les lieux sont ramenés aux 24 gouvernorats, les salaires sont extraits avec des expressions régulières, et les contacts personnels sont masqués. Une même offre est souvent publiée sur deux sites : on compare les descriptions pour détecter ces doublons, et 76 ont été retirés. Le graphique est déjà un résultat utile pour un chercheur d'emploi : l'informatique et la data proposent les salaires médians les plus élevés, autour de 1 500 dinars. Mais attention, seules 28 % des offres affichent un salaire. »

**Questions possibles**
- *Ces médianes sont-elles fiables ?* Pas toutes. Réseaux & IT ne repose que sur 11 offres chiffrées et Data & IA sur 8, contre 212 pour Commercial. Ce sont des tendances, pas des chiffres précis. **Bon point d'honnêteté à dire si on vous le demande.**
- *Pourquoi les offres qui affichent un salaire sont-elles différentes ?* Les postes qualifiés affichent rarement leur salaire. L'échantillon des 28 % n'est donc pas représentatif de tout le marché.

**Transition** : « Pour classer les offres, nous avons rencontré un vrai problème. »

---

## Diapo 5 — « Le défi : pas de labels »

**Ce qu'on voit**
- À gauche, la **méthode des labels faibles**, en 3 étapes dans l'ordre :
  1. des **règles regex sur le titre** (par exemple, un titre qui contient « comptab » donne Finance) ;
  2. sinon, la **catégorie du site**, traduite vers nos domaines ;
  3. sinon, **pas de label** : l'offre ne sert pas à l'entraînement.
- **4 264 / 4 355** : 98 % des offres reçoivent un label automatique.
- À droite, les **deux jeux annotés à la main** (« gold ») :
  - **Gold dev, 300 offres** : on s'en sert pour corriger les règles et pour choisir le meilleur modèle ;
  - **Gold test, 230 offres** : tirées **après** avoir tout figé, utilisées **une seule fois**, pour le score final.
- **F1 des labels faibles : 0,93 sur dev → 0,82 sur test**. Les règles semblent excellentes sur le jeu qui a servi à les écrire, mais elles le sont moins sur des offres jamais vues.

**À comprendre (diapo la plus importante sur la méthode)**
- **Apprentissage supervisé** : il faut des exemples dont on connaît déjà la réponse (le domaine). Ici, aucune offre n'a de domaine dans *notre* liste de 15.
- **Supervision faible (*weak supervision*)** : on fabrique des labels automatiquement, en grande quantité mais avec des erreurs. Le modèle apprend de ces labels imparfaits.
- **Gold standard** : des labels vérifiés à la main, peu nombreux mais justes. Ils servent à **mesurer** la qualité.
- **Pourquoi deux jeux gold ?** Si on corrige les règles en regardant un jeu, le score sur ce jeu devient trop optimiste. C'est exactement ce qu'on observe : 0,93 sur le dev contre 0,82 sur le test. Le test, jamais utilisé pour décider, donne le vrai niveau. C'est le même principe que garder l'examen secret jusqu'au jour J.
- **L'ordre des règles compte** : la première règle qui correspond gagne. Un « Business Developer » ne doit pas être classé développeur ; la règle du développement logiciel exclut explicitement ce cas.

**À dire (≈ 1 min)**
> « Le vrai défi du projet : pour entraîner un modèle supervisé, il faut des offres dont on connaît déjà le domaine, et nous n'en avions aucune. Nous avons donc utilisé la supervision faible : des règles sur le titre, sinon la catégorie du site. Cela étiquette automatiquement 4 264 offres, mais avec des erreurs. Pour mesurer honnêtement, nous avons constitué deux jeux annotés à la main : le gold dev, 300 offres, et le gold test, 230 offres. Nous verrons dans deux diapos comment chacun est utilisé. Retenez déjà que les règles font 0,93 sur le dev qui a servi à les corriger, mais seulement 0,82 sur le test : c'est pour ça qu'il faut un test séparé. »

Ne détaillez pas ici le rôle de chaque jeu : la diapo 7 le montre visuellement.

**Questions possibles**
- *Qui a annoté les jeux gold ?* Répondez honnêtement : ils ont été préparés avec l'aide d'un assistant IA, et vous devez les avoir relus. **Relisez-les vraiment avant la soutenance** (fichiers `data/gold_dev_labels.csv` et `data/gold_test_labels.csv`).
- *Pourquoi ne pas tout annoter à la main ?* 4 000 offres, c'est des jours de travail. 530 annotations suffisent pour mesurer, et la supervision faible fournit le volume pour entraîner.
- *Pourquoi 230 offres en test ?* On a tiré 14 offres par domaine selon le label automatique, plus 20 offres que les règles n'arrivaient pas à étiqueter : 15 × 14 + 20 = 230. Ainsi, même les petits domaines sont représentés. Le vrai domaine est ensuite décidé à la main, sans regarder le label automatique.

**Transition (changement d'orateur)** : « Abdelaziz va maintenant présenter les modèles. »

---

## Diapo 6 — « Du texte aux modèles »

**Ce qu'on voit**

La diapo se lit en 3 temps : **1** à gauche, **2** à droite, puis le protocole en bas.

- **1. Transformer le texte en nombres (TF-IDF)**, avec un **exemple concret** : l'offre « Développeur Full Stack ».

  | Ce qu'on garde | Exemple | Pourquoi |
  |---|---|---|
  | Mots du titre | « developpeur », « full stack » | les paires de mots ont un sens (« full stack ») |
  | Morceaux de lettres du titre | « dev », « velo »… | « devloppeur » (faute) ou « developer » (anglais) restent proches |
  | Mots de la description | « react », « node js », « api »… | les compétences demandées précisent le métier |

  Le résultat, dans le bandeau rouge : **≈ 79 000 nombres par offre**. Chaque mot reçoit un poids, fort s'il est **fréquent dans l'offre et rare ailleurs**.

  Les accents disparaissent dans les exemples (« developpeur ») car le texte est normalisé avant le calcul : minuscules, sans accents.
- **2. Comparer 6 modèles** : chacun reçoit ces nombres et prédit **1 domaine sur 15**. Le SVM linéaire, en rouge, est celui qu'on a retenu. **CamemBERT** est à part : il lit directement le texte, sans TF-IDF.
- **En bas, évaluer sans tricher**, en mots simples :
  - une offre republiée reste d'un seul côté du découpage entraînement / validation ;
  - le gold test ne sert jamais à apprendre ;
  - F1 macro : chaque domaine compte autant.

**À comprendre**
- **TF-IDF** : chaque offre devient un vecteur de nombres. Un mot pèse lourd s'il est **fréquent dans l'offre** (TF) mais **rare dans l'ensemble** (IDF).
- **Les trois blocs** :
  - **mots du titre, 1 à 2 grammes** : « full stack » ou « service client » ont un sens que les mots seuls n'ont pas ;
  - **morceaux de 2 à 5 caractères** : « developpeur », « developpeuse », « devloppeur » (faute de frappe) et « developer » (anglais) partagent beaucoup de morceaux. Le modèle les rapproche, ce qui le rend robuste aux fautes et au franglais ;
  - **description** : seuls les 3 000 premiers caractères (le début décrit le poste, la fin parle surtout de l'entreprise) ; on ignore les mots trop rares (une seule offre) et trop fréquents (plus de la moitié des offres).
- **Pourquoi séparer titre et description** : un titre fait 5 mots, une description 300. Mélangés, le titre serait noyé. Séparés, chaque bloc pèse autant, et le titre, qui est la meilleure information, compte pour 2 blocs sur 3.
- **Les 6 modèles en une phrase** :

  | Modèle | Idée |
  |---|---|
  | Naive Bayes | probabilité de chaque mot dans chaque domaine |
  | Régression logistique | un score par domaine, transformé en probabilité |
  | **SVM linéaire** | cherche la frontière qui sépare les domaines avec la **plus grande marge** |
  | Random Forest | 500 arbres de décision qui votent |
  | XGBoost | des arbres construits l'un après l'autre, chacun corrigeant les erreurs du précédent |
  | CamemBERT | un modèle BERT pré-entraîné sur du français, ré-entraîné sur notre tâche |

- **Le protocole** :
  - **split par groupes de doublons** : une offre republiée 3 fois est toujours entièrement du côté entraînement ou entièrement du côté validation ; sinon le modèle « reconnaîtrait » le texte et le score serait faussé (**fuite de données**) ;
  - **gold test jamais utilisé pour apprendre** : les offres qui donnent le score final ne servent jamais à l'entraînement. Attention : le gold **dev**, lui, est ajouté à l'entraînement du modèle final (diapo 7). La diapo disait avant « Gold exclu », ce qui prêtait à confusion ; elle est corrigée ;
  - **F1 macro** : la moyenne des F1 de chaque domaine, chacun avec le même poids. Il y a 897 offres en Industrie et 32 en « Autres » : un modèle qui ignorerait les petits domaines aurait une bonne précision globale mais un mauvais F1 macro.

**À dire (≈ 1 min)**
> « Un modèle ne lit pas du texte, il lit des nombres. Première étape : on transforme chaque offre en nombres avec TF-IDF. Prenons l'offre "Développeur Full Stack". On garde les mots du titre, seuls ou par paires comme "full stack" ; des morceaux de lettres comme "dev" ou "velo", pour qu'une faute de frappe ou le mot anglais "developer" restent proches ; et les mots de la description, comme "react" ou "api". Chaque mot reçoit un poids, fort s'il est fréquent dans l'offre et rare ailleurs. Au total, environ 79 000 nombres par offre. Deuxième étape : ces nombres sont donnés à 6 modèles, qui prédisent un des 15 domaines ; CamemBERT, lui, lit directement le texte. Enfin, pour évaluer sans tricher : une annonce republiée n'est jamais coupée en deux, le gold test ne sert jamais à apprendre, et on utilise le F1 macro, où chaque domaine compte autant. »

**Questions possibles**
- *C'est quoi le F1 ?* La moyenne harmonique de la **précision** (parmi les offres classées X, combien le sont vraiment) et du **rappel** (parmi les vraies offres X, combien ont été trouvées).
- *Pourquoi pas Word2Vec ?* TF-IDF est simple, rapide, et très performant avec quelques milliers d'exemples. CamemBERT joue le rôle de la représentation « moderne » dans notre comparaison.

**Transition** : « Avant les résultats, voici dans quel ordre nous avons travaillé. »

---

## Diapo 7 — « Notre démarche, étape par étape » (nouvelle)

C'est la diapo qui explique **comment on a fait le travail**. Si le professeur ne retient qu'une chose sur la méthode, c'est celle-ci.

**Ce qu'on voit**
- En haut, les **trois jeux de données**, chacun avec sa couleur, qu'on retrouve ensuite dans les étapes :

  | Jeu | Taille | Qui l'a étiqueté | Rôle |
  |---|---|---|---|
  | Labels faibles (gris) | 3 372 offres | les règles, automatiquement | apprendre |
  | Gold dev (rouge) | 300 offres | à la main | corriger les règles, choisir le modèle |
  | Gold test (noir) | 230 offres | à la main | **sous clé** jusqu'à la toute fin |

- En dessous, les **trois étapes, dans l'ordre**. Pour chacune : sur quoi le modèle **apprend**, et sur quoi il est **noté**.

  | Étape | Apprend sur | Noté sur | Résultat |
  |---|---|---|---|
  | 1. Comparer 6 modèles | labels faibles seuls | gold dev | SVM 0,852 > NB 0,823 → on garde le SVM |
  | 2. Ré-entraîner le SVM | labels faibles + gold dev (× 3) | aucun : il a vu le dev | le modèle final, celui du site |
  | 3. Mesure finale | rien : le modèle est figé | gold test | **F1 macro 0,811** |

**À comprendre**
- **Avant l'étape 1**, le gold dev a déjà servi à **corriger les règles** : l'exactitude des règles sur le dev est passée de 70 % à 92 %.
- **Étape 1, pourquoi sans le dev ?** Pour pouvoir **noter** les modèles sur le dev. Un modèle qui a vu une offre pendant l'entraînement ne peut pas être noté honnêtement dessus. Les 6 modèles sont comparés dans les mêmes conditions, et le meilleur sur le dev est choisi **automatiquement** par le code.
- **Étape 2, pourquoi ajouter le dev ?** Le choix est fait, le dev n'a plus de rôle de mesure. Ce sont nos seuls labels vérifiés, alors on s'en sert pour apprendre, avec un **poids de 3** (une offre vérifiée compte comme 3 offres automatiques). Gain sur le test : SVM 0,776 → 0,811, CamemBERT 0,695 → 0,796.
- **Étape 3, pourquoi une seule fois ?** Le test n'a servi à **aucune décision**. C'est donc le seul score honnête, celui qu'on annonce.
- **La couleur noire du gold test n'apparaît qu'à l'étape 3** : c'est le message visuel de la diapo.
- **Détail à connaître** : le code calcule aussi les scores sur le test à l'étape 1, pour information (ce sont les barres grises de la diapo suivante). Mais le choix n'utilise que le dev, et la règle de choix était fixée avant.

**À dire (≈ 1 min)**
> « Voici dans quel ordre nous avons travaillé. Nous avons trois jeux de données : les labels faibles, automatiques, pour apprendre ; le gold dev, annoté à la main, pour corriger les règles et choisir le modèle ; et le gold test, annoté à la main, gardé sous clé jusqu'à la fin. Étape 1 : nous entraînons les 6 modèles sur les seuls labels faibles et nous les notons sur le gold dev. Le SVM est le meilleur, nous le gardons. Étape 2 : nous le ré-entraînons en ajoutant les 300 offres du gold dev, nos seuls labels vérifiés ; c'est ce modèle qui classe le site. Étape 3 : nous le notons une seule fois sur le gold test, qui n'a servi à aucune décision. Résultat : 0,811 de F1 macro. »

**Questions possibles**
- *Pourquoi ne pas avoir pris Naive Bayes, qui fait 0,812 sur le test ?* Le choix se fait à l'étape 1, sur le dev, où le SVM était devant (0,852 contre 0,823). Changer d'avis en voyant le test reviendrait à utiliser le test pour décider. De plus, avec 230 offres, la marge d'erreur est d'environ ± 0,05 : les deux sont équivalents.
- *Le score du dev du modèle final ?* On ne le donne pas : le modèle final a appris sur le dev, ce score n'aurait aucun sens.
- *Et CamemBERT ?* Il suit les mêmes étapes, à part : 0,741 sur le dev à l'étape 1, puis 0,796 sur le test après ré-entraînement avec le gold dev.

**Transition** : « Voici maintenant les résultats en détail. »

---

## Diapo 8 — « Le SVM linéaire l'emporte »

**Ce qu'on voit**
- **Graphique** : F1 macro de chaque modèle sur le **gold test** (230 offres jamais vues).
  - Les deux barres du haut sont les modèles **« final »**, entraînés sur les labels faibles **plus** les 300 offres du gold dev, avec un poids 3 (une offre annotée à la main compte comme 3 offres automatiques).
  - Les autres sont entraînés sur les labels faibles seulement.
  - « Règles (référence) », en gris clair, est le score des règles elles-mêmes : c'est le point de comparaison.
- **0,811** : F1 macro du SVM final ; **81,7 %** des offres sont bien classées (188 sur 230).
- **0,695 → 0,796** : CamemBERT gagne 0,10 point quand on lui ajoute 300 labels humains.
- **Note en petit** : « final » = étape 2 de la diapo 7 (labels faibles + gold dev) ; les autres barres = étape 1 (labels faibles seuls). Naive Bayes fait jeu égal sur le test.
- **Attention, piège** : le 0,812 de Naive Bayes et le 0,811 du SVM final ne sont pas entraînés sur les mêmes données. À données égales (étape 1), Naive Bayes fait mieux que le SVM sur le test (0,812 contre 0,776). Si on vous le fait remarquer, reconnaissez-le franchement et donnez la réponse de la diapo 7 : le choix s'est fait sur le dev.

**À comprendre**
- **Le modèle bat les règles qui l'ont entraîné** (0,811 contre 0,768). C'est possible parce que :
  - les règles ne lisent que le titre, alors que le modèle lit aussi la description ;
  - le modèle généralise : quand une règle rate une offre, les offres similaires bien étiquetées « tirent » le modèle vers la bonne réponse ;
  - le modèle final a aussi vu 300 labels humains.
- **Pourquoi les modèles linéaires gagnent** : avec 79 000 variables presque toutes à zéro et seulement ≈ 3 400 exemples, une frontière linéaire suffit et sur-apprend peu. Les arbres (Random Forest, XGBoost) coupent sur une variable à la fois et apprennent le bruit des labels faibles.
- **Pourquoi CamemBERT ne gagne pas** :
  - il imite les erreurs des labels faibles ;
  - il y a peu de données pour un modèle de 110 millions de paramètres ;
  - l'entraînement s'est fait sur CPU seulement : 3 passages sur les données, textes coupés à 256 tokens, environ 1 h 30 par entraînement.
  - **La leçon** : la qualité des labels compte plus que la puissance du modèle.
- **Naive Bayes à 0,812** : on a choisi le modèle sur le dev, où le SVM était nettement devant (0,852 contre 0,823). Changer de choix après avoir vu le test serait de la triche. L'écart de 0,001 est négligeable devant la marge d'erreur (± 0,05 avec 230 offres).

**À dire (≈ 1 min)**
> « Voici les scores sur le gold test. En rouge, notre SVM final, celui de l'étape 2 : 0,811 de F1 macro, soit 81,7 % des offres bien classées. Il fait mieux que les règles qui ont produit ses propres labels, car il lit aussi la description. Les modèles linéaires dominent ; les arbres sur-apprennent le bruit des labels. CamemBERT passe de 0,695 à 0,796 quand on lui ajoute les 300 labels humains : la qualité des labels compte plus que le modèle. Naive Bayes fait jeu égal sur le test, mais, comme on l'a vu, le choix s'est fait sur le dev. »

**Questions possibles**
- *Pourquoi ne pas avoir pris Naive Bayes, alors ?* Voir ci-dessus : le choix se fait sur le dev. Choisir d'après le test, c'est utiliser le test pour décider, et le score ne serait plus honnête.
- *Le SVM donne-t-il une probabilité ?* Non. Pour afficher un « score de confiance » sur le site, on transforme ses scores avec un **softmax**.

**Transition** : « Regardons où le modèle se trompe. »

---

## Diapo 9 — « Ce que disent les erreurs »

**Ce qu'on voit**
- **Graphique** : F1 du SVM final **par domaine**. En rouge, les trois domaines sous 0,70.
  - Les meilleurs : Enseignement (1,00) et Hôtellerie (0,96), dont le vocabulaire est très typé (« enseignant », « serveur », « réceptionniste »).
  - Les plus faibles : Commercial (0,68), Service client (0,67), Data & IA (0,50).
- **Confusions fréquentes**, lues dans la matrice de confusion :
  - **BTP → Industrie (5 erreurs)** : un ingénieur génie civil dans une usine, un technicien CVC (chauffage, ventilation, climatisation) ;
  - **Commercial ↔ Marketing (3)** : « chargé de développement commercial et marketing digital » ;
  - **Data & IA → Développement (3)** : « développeur IA », « ingénieur machine learning ».

**À comprendre**
- **Matrice de confusion** : un tableau « vrai domaine × domaine prédit ». La diagonale contient les bonnes réponses, le reste les erreurs. Fichier `results/confusion_tfidf.png`.
- **Pourquoi Data & IA est le plus faible** : c'est le plus petit domaine (8 offres en test), donc chaque erreur pèse lourd sur son F1. Et son vocabulaire (« python », « développeur ») est partagé avec le développement logiciel.
- **Une erreur n'est pas toujours une erreur** : beaucoup d'offres appartiennent vraiment à deux domaines.

**À dire (≈ 1 min)**
> « Par domaine, les métiers au vocabulaire typé sont presque parfaits, comme l'enseignement ou l'hôtellerie. Les erreurs se concentrent sur des frontières vraiment ambiguës : un ingénieur génie civil dans une usine, c'est du BTP ou de l'industrie ? Un développeur IA, c'est de la data ou du développement ? Même un humain hésiterait. Data & IA est aussi le plus petit domaine, avec 8 offres en test, donc chaque erreur pèse lourd. Une amélioration serait de proposer les deux domaines les plus probables. »

**Questions possibles**
- *Comment améliorer Data & IA ?* Annoter plus d'offres Data & IA, ajouter des règles (« machine learning », « data scientist »), ou proposer deux domaines pour les offres ambiguës.

**Transition** : « Tout cela alimente le portail que voici. »

---

## Diapo 10 — « Un portail quasi temps réel »

**Ce qu'on voit**
- **Capture** de la page d'accueil, filtrée sur « Data & IA » (43 offres). On y voit :
  - la barre de recherche ;
  - les filtres à gauche, avec le nombre d'offres à côté de chaque valeur ;
  - le tri ;
  - pour chaque offre, une pastille colorée qui indique son **domaine prédit**.
- **Les 4 étapes de la mise à jour automatique** :
  1. **collecte incrémentale toutes les 60 min** : on ne télécharge que les nouvelles offres ;
  2. les offres expirées sont désactivées et les doublons retirés ;
  3. les nouvelles offres sont classées par le SVM ;
  4. la page du navigateur interroge `/api/etat` toutes les 60 secondes ; si de nouvelles offres sont arrivées, un **bandeau** propose de recharger.

**À comprendre**
- **FastAPI** : un framework Python pour créer des sites et des API. **Jinja2** : le moteur qui remplit les pages HTML.
- **API JSON** : les mêmes données sont disponibles pour d'autres programmes (`/api/offres`, `/api/stats`…). Il y a aussi `POST /api/classer`, qui classe n'importe quel texte.
- **Polling** : le navigateur redemande régulièrement au serveur s'il y a du nouveau. C'est simple et suffisant ici ; l'alternative serait WebSocket.
- **Le site ne bloque pas pendant la mise à jour** : le pipeline tourne dans un **thread** séparé, et le site garde les offres en mémoire, qu'il recharge seulement quand la base a changé.
- **Autres pages** : fiche détaillée d'une offre (avec score de confiance), **tableau de bord** (statistiques et scores des modèles), page **À propos** (avec un formulaire pour tester le classifieur).

**À dire (≈ 1 min)**
> « Le portail est un site FastAPI. On peut chercher par mot-clé, filtrer par domaine, gouvernorat, contrat, site ou date. Chaque offre affiche son domaine prédit avec un score de confiance. Un tableau de bord donne les statistiques du marché, et une API JSON expose les mêmes données. Pour le temps réel : toutes les heures, un pipeline télécharge seulement les nouvelles offres, retire celles qui ont expiré et les doublons, et classe les nouvelles. Côté navigateur, la page vérifie chaque minute s'il y a du nouveau et affiche un bandeau. »

**Conclusion orale, toujours sur la diapo 10 (≈ 30 s)**

Il n'y a plus de diapo de conclusion : il faut donc **annoncer clairement la fin**, sinon le public ne sait pas que la présentation est terminée.
> « Pour conclure : nous avons construit une chaîne complète, de la collecte des offres sur trois sites jusqu'à un portail mis à jour automatiquement, avec un classifieur qui atteint un F1 macro de 0,811 sur des offres jamais vues. Les principales pistes d'amélioration sont d'annoter davantage d'offres et de combiner le SVM avec CamemBERT. Merci pour votre attention ; nous pouvons vous montrer le portail en direct et répondre à vos questions. »

**Démo (pendant les questions, si le professeur le souhaite, ≈ 1 min)**

Les 10 diapos font déjà ≈ 10 minutes : gardez la démo pour après, au moment des questions. Lancez le site **avant** la soutenance (`python -X utf8 -m web`, puis http://localhost:8000), puis :
1. filtrer sur « Data & IA » ;
2. ouvrir une fiche offre et montrer le domaine et son score ;
3. ouvrir le tableau de bord ;
4. sur la page À propos, taper un titre inventé (« Ingénieur QHSE », « Chargé de recrutement ») et montrer le domaine prédit.

---

## Après la présentation : les questions

Les limites et perspectives ne sont plus sur une diapo, mais le professeur les demandera probablement. Voici les réponses prêtes.

**« Quelles sont les limites de votre travail ? »**
- Les jeux annotés à la main ont été préparés avec l'aide d'un assistant IA : ils doivent être relus par un humain.
- Farojob bloque le scraping au-delà d'environ 340 requêtes : il n'a que 5 offres actives.
- Avec 230 offres de test, le score a une **marge d'environ ± 0,05** : le vrai F1 est probablement entre 0,76 et 0,86. Il faudrait 500 offres ou plus pour un chiffre plus précis.
- Certaines offres relèvent vraiment de deux domaines (BTP et industrie, commercial et marketing).

**« Comment amélioreriez-vous le projet ? »**
- **Combiner le SVM et CamemBERT** : ils se trompent sur des domaines différents. CamemBERT est meilleur en finance (1,00 contre 0,88) et en service client ; le SVM est meilleur sur « Autres » (0,90 contre 0,48) et en réseaux & IT.
- **Entraîner CamemBERT sur GPU** : plus longtemps et sur des textes plus longs.
- **Apprentissage actif** : annoter en priorité les offres où les deux modèles ne sont pas d'accord, là où une annotation apporte le plus.
- **Proposer deux domaines** pour les offres ambiguës.

**Conseils pour les questions**
- Si vous ne savez pas : « Bonne question, nous ne l'avons pas mesuré, mais on pourrait le vérifier en… ». C'est mieux que d'inventer.
- Les chiffres à connaître par cœur :
  - **4 355** offres collectées, **3 568** visibles ;
  - **15** domaines ;
  - **0,811** de F1 macro et **81,7 %** de bonnes réponses ;
  - **300 / 230** offres annotées (dev / test) ;
  - **≈ 79 000** variables TF-IDF.
- Ayez le site **déjà lancé** avant la soutenance, pour ne pas perdre de temps.
