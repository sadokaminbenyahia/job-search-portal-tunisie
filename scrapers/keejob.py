"""Scraper Keejob (https://www.keejob.com).

Stratégie :
1. Liste des offres actives : fichier https://www.keejob.com/llms-full.txt
   (une ligne par offre). Si ce fichier n'est plus disponible, on parcourt
   la liste HTML paginée /offres-emploi/?page=N.
2. Détail de chaque offre : page HTML de l'offre.
   - données structurées JSON-LD (schema.org JobPosting) : titre, entreprise,
     dates, lieu, description ;
   - blocs « libellé / valeur » de la page : contrat, expérience, études,
     salaire, langues… ;
   - secteur de l'entreprise et catégories « métiers » (labels faibles pour le ML).
3. Stockage dans data/jobs.db (SQLite). Les offres déjà en base sont sautées,
   sauf avec --refresh. Les offres disparues du site passent à actif = 0.

Utilisation :
    python -m scrapers.keejob --limit 20     # test sur 20 offres
    python -m scrapers.keejob                # toutes les nouvelles offres
    python -m scrapers.keejob --refresh      # re-télécharge tout
"""

from __future__ import annotations

import argparse
import json
import logging
import re

from bs4 import BeautifulSoup

from .common import (
    PoliteClient,
    clean_text,
    connect,
    dedup_hash,
    html_to_text,
    known_ids,
    mark_inactive,
    parse_salary,
    parse_salary_in_description,
    setup_logging,
    upsert_offer,
)

SOURCE = "keejob"
BASE = "https://www.keejob.com"
LIST_FILE = f"{BASE}/llms-full.txt"
LIST_PAGE = f"{BASE}/offres-emploi/?page={{page}}"

log = logging.getLogger("scrapers.keejob")

# Lien vers une offre : /offres-emploi/<id>/<slug>/  (ou .md dans llms-full.txt)
OFFER_URL_RE = re.compile(r"/offres-emploi/(\d+)/([^/?#\s)]+?)(?:\.md|/)")

# Libellés de la page d'offre -> colonnes de la base
FIELD_LABELS = {
    "Type de contrat": "type_contrat",
    "Lieu de travail": "lieu",
    "Mode de travail": "mode_travail",
    "Expérience requise": "experience",
    "Niveau d'études": "niveau_etude",
    "Salaire proposé": "salaire_texte",
    "Disponibilité": "disponibilite",
    "Langues": "langues",
}


# --------------------------------------------------------------------------- #
# Liste des offres
# --------------------------------------------------------------------------- #
def _offer_url(offer_id: str, slug: str) -> str:
    return f"{BASE}/offres-emploi/{offer_id}/{slug}/"


def list_offers(client: PoliteClient) -> dict[str, str]:
    """Renvoie {id_offre: url_html} pour toutes les offres actives."""
    r = client.get(LIST_FILE)
    if r is not None:
        offers = {}
        for line in r.text.splitlines():
            if not line.startswith("- ["):
                continue
            m = OFFER_URL_RE.search(line)
            if m:
                offers[m.group(1)] = _offer_url(m.group(1), m.group(2))
        if offers:
            log.info("%d offres actives trouvées dans llms-full.txt", len(offers))
            return offers
    log.warning("llms-full.txt indisponible, parcours de la liste paginée")
    return list_offers_paginated(client)


def list_offers_paginated(client: PoliteClient, max_pages: int = 200) -> dict[str, str]:
    offers: dict[str, str] = {}
    for page in range(1, max_pages + 1):
        r = client.get(LIST_PAGE.format(page=page))
        if r is None:
            break
        found = {m.group(1): _offer_url(m.group(1), m.group(2))
                 for m in OFFER_URL_RE.finditer(r.text)}
        new = {k: v for k, v in found.items() if k not in offers}
        if not new:
            break
        offers.update(new)
        log.info("Page %d : %d offres (total %d)", page, len(new), len(offers))
    return offers


# --------------------------------------------------------------------------- #
# Page d'une offre
# --------------------------------------------------------------------------- #
def _job_posting(soup: BeautifulSoup) -> dict:
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return {}


def _labelled_fields(soup: BeautifulSoup) -> dict[str, str]:
    """Blocs <h3>Libellé</h3><p ou div>Valeur</...> du résumé de l'offre."""
    fields: dict[str, str] = {}
    for h3 in soup.find_all("h3"):
        column = FIELD_LABELS.get(h3.get_text(strip=True))
        if not column or column in fields:
            continue
        value = h3.find_next_sibling()
        if value is not None:
            # Chaque étiquette (CDI, CDD…) est séparée par une virgule ;
            # les espaces multiples d'un même texte sont réduits.
            parts = [" ".join(s.split()) for s in value.stripped_strings]
            fields[column] = ", ".join(p for p in parts if p) or None
    return fields


def _sector(soup: BeautifulSoup) -> str | None:
    label = soup.find("span", string=lambda s: s and s.strip() == "Secteur:")
    if label is None:
        return None
    text = label.parent.get_text(" ", strip=True)
    return clean_text(text.replace("Secteur:", "", 1))


def _metiers(soup: BeautifulSoup) -> str | None:
    seen: list[str] = []
    for a in soup.select('a[href^="/offres-emploi/metiers/"]'):
        if not re.fullmatch(r"/offres-emploi/metiers/[^/]+/", a["href"]):
            continue  # liens « métier dans une ville »
        name = a.get_text(strip=True)
        if name and name not in seen:
            seen.append(name)
    return " | ".join(seen) or None


def parse_offer(html: str, url: str, offer_id: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    jp = _job_posting(soup)
    fields = _labelled_fields(soup)

    address = (jp.get("jobLocation") or {}).get("address") or {}
    if isinstance(jp.get("jobLocation"), list) and jp["jobLocation"]:
        address = jp["jobLocation"][0].get("address") or {}

    titre = clean_text(jp.get("title"))
    if not titre and soup.h1:
        titre = clean_text(soup.h1.get_text(" "))
    entreprise = clean_text((jp.get("hiringOrganization") or {}).get("name"))
    description = html_to_text(jp.get("description"))
    gouvernorat = clean_text(address.get("addressRegion"))

    # Salaire : champ dédié, sinon recherche d'un montant dans la description.
    salaire_texte = fields.get("salaire_texte")
    if salaire_texte and "non communiqu" in salaire_texte.lower():
        salaire_texte = None
    smin, smax, speriode = parse_salary(salaire_texte)
    if smin is None and smax is None:
        smin, smax, speriode = parse_salary_in_description(description)

    return {
        "id": f"{SOURCE}:{offer_id}",
        "source": SOURCE,
        "source_id": offer_id,
        "url": jp.get("url") or url,
        "titre": titre,
        "entreprise": entreprise,
        "secteur_entreprise": _sector(soup),
        "metiers": _metiers(soup),
        "lieu": fields.get("lieu"),
        "ville": clean_text(address.get("addressLocality")),
        "gouvernorat": gouvernorat,
        "type_contrat": fields.get("type_contrat"),
        "mode_travail": fields.get("mode_travail"),
        "experience": fields.get("experience"),
        "niveau_etude": fields.get("niveau_etude"),
        "langues": fields.get("langues"),
        "disponibilite": fields.get("disponibilite"),
        "salaire_texte": salaire_texte,
        "salaire_min": smin,
        "salaire_max": smax,
        "salaire_periode": speriode,
        "date_publication": (jp.get("datePosted") or "")[:10] or None,
        "date_expiration": (jp.get("validThrough") or "")[:10] or None,
        "description": description,
        "dedup_hash": dedup_hash(titre, entreprise, gouvernorat),
        "actif": 1,
    }


# --------------------------------------------------------------------------- #
# Programme principal
# --------------------------------------------------------------------------- #
def run(limit: int | None = None, refresh: bool = False, delay: float = 1.5) -> dict:
    client = PoliteClient(delay=delay)
    conn = connect()

    offers = list_offers(client)
    if not offers:
        log.error("Aucune offre trouvée : la structure du site a peut-être changé.")
        return {"listees": 0, "ajoutees": 0, "erreurs": 0, "desactivees": 0}

    already = set() if refresh else known_ids(conn, SOURCE)
    todo = {k: v for k, v in offers.items() if k not in already}
    todo_items = list(todo.items())[:limit] if limit else list(todo.items())
    log.info("%d nouvelles offres (%d déjà en base)", len(todo), len(offers) - len(todo))
    if limit:
        log.info("--limit : seulement %d offres téléchargées", len(todo_items))

    added = errors = 0
    for i, (offer_id, url) in enumerate(todo_items, 1):
        r = client.get(url)
        if r is None:
            errors += 1
            continue
        try:
            offer = parse_offer(r.text, url, offer_id)
        except Exception:  # une page bizarre ne doit pas arrêter tout le scraping
            log.exception("Échec d'extraction : %s", url)
            errors += 1
            continue
        upsert_offer(conn, offer)
        conn.commit()  # après chaque offre : rien n'est perdu si le programme s'arrête
        added += 1
        if i % 20 == 0:
            log.info("%d/%d offres traitées", i, len(todo_items))
    conn.commit()

    # Désactivation seulement si on a la liste complète des offres en ligne.
    gone = mark_inactive(conn, SOURCE, set(offers)) if not limit else 0
    conn.commit()
    conn.close()

    stats = {"listees": len(offers), "ajoutees": added, "erreurs": errors, "desactivees": gone}
    log.info("Terminé : %s", stats)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Scraper des offres Keejob")
    parser.add_argument("--limit", type=int, help="nombre maximum d'offres à télécharger")
    parser.add_argument("--refresh", action="store_true",
                        help="re-télécharger aussi les offres déjà en base")
    parser.add_argument("--delay", type=float, default=1.5,
                        help="pause minimale entre deux requêtes, en secondes")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    setup_logging(args.verbose)
    run(limit=args.limit, refresh=args.refresh, delay=args.delay)


if __name__ == "__main__":
    main()
