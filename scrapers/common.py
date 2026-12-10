"""Outils partagés par tous les scrapers : client HTTP poli, base SQLite, nettoyage."""

from __future__ import annotations

import hashlib
import logging
import random
import re
import sqlite3
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup, Tag

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "jobs.db"

USER_AGENT = (
    "Mozilla/5.0 (compatible; JobPortalTN/1.0; projet etudiant machine learning)"
)

log = logging.getLogger("scrapers")


# --------------------------------------------------------------------------- #
# Client HTTP
# --------------------------------------------------------------------------- #
class BlockedError(RuntimeError):
    """Le site refuse nos requêtes en série : on arrête au lieu d'insister."""


class PoliteClient:
    """Session requests qui respecte robots.txt, attend entre deux requêtes
    et réessaie en cas d'erreur temporaire (429, 5xx, coupure réseau).

    Si le site renvoie des refus (400/403) en série, c'est qu'il limite notre
    débit : après REFUSALS_BEFORE_PAUSE refus d'affilée on fait une pause de
    PAUSE_SECONDS, et après MAX_PAUSES pauses inutiles on abandonne (BlockedError)."""

    REFUSALS_BEFORE_PAUSE = 5
    PAUSE_SECONDS = 300
    MAX_PAUSES = 2

    def __init__(self, delay: float = 1.5, max_retries: int = 3, timeout: int = 30):
        self.delay = delay
        self.max_retries = max_retries
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {"User-Agent": USER_AGENT, "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"}
        )
        self._robots: dict[str, RobotFileParser] = {}
        self._last_request = 0.0
        self._refusals = 0
        self._pauses = 0
        self.last_status: int | None = None  # code HTTP de la dernière réponse

    def allowed(self, url: str) -> bool:
        parts = urlparse(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            rp = RobotFileParser()
            try:
                r = self.session.get(f"{base}/robots.txt", timeout=self.timeout)
                rp.parse(r.text.splitlines() if r.ok else [])
            except requests.RequestException:
                rp.parse([])
            self._robots[base] = rp
        return self._robots[base].can_fetch(USER_AGENT, url)

    def _wait(self) -> None:
        pause = self.delay + random.uniform(0, self.delay / 2)
        elapsed = time.monotonic() - self._last_request
        if elapsed < pause:
            time.sleep(pause - elapsed)
        self._last_request = time.monotonic()

    def get(self, url: str, must_contain: str | None = None) -> requests.Response | None:
        """Télécharge une page. Avec must_contain (ex. "</html>"), une réponse
        qui ne contient pas ce texte est considérée comme coupée et réessayée."""
        if not self.allowed(url):
            log.warning("Interdit par robots.txt : %s", url)
            return None
        for attempt in range(1, self.max_retries + 1):
            self._wait()
            try:
                r = self.session.get(url, timeout=self.timeout)
                self.last_status = r.status_code
            except requests.RequestException as exc:
                self.last_status = None
                log.warning("Erreur réseau (%s/%s) %s : %s", attempt, self.max_retries, url, exc)
                time.sleep(5 * attempt)
                continue
            if r.status_code in (400, 403):
                self._refusals += 1
                if self._refusals >= self.REFUSALS_BEFORE_PAUSE:
                    if self._pauses >= self.MAX_PAUSES:
                        raise BlockedError(f"{self._refusals} refus d'affilée de {urlparse(url).netloc}")
                    self._pauses += 1
                    log.warning("%d refus d'affilée : pause de %d s", self._refusals, self.PAUSE_SECONDS)
                    time.sleep(self.PAUSE_SECONDS)
                    self._refusals = 0
                    continue
            else:
                self._refusals = 0
            if r.status_code == 200:
                self._pauses = 0
                r.encoding = "utf-8"
                if must_contain and must_contain not in r.text:
                    log.warning("Réponse incomplète (%s/%s) %s", attempt, self.max_retries, url)
                    time.sleep(5 * attempt)
                    continue
                return r
            if r.status_code in (429, 500, 502, 503, 504):
                log.warning("HTTP %s (%s/%s) %s", r.status_code, attempt, self.max_retries, url)
                time.sleep(10 * attempt)
                continue
            log.warning("HTTP %s, abandon : %s", r.status_code, url)
            return None
        return None


# --------------------------------------------------------------------------- #
# Nettoyage de texte
# --------------------------------------------------------------------------- #
def clean_text(text: str | None) -> str | None:
    if text is None:
        return None
    text = text.replace("\xa0", " ").replace("​", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()
    return text or None


BLOCK_TAGS = ["p", "div", "li", "ul", "ol", "tr", "h1", "h2", "h3", "h4", "h5", "h6"]


def html_to_text(html: "str | Tag | None") -> str | None:
    """HTML -> texte : retour à la ligne après chaque bloc (paragraphe, puce…),
    mais pas autour des balises en ligne (<strong>, <em>…).
    Accepte une chaîne HTML ou un élément BeautifulSoup (modifié sur place)."""
    if html is None or (isinstance(html, str) and not html.strip()):
        return None
    root = BeautifulSoup(html, "html.parser") if isinstance(html, str) else html
    for br in root.find_all("br"):
        br.replace_with("\n")
    for li in root.find_all("li"):
        li.insert(0, "- ")
    for tag in root.find_all(BLOCK_TAGS):
        tag.append("\n")
    text = clean_text(root.get_text())
    # <li><p>texte</p></li> donne « -\ntexte » : on recolle la puce.
    return re.sub(r"(?m)^-\n+", "- ", text) if text else None


_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Numéros tunisiens : 8 chiffres (éventuellement groupés), avec ou sans +216.
# Les tirets sont exclus pour ne pas masquer les dates (2026-12-08).
# Un montant suivi d'une devise (« 20 000 000 DT ») n'est pas un téléphone.
_PHONE_RE = re.compile(
    r"(?:(?:\+|00)216[\s.]?)?(?<![\d-])[2-9]\d(?:[\s.]?\d){6}(?![\d-])"
    r"(?!\s*(?:(?:dt|tnd|dinars?|d\.t|eur|euros?)\b|€|\$))",
    re.IGNORECASE,
)


def mask_contacts(text: str | None) -> str | None:
    """Remplace e-mails et numéros de téléphone par [email] / [tel]."""
    if not text:
        return text
    text = _EMAIL_RE.sub("[email]", text)
    return _PHONE_RE.sub("[tel]", text)


def normalize(text: str | None) -> str:
    """Minuscules, sans accents ni ponctuation : sert à comparer des offres."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9]+", " ", text.lower())
    return text.strip()


GOUVERNORATS = [
    "Tunis", "Ariana", "Ben Arous", "La Manouba", "Nabeul", "Zaghouan", "Bizerte",
    "Béja", "Jendouba", "Le Kef", "Siliana", "Sousse", "Monastir", "Mahdia", "Sfax",
    "Kairouan", "Kasserine", "Sidi Bouzid", "Gabès", "Médenine", "Tataouine",
    "Gafsa", "Tozeur", "Kébili",
]
# Variantes d'écriture et grandes villes rattachées à leur gouvernorat
_GOUV_ALIASES = {
    "manouba": "La Manouba", "mannouba": "La Manouba", "kef": "Le Kef",
    "beja": "Béja", "gabes": "Gabès", "medenine": "Médenine", "kebili": "Kébili",
    "djerba": "Médenine", "zarzis": "Médenine", "hammamet": "Nabeul",
    "la marsa": "Tunis", "lac": "Tunis", "carthage": "Tunis", "menzah": "Tunis",
    "charguia": "Ariana", "ennasr": "Ariana", "megrine": "Ben Arous",
    "rades": "Ben Arous", "ezzahra": "Ben Arous", "mourouj": "Ben Arous",
    "enfidha": "Sousse", "msaken": "Sousse", "tabarka": "Jendouba",
    "menzel bourguiba": "Bizerte", "mateur": "Bizerte", "grombalia": "Nabeul",
    "bir mcherga": "Zaghouan", "el jem": "Mahdia", "ksar hellal": "Monastir",
}


def guess_gouvernorat(*texts: str | None) -> str | None:
    """Devine le gouvernorat à partir d'un lieu libre (« Menzel Bourguiba,
    Gouvernorat de Bizerte » -> Bizerte). Renvoie None si rien ne correspond."""
    text = " " + " ".join(normalize(t) for t in texts if t) + " "
    for g in sorted(GOUVERNORATS, key=len, reverse=True):
        if f" {normalize(g)} " in text:
            return g
    for alias, g in _GOUV_ALIASES.items():
        if f" {alias} " in text:
            return g
    return None


OTHER_REGION = "Autre / étranger"


def canonical_gouvernorat(value: str | None, *fallback_texts: str | None) -> str | None:
    """Uniformise l'écriture (« Gabes », « Ben arous », « zaghouen »…) vers les
    24 noms officiels. Un lieu hors Tunisie devient « Autre / étranger »."""
    if value:
        g = guess_gouvernorat(value)
        if g:
            return g
        if normalize(value) == "zaghouen":
            return "Zaghouan"
    g = guess_gouvernorat(*fallback_texts)
    if g:
        return g
    return OTHER_REGION if value else None


def dedup_hash(titre: str | None, entreprise: str | None, gouvernorat: str | None) -> str:
    """Empreinte d'une offre pour repérer la même annonce publiée sur plusieurs sites."""
    key = "|".join(normalize(x) for x in (titre, entreprise, gouvernorat))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Salaire
# --------------------------------------------------------------------------- #
_NUM = r"(\d{1,3}(?:[ . ]?\d{3})*(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
_CURRENCY = r"(?:dt|tnd|dinars?|d\.t)\b"
# « 750 TND », « 1000 - 1500 TND », « entre 1000 DT et 1500 DT »
_SALARY_RE = re.compile(
    rf"{_NUM}\s*(?:{_CURRENCY}\s*)?(?:(?:-|à|a|et)\s*{_NUM})?\s*{_CURRENCY}",
    re.IGNORECASE,
)


def _to_float(raw: str) -> float | None:
    raw = raw.replace(" ", "").replace(" ", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):  # 1.200 = mille deux cents
        raw = raw.replace(".", "")
    raw = raw.replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None


def _is_placeholder(value: float | None) -> bool:
    """Valeurs bidon saisies par les recruteurs : 999, 9999, 11111, 99998…"""
    if value is None:
        return True
    digits = str(int(value))
    return value >= 999 and (len(set(digits)) == 1 or digits.startswith("999"))


def parse_salary(text: str | None) -> tuple[float | None, float | None, str | None]:
    """Extrait (min, max, période) d'un texte du type « 750 TND / Mois »
    ou « entre 1200 et 1500 DT ». Renvoie des None si rien d'exploitable.
    max vaut None quand la borne haute est une valeur bidon (« 467 - 99999 »)."""
    if not text:
        return None, None, None
    m = _SALARY_RE.search(text)
    if not m:
        return None, None, None
    low = _to_float(m.group(1))
    high = _to_float(m.group(2)) if m.group(2) else low
    # Écarte les montants absurdes et les valeurs bidon.
    if low is None or _is_placeholder(low) or not (100 <= low <= 30_000):
        return None, None, None
    if _is_placeholder(high) or high > 30_000 or high < low:
        high = None if m.group(2) else low
    lowered = text.lower()
    before = lowered[max(0, m.start() - 20): m.start()]
    if not m.group(2):  # bornes ouvertes : « plus de 3000 DT », « moins de 1000 DT »
        if re.search(r"plus de|à partir de|a partir de|minimum|au moins", before):
            high = None
        elif re.search(r"moins de|jusqu'?à|maximum|max\b", before):
            low, high = None, low
    if "heure" in lowered:
        periode = "heure"
    elif re.search(r"/\s*an\b|par an\b|annuel", lowered):
        periode = "an"
    else:
        periode = "mois"
    return low, high, periode


_SALARY_WORDS = re.compile(r"salaire|r[ée]mun[ée]ration|net|brut|fixe|gehalt|salary", re.I)
_NOT_SALARY_WORDS = re.compile(
    r"prime|bonus|carte|ticket|sodexo|restaurant|transport|capital|chiffre|pr[äa]mie", re.I
)


def parse_salary_in_description(text: str | None) -> tuple[float | None, float | None, str | None]:
    """Cherche un salaire dans une description libre. Un montant n'est retenu
    que si un mot comme « salaire » le précède, sans « prime », « carte »…
    (sinon on confond le salaire avec une prime de 100 DT)."""
    if not text:
        return None, None, None
    for m in _SALARY_RE.finditer(text):
        context = text[max(0, m.start() - 60): m.start()]
        context = context.split("\n")[-1]  # même ligne seulement
        if _SALARY_WORDS.search(context) and not _NOT_SALARY_WORDS.search(context):
            result = parse_salary(text[m.start(): m.end() + 15])
            if result[0] is not None or result[1] is not None:
                return result
    return None, None, None


def compute_salary(salaire_texte: str | None, description: str | None) -> tuple[float | None, float | None, str | None]:
    """Salaire d'une offre : le champ dédié d'abord, la description sinon."""
    smin, smax, periode = parse_salary(salaire_texte)
    if smin is None and smax is None:
        smin, smax, periode = parse_salary_in_description(description)
    return smin, smax, periode


# --------------------------------------------------------------------------- #
# Base SQLite
# --------------------------------------------------------------------------- #
SCHEMA = """
CREATE TABLE IF NOT EXISTS offres (
    id                 TEXT PRIMARY KEY,      -- "<source>:<id sur le site>"
    source             TEXT NOT NULL,
    source_id          TEXT NOT NULL,
    url                TEXT NOT NULL,
    titre              TEXT,
    entreprise         TEXT,
    secteur_entreprise TEXT,                  -- secteur affiché par le site
    metiers            TEXT,                  -- catégories métier du site (labels faibles)
    mots_cles          TEXT,                  -- mots-clés donnés par le site
    lieu               TEXT,
    ville              TEXT,
    gouvernorat        TEXT,
    type_contrat       TEXT,
    mode_travail       TEXT,
    experience         TEXT,
    niveau_etude       TEXT,
    langues            TEXT,
    disponibilite      TEXT,
    salaire_texte      TEXT,
    salaire_min        REAL,
    salaire_max        REAL,
    salaire_periode    TEXT,
    date_publication   TEXT,
    date_expiration    TEXT,
    description        TEXT,
    dedup_hash         TEXT,
    doublon_de         TEXT,                  -- id de l'offre gardée si celle-ci est un doublon
    domaine_predit     TEXT,                  -- rempli plus tard par le modèle ML
    domaine_score      REAL,                  -- confiance du modèle (0-1)
    domaine_modele     TEXT,                  -- modèle qui a classé l'offre
    actif              INTEGER DEFAULT 1,
    date_scraping      TEXT,
    date_maj           TEXT
);
-- Pages à ne plus télécharger (offre expirée, page supprimée)
CREATE TABLE IF NOT EXISTS pages_ignorees (
    source      TEXT,
    source_id   TEXT,
    raison      TEXT,
    date        TEXT,
    PRIMARY KEY (source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_offres_source   ON offres(source);
CREATE INDEX IF NOT EXISTS idx_offres_hash     ON offres(dedup_hash);
CREATE INDEX IF NOT EXISTS idx_offres_date_pub ON offres(date_publication);
"""

COLUMNS = [
    "id", "source", "source_id", "url", "titre", "entreprise", "secteur_entreprise",
    "metiers", "mots_cles", "lieu", "ville", "gouvernorat", "type_contrat", "mode_travail",
    "experience", "niveau_etude", "langues", "disponibilite", "salaire_texte",
    "salaire_min", "salaire_max", "salaire_periode", "date_publication",
    "date_expiration", "description", "dedup_hash", "actif",
]


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _add_missing_columns(conn)
    return conn


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """Migration : ajoute à une base existante les colonnes apparues depuis."""
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(offres)")}
    for line in SCHEMA.splitlines():
        m = re.match(r"\s+(\w+)\s+(TEXT|REAL|INTEGER)\b", line)
        if m and m.group(1) not in existing:
            conn.execute(f"ALTER TABLE offres ADD COLUMN {m.group(1)} {m.group(2)}")
    conn.commit()


def known_ids(conn: sqlite3.Connection, source: str) -> set[str]:
    """Identifiants à ne pas re-télécharger : offres en base + pages ignorées."""
    rows = conn.execute("SELECT source_id FROM offres WHERE source = ? "
                        "UNION SELECT source_id FROM pages_ignorees WHERE source = ?", (source, source))
    return {r["source_id"] for r in rows}


def remember_skipped(conn: sqlite3.Connection, source: str, source_id: str, reason: str) -> None:
    conn.execute("INSERT OR REPLACE INTO pages_ignorees VALUES (?, ?, ?, ?)",
                 (source, source_id, reason, datetime.now().isoformat(timespec="seconds")))


def upsert_offer(conn: sqlite3.Connection, offer: dict) -> None:
    """Insère l'offre, ou la met à jour si elle existe déjà (sans écraser
    la date de premier scraping ni le domaine prédit)."""
    now = datetime.now().isoformat(timespec="seconds")
    data = {c: offer.get(c) for c in COLUMNS}
    data["description"] = mask_contacts(data["description"])
    data["gouvernorat"] = canonical_gouvernorat(data["gouvernorat"], data.get("ville"), data.get("lieu"))
    data["actif"] = 1 if data["actif"] is None else data["actif"]
    cols = ", ".join(COLUMNS)
    placeholders = ", ".join(f":{c}" for c in COLUMNS)
    updates = ", ".join(f"{c} = excluded.{c}" for c in COLUMNS if c != "id")
    conn.execute(
        f"""INSERT INTO offres ({cols}, date_scraping, date_maj)
            VALUES ({placeholders}, :now, :now)
            ON CONFLICT(id) DO UPDATE SET {updates}, date_maj = :now""",
        {**data, "now": now},
    )


def mark_inactive(conn: sqlite3.Connection, source: str, active_ids: set[str]) -> int:
    """Marque comme inactives les offres d'une source qui ne sont plus en ligne."""
    rows = conn.execute(
        "SELECT source_id FROM offres WHERE source = ? AND actif = 1", (source,)
    ).fetchall()
    gone = [r["source_id"] for r in rows if r["source_id"] not in active_ids]
    conn.executemany(
        "UPDATE offres SET actif = 0 WHERE source = ? AND source_id = ?",
        [(source, sid) for sid in gone],
    )
    return len(gone)


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
