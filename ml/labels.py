"""Domaines métier et construction des labels faibles (weak supervision).

Les offres scrapées n'ont pas de label dans NOS classes. On en fabrique
automatiquement, en deux niveaux de confiance :

1. Règles sur le TITRE du poste (précises) : « développeur », « data scientist »,
   « comptable », « téléconseiller »… C'est le signal le plus fiable : le titre
   dit directement le métier.
2. À défaut, CATÉGORIES DU SITE (Keejob « Métiers », Tanitjobs
   « occupationalCategory », Farojob « job-category ») converties vers nos
   domaines puis votées. Moins fiable : ces catégories sont larges
   (« Informatique / Multimédia ») ou multiples et bruitées.

Une offre sans signal, ou dont le vote est trop partagé, reste SANS label :
elle n'est pas utilisée pour l'entraînement, mais le modèle la classera ensuite.
La qualité de ces labels est mesurée sur un jeu de test annoté à la main
(voir ml/gold.py).
"""

from __future__ import annotations

import re
from collections import Counter

from scrapers.common import normalize

# --------------------------------------------------------------------------- #
# Les 15 domaines
# --------------------------------------------------------------------------- #
DOMAINS = {
    "dev_logiciel": "Développement Web & Logiciel",
    "data_ia": "Data & IA",
    "infra_it": "Réseaux, Systèmes & Support IT",
    "finance_compta": "Finance, Comptabilité & Banque",
    "commercial": "Commercial & Vente",
    "marketing_com": "Marketing & Communication",
    "service_client": "Service Client & Call Center",
    "rh_admin": "RH, Administration & Juridique",
    "industrie": "Industrie, Ingénierie & Maintenance",
    "btp_archi": "BTP, Architecture & Immobilier",
    "logistique": "Logistique, Achats & Transport",
    "sante": "Santé & Pharmacie",
    "hotellerie": "Hôtellerie, Restauration & Tourisme",
    "enseignement": "Enseignement & Formation",
    "autres": "Autres métiers (sécurité, nettoyage, services)",
}

# --------------------------------------------------------------------------- #
# Niveau 1 : règles sur le titre (appliquées sur le titre normalisé :
# minuscules, sans accents ni ponctuation). L'ORDRE COMPTE : la première règle
# qui correspond gagne, donc les plus spécifiques sont en premier.
# --------------------------------------------------------------------------- #
_TITLE_RULES_RAW: list[tuple[str, str]] = [
    # Métiers hors des grands domaines : sans ambiguïté, en premier
    ("autres", r"nettoyage|agent d entretien|femme de menage|technicien(ne)? de surface|gardien|vigile"
               r"|agent de (securite|surveillance|gardiennage)|security (guard|officer)|telesurveillance"
               r"|jardinier|coiffeu|estheticien|manucure|baby ?sitter|nounou|aide menager|collecte de fonds"),
    # « Formateur en marketing digital » est un métier de l'enseignement
    ("enseignement", r"enseignant|professeu|formateu|formatrice|instituteu|educat|tuteur|\btutor\b|coach scolaire"
                     r"|charge(e)? de formation|animateur pedagogique|puericult|surveillant|jardin d enfants"
                     r"|assistant(e)? maternel|\basem\b|creche"),
    # Data & IA avant le développement (« ingénieur IA », « data engineer »)
    ("data_ia", r"\bdata\b|machine learning|deep learning|\bia\b|\bai\b|intelligence artificielle"
                r"|\bbi\b|business intelligence|power ?bi|data ?scien|\bnlp\b|\bllm|vision par ordinateur"
                r"|statisticien|big data|(analyste|ingenieur|science|scientifique) (de |des )?donnees|\bsas\b"),
    ("infra_it", r"(administrat\w*|ingenieur|technicien|architecte|responsable|admin) (des )?(systemes?|reseaux?)\b"
                 r"(?! (de distribution|commercia|de vente|d agences?))|systemes? (et|&) reseaux|reseaux? (et|&) (systemes?|telecom)"
                 r"|devops|cloud|cyber|securite (informatique|des systemes)|helpdesk|help desk|service desk"
                 r"|support (it|informatique|technique informatique|n[123])|technicien (informatique|support)"
                 r"|administrateur (base|bd)|sysadmin|\bsoc\b|(ingenieur|technicien|charge d etudes)\w* (en )?telecom"
                 r"|integrateur systemes?|linux|infrastructures? (it|informatique|cloud|systeme)|parc informatique"
                 r"|\bit\b|fibre optique|fttx|\bftth\b|informaticien"),
    ("dev_logiciel", r"developpeu(?!r d affaires)|(?<!business )developer|\bdev\b|full ?stack|front ?end|back ?end"
                     r"|programmeu|logiciel|software|mobile (android|ios|flutter)|flutter|\breact\b|angular|\bphp\b"
                     r"|\bjava\b|javascript|python|dot ?net|asp ?net|odoo|\bqa\b|testeu|\bsap\b|\berp\b"
                     r"|ui ?ux|ux ?ui|integrateur web|wordpress|scrum master|product owner|webmaster|workday"),
    ("service_client", r"tele ?conseil|tele ?acteur|tele ?operat|tele ?vend|tele ?prospect|tele ?commerc|televente"
                       r"|centre d appel|call center|service client|relation client|conseiller (a la )?(client|clientele)"
                       r"|chat ?(operat|agent)|kundenservice|kundenberat|customer (service|support|care|success)"
                       r"|charge(e)? de clientele|chef de plateau|plateau manager|superviseur (call|plateau)"
                       r"|reception d appel|hotline|charge(e)? d assistance|back office|agent de recouvrement"
                       r"|support usagers|support client|charge(e)? de (confirmation|reclamation)|apres vente|\bsav\b"),
    ("marketing_com", r"marketing|community manager|social media|reseaux sociaux|\bcommunication|\bcontent\b"
                      r"|createu\w* de contenu|redacteu|copywrit|graphiste|graphic design|designer graphique"
                      r"|infographiste|motion design|monteu(r|se) video|video|\bseo\b|\bsea\b|media buyer|\bbrand"
                      r"|publicit|evenementiel|chef de produit|photographe|journalist|relations presse"
                      r"|creative|creati(f|ve)|editorial|prepresse|\bpao\b"),
    # Commercial avant Finance : « Commercial(e) terrain en microfinance » est un commercial
    ("commercial", r"commercia|vente|vendeu|business develop|developpeur d affaires|account manager|key account"
                   r"|gestionnaire (de )?comptes?|charge(e)? d affaires|prospect|representant|caissier|caissiere"
                   r"|\bcaisse\b|administrat(eur|ion) des ventes|\badv\b|merchandis|showroom|negociat|\bsales\b"
                   r"|chef de rayon|chef de secteur|grande distribution|e ?commerce|\bshop\b|boutique"
                   r"|point de vente|comptoir"),
    ("finance_compta", r"compta|comptable|audit|auditeur|financ|tresor|controle(ur)? de gestion|fiscal"
                       r"|banque|bancaire|credit|assurances?(?! qualite)|actuair|\bdaf\b|\bcfo\b|controller"
                       r"|commissaire aux comptes|\brisk|risques? (de credit|financ|operationnel)|recouvrement"
                       r"|reporting financier|investissement|relationship manager"),
    ("rh_admin", r"ressources humaines|\brh\b|\bhr\b|charge(e)? (de |du )?recrutement|responsable (du )?recrutement"
                 r"|recruteu|talent|chasseur de tete|consultant(e)? en recrutement|\bpaie\b"
                 r"|assistant(e)? de direction|assistant(e)? administrati|secretaire|secretariat|office manager"
                 r"|juriste|juridique|avocat|contentieux|administration du personnel|charge(e)? administrati"
                 r"|agent administratif|standardiste|receptionniste(?! (hotel|de nuit))|archiv"
                 r"|gestionnaire administrati|hotesse d accueil|immatriculation"),
    ("sante", r"medecin|infirmi|pharmacien|pharmacie|sage femme|\bkine|dentist|dentaire|aide soignant"
              r"|laboratoire d analyse|analyses medicales|biologiste medical|delegue(e)?s? medica|visiteu(r|se)s? medica"
              r"|delegue(e)?s? pharmaceutique|medical representative|paramedical|radiolog|opticien|orthophon"
              r"|psycholog|veterinaire|nutrition|dietet|clinique|\bsante\b(?! (et|&) securite)|soins|ambulanc"
              r"|pediatr|medical"),
    ("hotellerie", r"hotel|cuisinier|cuisine|chef de partie|commis|patissi|boulang|serveu|barman|barista"
                   r"|restaura|agent de voyage|agence de voyage|billett|tourism|animat\w* (touristique|club)"
                   r"|gouvernant|femme de chambre|plongeu|pizzaiolo|traiteur|steward|hotesse de l air|reservation"
                   r"|travel"),
    ("btp_archi", r"genie civil|chantier|conducteur de travaux|architect|metreu|topograph|batiment"
                  r"|immobili|promoteur|maconn|carreleu|plombi|peintre en batiment|charpent|\bvrd\b|beton"
                  r"|dessinateur|projeteu|\bcvc\b|fluides|construction (de |des )?(batiment|piscine|route)"
                  r"|travaux publics"),
    ("logistique", r"logisti|supply chain|achat|approvision|magasini|cariste|gestionnaire de stock|stock"
                   r"|transit|douan|transport|chauffeur|livreu|coursier|manutention|import ?export|buyer|purchas"
                   r"|acheteu|sourcing|planificat|ordonnanc|expedition|entrepot|dispatch|depot|facilities"),
    ("industrie", r"ingenieur|technicien|maintenance|production|qualite|electri|electron|mecani|automat"
                  r"|methodes|process|industri|usine|operat(eur|rice)|soudeu|tourneu|fraiseu|cnc|injection"
                  r"|textile|couture|chimist|laborantin|hse|qhse|hygien|haccp|securite|energie|froid"
                  r"|climatisation|frigorist|cablage|cableu|monteu(r|se)|chef d atelier|responsable de site"
                  r"|plant manager|lean|ouvrier|agent de maintenance|polyvalent de production|conducteur (de )?(machine|ligne)"
                  r"|regleu|environnement|\b5 ?s\b|confection|agronom|construction metallique|design(er)? produit"
                  r"|tableautier|travaux neufs"),
]
TITLE_RULES = [(dom, re.compile(pat)) for dom, pat in _TITLE_RULES_RAW]

# --------------------------------------------------------------------------- #
# Niveau 2 : catégories des sites -> domaines (clés normalisées).
# "IT" = informatique sans précision : départagée par la description.
# None = catégorie trop vague, ignorée dans le vote.
# --------------------------------------------------------------------------- #
_CATEGORY_MAP_RAW: dict[str, str | None] = {
    # Keejob – catégories larges
    "Commercial / Vente / Distribution": "commercial", "Comptabilité / Gestion Finance / Audit": "finance_compta",
    "Achats / Logistique": "logistique", "Call Center / Télévente": "service_client",
    "Administration / Secrétariat": "rh_admin", "Marketing / Publicité / Communication": "marketing_com",
    "Ingénieur / Industrie / Production": "industrie", "Banque / Assurances / Finance Marché": "finance_compta",
    "Technicien / Industrie / Production": "industrie", "Maintenance / Qualité": "industrie",
    "Automobile / Moteurs / Engins Mécaniques": "industrie", "Santé / Paramédical / Optique": "sante",
    "Tourisme / Hôtellerie / Restauration / Loisirs": "hotellerie", "Électronique / Électricité / Énergie": "industrie",
    "Direction / Management / Stratégie": None, "Informatique / Multimédia": "IT",
    "Agricuture / Agro-Alimentaire / Environnement": "industrie", "Bâtiment Travaux Public Btp": "btp_archi",
    "Chimie / Biologie / Physique": "industrie", "Architecture / Immobilier": "btp_archi",
    "Ressources Humaines / Social": "rh_admin", "Textile / Cuir": "industrie",
    "Transport / Livraison / Manutention": "logistique", "Cosmétique / Parfumerie / Luxe": "commercial",
    "Enseignement / Formation": "enseignement", "Consultant / Étude / Conseil": None,
    "Artisanat / Métiers De L'Art": None, "Droit / Fiscalité / Juridique": "rh_admin",
    "Export / Transit": "logistique", "Télécoms / Réseaux": "infra_it",
    # Tanitjobs
    "Industrie": "industrie", "Commerce": "commercial", "Administration": "rh_admin", "Informatique": "IT",
    "Vente": "commercial", "Comptabilité": "finance_compta", "Centres d'appels": "service_client",
    "Ingenierie": "industrie", "Marketing": "marketing_com", "Finance": "finance_compta", "Gestion": None,
    "Mécanique": "industrie", "Construction": "btp_archi", "Agroalimentaire": "industrie",
    "Transport": "logistique", "Sante": "sante", "Automobile": "industrie", "Digital Marketing": "marketing_com",
    "Hôtellerie et Tourisme": "hotellerie", "Services a la clientele": "service_client",
    "Developpement des affaires": "commercial", "Enseignement": "enseignement", "Design": "marketing_com",
    "Electricité": "industrie", "Pharmaceutiques": "sante", "Consulting": None, "Distribution": "commercial",
    "Electronique": "industrie", "Constrution métallique": "industrie", "Commerce de détail": "commercial",
    "Installation-Entretien-Reparation": "industrie", "Achat - Approvisionnement": "logistique",
    "Formation": "enseignement", "Ressources humaines": "rh_admin", "Immobilier": "btp_archi",
    "Textile": "industrie", "Télécommunications": "infra_it", "Technologie de l'information": "IT",
    "Controle Qualite": "industrie", "Restauration": "hotellerie", "Bureau d'études": "btp_archi",
    "Agriculture": "industrie", "Mécatronique": "industrie", "Juridique": "rh_admin", "Assurances": "finance_compta",
    "Architecture d’intérieur": "btp_archi", "Supply chain": "logistique", "Chimie": "industrie",
    "Stratégie-Planification": None, "Automatisme": "industrie", "Stage": None, "Environnement": "industrie",
    "Esthétique": "sante", "Biotechnologie": "industrie", "Banque": "finance_compta",
    "Media-Journalisme": "marketing_com", "Recherche et Analyse de données": "data_ia", "Sécurité": None,
    "Audit Interne": "finance_compta", "Documentation": "rh_admin", "Sport et Fitness": None, "Science": None,
    "Pétrolière": "industrie", "Domotique": "industrie", "Education Physique": "enseignement", "Maison": None,
    "Services veterinaires": "sante", "Recherche": None, "Aide Humanitaire et Protection Civile": None,
}
CATEGORY_MAP = {normalize(k): v for k, v in _CATEGORY_MAP_RAW.items()}

# Mots-clés de catégorie (Keejob a ~120 « métiers » précis, Farojob ~80
# catégories) : si une catégorie n'est pas dans la table, on lui applique
# les règles de titre.

_IT_HINTS = [
    ("data_ia", re.compile(r"machine learning|deep learning|data scien|power ?bi|intelligence artificielle"
                           r"|\bnlp\b|tensorflow|pytorch|big data|\betl\b|data engineer|analyse de donnees")),
    ("infra_it", re.compile(r"reseau|cisco|active directory|windows server|helpdesk|support|\bitil\b"
                            r"|cybers|firewall|virtualisation|vmware|parc informatique|ticketing")),
    ("dev_logiciel", re.compile(r"developp|javascript|react|angular|php|laravel|symfony|java\b|spring"
                                r"|python|django|node|api|git\b|html|css|flutter|\.net|odoo")),
]


def split_categories(metiers: str | None) -> list[str]:
    if not metiers:
        return []
    return [c.strip() for c in re.split(r"\s*(?:\||,)\s*", metiers) if c.strip()]


_RECRUIT_PREFIX = re.compile(r"^(avis de )?recrutement( (d un|d une|de|des|du))?\s+")


# Marques d'écriture inclusive isolées par la normalisation :
# « Chargé(e) » -> « charge e », « Conseiller(ère) » -> « conseiller ere », « (H/F) » -> « h f ».
_GENDER_TOKENS = re.compile(r"\b(e|ee|es|se|re|ere|ice|rice|trice|ne|euse|eur|h|f|hf|x)\b")


def clean_title_for_rules(titre: str | None) -> str:
    t = normalize(titre)
    t = _GENDER_TOKENS.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return _RECRUIT_PREFIX.sub("", t)  # « Recrutement d'un comptable » -> « comptable »


# Tanitjobs écrit « Métier (H/F) – détails du poste, secteur, outils… » : les
# détails trompent les règles (« – BTP » = brevet de technicien, « – IA »,
# « – télécom »…). On cherche d'abord dans la partie avant le tiret.
_TITLE_SPLIT = re.compile(r"\s+[–—-]\s+|\s*[|:]\s+|\s*\(h ?/ ?f\)\s*", re.IGNORECASE)


def _apply_rules(text: str) -> str | None:
    for dom, rx in TITLE_RULES:
        if rx.search(text):
            return dom
    return None


def title_rule(titre: str | None) -> str | None:
    if not titre:
        return None
    main = _TITLE_SPLIT.split(titre, maxsplit=1)[0]
    return _apply_rules(clean_title_for_rules(main)) or _apply_rules(clean_title_for_rules(titre))


def _category_domain(cat: str) -> str | None:
    key = normalize(cat)
    if key in CATEGORY_MAP:
        return CATEGORY_MAP[key]
    return title_rule(cat)  # catégorie précise (« Comptable », « Magasinier »…)


def _resolve_it(description: str | None) -> str | None:
    """Catégorie « Informatique » sans précision : on regarde la description."""
    text = normalize(description)
    scores = {dom: len(rx.findall(text)) for dom, rx in _IT_HINTS}
    best = max(scores, key=scores.get)
    ranked = sorted(scores.values(), reverse=True)
    if ranked[0] >= 2 and ranked[0] >= 2 * ranked[1]:
        return best
    return None


def weak_label(titre: str | None, metiers: str | None, description: str | None) -> tuple[str | None, str]:
    """Renvoie (domaine, origine) où origine vaut 'titre', 'categorie' ou 'aucun'."""
    dom = title_rule(titre)
    if dom:
        return dom, "titre"
    votes = Counter()
    for i, cat in enumerate(split_categories(metiers)):
        d = _category_domain(cat)
        if d == "IT":
            d = _resolve_it(description)
        if d:
            votes[d] += 1.0 + (0.5 if i == 0 else 0.0)  # la 1re catégorie compte un peu plus
    if not votes:
        return None, "aucun"
    (best, n_best), *rest = votes.most_common()
    if rest and rest[0][1] >= n_best:  # égalité : trop incertain
        return None, "aucun"
    return best, "categorie"
