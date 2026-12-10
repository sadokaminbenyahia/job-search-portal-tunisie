"""Opérations de maintenance sur la base.

    python -m scrapers.maintenance salaires       # recalcule les salaires de toutes les offres
    python -m scrapers.maintenance gouvernorats   # uniformise les noms de gouvernorats

Utile après une amélioration de l'analyse des salaires (common.parse_salary) :
on recalcule à partir du texte déjà en base, sans re-télécharger les pages.
"""

from __future__ import annotations

import sys

from .common import canonical_gouvernorat, compute_salary, connect


def recompute_salaries() -> tuple[int, int]:
    conn = connect()
    rows = conn.execute("SELECT id, salaire_texte, description, salaire_min, salaire_max FROM offres").fetchall()
    changed = 0
    for oid, texte, desc, old_min, old_max in rows:
        smin, smax, per = compute_salary(texte, desc)
        if (smin, smax) != (old_min, old_max):
            changed += 1
        conn.execute("UPDATE offres SET salaire_min=?, salaire_max=?, salaire_periode=? WHERE id=?",
                     (smin, smax, per, oid))
    conn.commit()
    conn.close()
    return len(rows), changed


def normalize_gouvernorats() -> int:
    conn = connect()
    rows = conn.execute("SELECT id, gouvernorat, ville, lieu FROM offres").fetchall()
    changed = 0
    for oid, gouv, ville, lieu in rows:
        new = canonical_gouvernorat(gouv, ville, lieu)
        if new != gouv:
            changed += 1
            conn.execute("UPDATE offres SET gouvernorat = ? WHERE id = ?", (new, oid))
    conn.commit()
    conn.close()
    return changed


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "salaires":
        total, changed = recompute_salaries()
        print(f"{total} offres, {changed} salaires modifiés")
    elif cmd == "gouvernorats":
        print(f"{normalize_gouvernorats()} gouvernorats corrigés")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
