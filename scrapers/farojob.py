"""Scraper Farojob (https://www.farojob.net).

Farojob publie peu d'offres nouvelles (une dizaine par mois) mais garde des
archives depuis 2017 (~11 700 offres). On s'en sert surtout comme données
d'entraînement supplémentaires pour le classifieur : chaque offre a une
catégorie métier (« Génie électrique », « Commerce »…).

Stratégie :
1. Liste : sitemaps noo_job-sitemap*.xml (URL + date de modification). On
   garde les offres modifiées depuis --since (par défaut 2022-01-01), des plus
   récentes aux plus anciennes.
2. Détail : pas de JSON-LD. L'en-tête <header class="noo-page-heading"> donne
   entreprise, type (secteur privé, public, stage…), catégorie et lieu ; la
   description est dans [itemprop=description]. Le reste de la page contient
   des offres similaires, qu'on ignore.
3. Une offre est « active » si elle a moins de 45 jours ; les autres sont des
   archives (actif = 0), visibles pour l'entraînement mais pas sur le portail.

Utilisation :
    python -m scrapers.farojob --limit 20
    python -m scrapers.farojob --max 2500            # 2500 offres les plus récentes
    python -m scrapers.farojob --since 2024-01-01
"""

from __future__ import annotations

import argparse
import logging
import re
from datetime import date, datetime, timedelta

from bs4 import BeautifulSoup

from .common import (
    PoliteClient,
    clean_text,
    connect,
    dedup_hash,
    guess_gouvernorat,
    html_to_text,
    known_ids,
    parse_salary_in_description,
    setup_logging,
    upsert_offer,
)

SOURCE = "farojob"
BASE = "https://www.farojob.net"
SITEMAP_INDEX = f"{BASE}/sitemap_index.xml"
ACTIVE_DAYS = 45

log = logging.getLogger("scrapers.farojob")

JOB_URL_RE = re.compile(r"https://www\.farojob\.net/jobs/([^/<]+)/")
FR_MONTHS = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5,
    "juin": 6, "juillet": 7, "août": 8, "aout": 8, "septembre": 9,
    "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
}


# --------------------------------------------------------------------------- #
# Liste des offres
# --------------------------------------------------------------------------- #
def list_offers(client: PoliteClient, since: str) -> list[tuple[str, str, str]]:
    """Renvoie [(slug, url, lastmod)] des offres modifiées depuis `since`,
    des plus récentes aux plus anciennes."""
    r = client.get(SITEMAP_INDEX, must_contain="</sitemapindex>")
    if r is None:
        log.error("Index des sitemaps indisponible")
        return []
    sitemaps = re.findall(r"<loc>(https://www\.farojob\.net/noo_job-sitemap\d*\.xml)</loc>", r.text)
    # Les sitemaps les plus récents sont les derniers : on les lit à l'envers et
    # on s'arrête dès qu'un sitemap entier est plus ancien que `since`.
    sitemaps.sort(key=lambda u: int(re.search(r"sitemap(\d*)\.xml", u).group(1) or 1), reverse=True)
    offers: dict[str, tuple[str, str]] = {}
    for sm in sitemaps:
        r = client.get(sm, must_contain="</urlset>")
        if r is None:
            continue
        items = re.findall(r"<loc>(https://www\.farojob\.net/jobs/[^<]+)</loc>\s*<lastmod>([^<]+)</lastmod>", r.text)
        recent = [(u, lm) for u, lm in items if lm[:10] >= since]
        for url, lastmod in recent:
            m = JOB_URL_RE.match(url)
            if m:
                offers[m.group(1)] = (url, lastmod[:10])
        log.info("%s : %d offres, %d depuis %s", sm.rsplit("/", 1)[-1], len(items), len(recent), since)
        if items and not recent and max(lm for _, lm in items)[:10] < since:
            break
    result = [(slug, url, lm) for slug, (url, lm) in offers.items()]
    result.sort(key=lambda t: t[2], reverse=True)
    return result


# --------------------------------------------------------------------------- #
# Page d'une offre
# --------------------------------------------------------------------------- #
def _parse_date(soup: BeautifulSoup) -> str | None:
    t = soup.select_one("header.noo-page-heading time.entry-date") or soup.select_one("time.entry-date")
    if t is None:
        return None
    if t.get("datetime"):
        return t["datetime"][:10]
    m = re.match(r"(\d{1,2})\s+(\w+)\s+(\d{4})", t.get_text(strip=True).lower())
    if m and m.group(2) in FR_MONTHS:
        return date(int(m.group(3)), FR_MONTHS[m.group(2)], int(m.group(1))).isoformat()
    return None


def _clean_title(title: str | None, company: str | None) -> str | None:
    """« STGI recrute Electricien » -> « Electricien »."""
    if not title:
        return None
    m = re.match(r"^(.{0,80}?)\brecrut(?:e|ent)\b\s*(?::|-)?\s*(?:un|une|des|d'|plusieurs)?\s*(.+)$",
                 title, re.IGNORECASE)
    if m and len(m.group(2)) > 3:
        title = m.group(2)
    return clean_text(title[:1].upper() + title[1:])


def parse_offer(html: str, url: str, slug: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    header = soup.select_one("header.noo-page-heading")
    if header is None or soup.h1 is None:
        raise ValueError("en-tête d'offre introuvable")

    def texts(selector: str) -> list[str]:
        return [a.get_text(" ", strip=True) for a in header.select(selector) if a.get_text(strip=True)]

    raw_title = soup.h1.get_text(" ", strip=True)
    companies = texts(".job-company a")
    entreprise = clean_text(companies[0]) if companies else None
    categories = texts(".job-category a")
    types = texts(".job-type a")
    locations = texts(".job-location a")

    # Lieu : en-tête, sinon la ligne « Pays / Ville › Tunisie, Bizerte » du corps.
    lieu = locations[0] if locations else None
    if not lieu:
        m = re.search(r"Pays\s*/\s*Ville\s*›\s*([^\n]+)", soup.get_text("\n"))
        lieu = clean_text(m.group(1)) if m else None

    desc_node = soup.select_one("[itemprop=description]") or soup.select_one(".job-desc")
    description = html_to_text(desc_node) if desc_node else None
    titre = _clean_title(raw_title, entreprise)
    gouvernorat = guess_gouvernorat(lieu, raw_title)
    date_pub = _parse_date(soup)
    smin, smax, speriode = parse_salary_in_description(description)

    actif = 0
    if date_pub:
        actif = int(datetime.fromisoformat(date_pub).date() >= date.today() - timedelta(days=ACTIVE_DAYS))

    contrat = ", ".join(t for t in types if t.lower() == "stage" or t.lower() == "freelance") or None
    return {
        "id": f"{SOURCE}:{slug}",
        "source": SOURCE,
        "source_id": slug,
        "url": url,
        "titre": titre,
        "entreprise": entreprise,
        "secteur_entreprise": ", ".join(types) or None,  # privé / public / étranger…
        "metiers": " | ".join(dict.fromkeys(categories)) or None,
        "mots_cles": None,
        "lieu": lieu,
        "ville": None,
        "gouvernorat": gouvernorat,
        "type_contrat": contrat,
        "mode_travail": None,
        "experience": None,
        "niveau_etude": None,
        "langues": None,
        "disponibilite": None,
        "salaire_texte": None,
        "salaire_min": smin,
        "salaire_max": smax,
        "salaire_periode": speriode,
        "date_publication": date_pub,
        "date_expiration": None,
        "description": description,
        "dedup_hash": dedup_hash(titre, entreprise, gouvernorat),
        "actif": actif,
    }


# --------------------------------------------------------------------------- #
# Programme principal
# --------------------------------------------------------------------------- #
def run(limit: int | None = None, since: str = "2022-01-01", max_offers: int | None = 2500,
        refresh: bool = False, delay: float = 1.5) -> dict:
    client = PoliteClient(delay=delay)
    conn = connect()
    offers = list_offers(client, since)
    if max_offers:
        offers = offers[:max_offers]
    already = set() if refresh else known_ids(conn, SOURCE)
    todo = [o for o in offers if o[0] not in already]
    log.info("%d offres retenues, %d nouvelles", len(offers), len(todo))
    if limit:
        todo = todo[:limit]

    added = errors = 0
    for i, (slug, url, _) in enumerate(todo, 1):
        r = client.get(url, must_contain="</html>")
        if r is None:
            errors += 1
            continue
        try:
            offer = parse_offer(r.text, url, slug)
        except Exception as exc:
            log.warning("Échec d'extraction (%s) : %s", exc, url)
            errors += 1
            continue
        upsert_offer(conn, offer)
        conn.commit()
        added += 1
        if i % 20 == 0:
            log.info("%d/%d offres traitées", i, len(todo))
    conn.close()
    stats = {"retenues": len(offers), "ajoutees": added, "erreurs": errors}
    log.info("Terminé : %s", stats)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Scraper des offres Farojob (archives)")
    parser.add_argument("--limit", type=int, help="nombre maximum d'offres à télécharger")
    parser.add_argument("--since", default="2022-01-01", help="date de modification minimale")
    parser.add_argument("--max", type=int, default=2500, help="nombre maximum d'offres retenues")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--delay", type=float, default=1.5)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    setup_logging(args.verbose)
    run(limit=args.limit, since=args.since, max_offers=args.max,
        refresh=args.refresh, delay=args.delay)


if __name__ == "__main__":
    main()
