"""Mise à jour du portail : scraping incrémental -> doublons -> classification.

    python pipeline.py                    # une mise à jour complète
    python pipeline.py --loop             # toutes les heures, sans fin (Ctrl+C pour arrêter)
    python pipeline.py --loop --interval 30   # toutes les 30 minutes
    python pipeline.py --sources keejob tanitjobs

Chaque passage ne télécharge que les NOUVELLES offres (les identifiants déjà
en base sont sautés), désactive les offres retirées des sites, puis classe les
nouvelles offres avec le modèle ML. Le site web lit la même base : il affiche
donc les nouvelles offres dès la fin du passage, sans redémarrage.
Chaque passage est journalisé dans la table mises_a_jour (affichée sur le site).
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import date, datetime, timedelta

from scrapers import farojob, keejob, tanitjobs
from scrapers.common import connect, setup_logging
from scrapers.dedup import apply_cross_duplicates

log = logging.getLogger("pipeline")

RUNS_TABLE = """
CREATE TABLE IF NOT EXISTS mises_a_jour (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    debut     TEXT,
    fin       TEXT,
    statut    TEXT,      -- ok / erreur
    details   TEXT       -- JSON : statistiques par étape
);
"""


def _farojob_incremental(delay: float) -> dict:
    since = (date.today() - timedelta(days=farojob.ACTIVE_DAYS)).isoformat()
    stats = farojob.run(since=since, max_offers=300, delay=delay)
    # les offres Farojob vieillissent : au-delà de ACTIVE_DAYS elles quittent le portail
    conn = connect()
    n = conn.execute("UPDATE offres SET actif = 0 WHERE source = 'farojob' AND actif = 1 "
                     "AND date_publication < ?", (since,)).rowcount
    conn.commit()
    conn.close()
    stats["desactivees"] = n
    return stats


SCRAPERS = {
    "keejob": lambda delay: keejob.run(delay=delay),
    "tanitjobs": lambda delay: tanitjobs.run(delay=delay),
    "farojob": _farojob_incremental,
}


def update(sources: list[str], delay: float = 1.5) -> dict:
    conn = connect()
    conn.executescript(RUNS_TABLE)
    start = datetime.now().isoformat(timespec="seconds")
    run_id = conn.execute("INSERT INTO mises_a_jour (debut, statut) VALUES (?, 'en cours')", (start,)).lastrowid
    conn.commit()
    conn.close()

    details: dict = {}
    status = "ok"
    for name in sources:
        try:
            log.info("== %s", name)
            details[name] = SCRAPERS[name](delay)
        except Exception as exc:  # un site en panne ne doit pas bloquer les autres
            log.exception("échec du scraper %s", name)
            details[name] = {"erreur": str(exc)}
            status = "erreur"
    try:
        conn = connect()
        # offres encore listées par le site mais dont la date limite est passée
        details["expirees_par_date"] = conn.execute(
            "UPDATE offres SET actif = 0 WHERE actif = 1 AND date_expiration IS NOT NULL "
            "AND substr(date_expiration, 1, 10) < date('now', 'localtime')").rowcount
        conn.commit()
        details["doublons_entre_sites"] = apply_cross_duplicates(conn)
        conn.close()
        from ml.predict import classify_db
        details["offres_classees"] = classify_db()
    except Exception as exc:
        log.exception("échec dédoublonnage / classification")
        details["post_traitement"] = {"erreur": str(exc)}
        status = "erreur"

    conn = connect()
    conn.execute("UPDATE mises_a_jour SET fin = ?, statut = ?, details = ? WHERE id = ?",
                 (datetime.now().isoformat(timespec="seconds"), status,
                  json.dumps(details, ensure_ascii=False), run_id))
    conn.commit()
    conn.close()
    log.info("Mise à jour terminée (%s) : %s", status, details)
    return details


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--loop", action="store_true", help="recommencer indéfiniment")
    ap.add_argument("--interval", type=float, default=60, help="minutes entre deux passages (avec --loop)")
    ap.add_argument("--sources", nargs="+", choices=list(SCRAPERS), default=list(SCRAPERS))
    ap.add_argument("--delay", type=float, default=1.5, help="secondes entre deux requêtes")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    setup_logging(args.verbose)

    while True:
        t0 = time.time()
        update(args.sources, args.delay)
        if not args.loop:
            break
        wait = max(60.0, args.interval * 60 - (time.time() - t0))
        log.info("Prochain passage dans %.0f min", wait / 60)
        time.sleep(wait)


if __name__ == "__main__":
    main()
