"""Lance le site :  python -m web [--port 8000] [--update-every MINUTES]"""

from __future__ import annotations

import argparse
import logging
import threading
import time


def _updater(minutes: float) -> None:
    from pipeline import update, SCRAPERS
    log = logging.getLogger("pipeline")
    while True:
        try:
            update(list(SCRAPERS))
        except Exception:
            log.exception("mise à jour échouée")
        time.sleep(minutes * 60)


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser(description="Portail emploi Tunisie")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--update-every", type=float, default=0,
                    help="minutes entre deux mises à jour automatiques (0 = jamais)")
    args = ap.parse_args()
    if args.update_every > 0:
        from scrapers.common import setup_logging
        setup_logging()
        threading.Thread(target=_updater, args=(args.update_every,), daemon=True).start()
    uvicorn.run("web.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
