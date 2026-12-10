"""Scraper Tanitjobs (https://www.tanitjobs.com).

Stratégie :
1. Liste des offres actives : le sitemap https://www.tanitjobs.com/sitemap.xml
   (toutes les offres en ligne, environ 30 jours), complété par la première
   page de /jobs/ car le sitemap peut avoir un jour de retard.
2. Détail de chaque offre : page HTML de l'offre.
   - JSON-LD (schema.org JobPosting) : titre, entreprise, dates, lieu,
     catégorie métier (occupationalCategory = label faible pour le ML) ;
   - blocs <dl><dt>Libellé</dt><dd>Valeur</dd></dl> : contrat, expérience,
     études, rémunération, langues ;
   - description complète (celle du JSON-LD est tronquée) et mots-clés.
3. Stockage dans data/jobs.db, comme pour Keejob.

Utilisation :
    python -m scrapers.tanitjobs --limit 20
    python -m scrapers.tanitjobs
    python -m scrapers.tanitjobs --refresh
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
    remember_skipped,
    upsert_offer,
)

SOURCE = "tanitjobs"
BASE = "https://www.tanitjobs.com"
SITEMAP = f"{BASE}/sitemap.xml"
LIST_PAGE = f"{BASE}/jobs/?page={{page}}"

log = logging.getLogger("scrapers.tanitjobs")

OFFER_URL_RE = re.compile(r"https://www\.tanitjobs\.com/job/(\d+)/[^\"'<>\s]*")

# Libellés des blocs <dt> -> colonnes de la base
FIELD_LABELS = {
    "Type d'emploi désiré": "type_contrat",
    "Experience": "experience",
    "Expérience": "experience",
    "Niveau d'étude": "niveau_etude",
    "Rémunération proposée": "salaire_texte",
    "Langue": "langues",
}

# Sections de la description à conserver (la 3e est la date d'expiration)
DESCRIPTION_TITLES = ("Description de l'emploi", "Exigences de l'emploi")


# --------------------------------------------------------------------------- #
# Liste des offres
# --------------------------------------------------------------------------- #
def list_offers(client: PoliteClient, extra_pages: int = 1) -> dict[str, str]:
    """Renvoie {id_offre: url} pour toutes les offres actives."""
    offers: dict[str, str] = {}

    r = client.get(SITEMAP, must_contain="</urlset>")
    if r is not None:
        for m in re.finditer(r"<loc>(https://www\.tanitjobs\.com/job/(\d+)/[^<]*)</loc>", r.text):
            offers[m.group(2)] = m.group(1)
        log.info("%d offres dans le sitemap", len(offers))
    else:
        log.warning("Sitemap indisponible")

    # Offres les plus récentes, pas encore dans le sitemap.
    for page in range(1, extra_pages + 1):
        r = client.get(LIST_PAGE.format(page=page), must_contain="</html>")
        if r is None:
            break
        new = 0
        for m in OFFER_URL_RE.finditer(r.text):
            if m.group(1) not in offers:
                offers[m.group(1)] = m.group(0)
                new += 1
        log.info("Page %d de /jobs/ : %d offres absentes du sitemap", page, new)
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
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return {}


def _labelled_fields(soup: BeautifulSoup) -> dict[str, str]:
    fields: dict[str, str] = {}
    for dl in soup.select(".infos_job_details dl"):
        dt, dd = dl.find("dt"), dl.find("dd")
        if not dt or not dd:
            continue
        label = dt.get_text(" ", strip=True).rstrip(" :")
        column = FIELD_LABELS.get(label)
        if column and column not in fields:
            # « Français,   Arabe » -> « Français, Arabe »
            fields[column] = re.sub(r"\s*,\s*", ", ", " ".join(dd.get_text(" ").split())) or None
    return fields


def _description(soup: BeautifulSoup) -> str | None:
    parts = []
    for h3 in soup.select(".detail-offre h3.details-body__title"):
        title = h3.get_text(strip=True)
        content = h3.find_next_sibling("div", class_="details-body__content")
        if title in DESCRIPTION_TITLES and content is not None:
            text = html_to_text(content)
            if text:
                parts.append(text)
    return "\n\n".join(parts) or None


def _keywords(soup: BeautifulSoup, entreprise: str | None) -> str | None:
    box = soup.select_one(".detail-offre .bootstrap-tagsinput")
    if box is None:
        return None
    words = []
    for w in box.stripped_strings:
        w = " ".join(w.split())
        # On retire le libellé, le nom de l'entreprise et « emploi <ville> ».
        if w.startswith("Mots clés") or w == entreprise or w.lower().startswith("emploi "):
            continue
        if w not in words:
            words.append(w)
    return " | ".join(words) or None


def _clean_title(title: str | None) -> str | None:
    """« Plant HR Manager (H/F) | Tunis » -> « Plant HR Manager (H/F) »."""
    if not title:
        return None
    return clean_text(re.sub(r"\s*\|\s*[^|]*$", "", title)) or clean_text(title)


class ExpiredOffer(Exception):
    """L'offre est encore listée mais n'est plus active sur le site."""


def parse_offer(html: str, url: str, offer_id: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    jp = _job_posting(soup)
    if not jp:
        # Texte décodé : la source contient « Offre expir&eacute;e ».
        if "Offre expirée" in soup.get_text(" "):
            raise ExpiredOffer(url)
        raise ValueError("pas de JSON-LD JobPosting dans la page")
    fields = _labelled_fields(soup)
    address = (jp.get("jobLocation") or {}).get("address") or {}

    raw_title = jp.get("title") or (soup.h1.get_text(" ", strip=True) if soup.h1 else None)
    titre = _clean_title(raw_title)
    entreprise = clean_text((jp.get("hiringOrganization") or {}).get("name"))
    ville = clean_text(address.get("addressLocality"))
    gouvernorat = clean_text(address.get("addressRegion"))
    description = _description(soup) or clean_text(jp.get("description"))

    salaire_texte = fields.get("salaire_texte")
    if salaire_texte and salaire_texte.lower() in ("confidentiel", "non communiqué", "a négocier"):
        salaire_texte = None
    smin, smax, speriode = parse_salary(salaire_texte)
    if smin is None and smax is None:
        smin, smax, speriode = parse_salary_in_description(description)

    if ville and gouvernorat and ville != gouvernorat:
        lieu = f"{ville}, {gouvernorat}"
    else:
        lieu = ville or gouvernorat
    teletravail = "télétravail" in " ".join(filter(None, [raw_title, ville, description[:300] if description else ""])).lower()

    return {
        "id": f"{SOURCE}:{offer_id}",
        "source": SOURCE,
        "source_id": offer_id,
        "url": jp.get("url") or url,
        "titre": titre,
        "entreprise": entreprise,
        "secteur_entreprise": None,  # non affiché par Tanitjobs
        "metiers": clean_text(jp.get("occupationalCategory")),
        "mots_cles": _keywords(soup, entreprise),
        "lieu": lieu,
        "ville": ville,
        "gouvernorat": gouvernorat,
        "type_contrat": fields.get("type_contrat"),
        "mode_travail": "Télétravail" if teletravail else None,
        "experience": fields.get("experience"),
        "niveau_etude": fields.get("niveau_etude"),
        "langues": fields.get("langues"),
        "disponibilite": None,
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
    todo = [(k, v) for k, v in offers.items() if k not in already]
    # Les plus récentes d'abord (identifiants les plus grands).
    todo.sort(key=lambda kv: int(kv[0]), reverse=True)
    log.info("%d nouvelles offres (%d déjà en base)", len(todo), len(offers) - len(todo))
    if limit:
        todo = todo[:limit]
        log.info("--limit : seulement %d offres téléchargées", len(todo))

    added = errors = expired = 0
    for i, (offer_id, url) in enumerate(todo, 1):
        r = client.get(url, must_contain="</html>")
        if r is None:
            if client.last_status in (404, 410):  # offre retirée : inutile de réessayer
                remember_skipped(conn, SOURCE, offer_id, f"HTTP {client.last_status}")
                conn.commit()
                expired += 1
            else:
                errors += 1
            continue
        try:
            offer = parse_offer(r.text, url, offer_id)
        except ExpiredOffer:
            remember_skipped(conn, SOURCE, offer_id, "expirée")
            conn.commit()
            expired += 1
            continue
        except Exception as exc:
            log.warning("Échec d'extraction (%s) : %s", exc, url)
            errors += 1
            continue
        upsert_offer(conn, offer)
        conn.commit()  # après chaque offre : rien n'est perdu si le programme s'arrête
        added += 1
        if i % 20 == 0:
            log.info("%d/%d offres traitées", i, len(todo))
    conn.commit()

    gone = mark_inactive(conn, SOURCE, set(offers)) if not limit else 0
    conn.commit()
    conn.close()

    stats = {"listees": len(offers), "ajoutees": added, "expirees": expired,
             "erreurs": errors, "desactivees": gone}
    log.info("Terminé : %s", stats)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Scraper des offres Tanitjobs")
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
