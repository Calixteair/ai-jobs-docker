"""Nombres écrits à la française : espace entre les milliers, virgule décimale.

Partagé par l'affichage (app.py) et par les textes d'interprétation (analyses.py).
Les espaces sont insécables : un nombre et son unité ne sont jamais coupés en fin de ligne.
"""

import unicodedata

NBSP = unicodedata.lookup("NO-BREAK SPACE")
MINUS = unicodedata.lookup("MINUS SIGN")  # « − », aussi large que « + », pas un trait d'union


# Caractères que Markdown interprète (gras, italique, code, lien, barré)
MARKDOWN_SPECIALS = "\\`*_[]~"


def escape_markdown(value: str) -> str:
    """Valeur venue des données, affichée telle quelle dans du Markdown.

    Un libellé comme « C* » ou « snake_case » ne doit pas mettre le reste de la phrase en
    gras ou en italique. Le « $ » n'est pas traité ici : app.py l'échappe pour tout texte.
    """
    return "".join(f"\\{char}" if char in MARKDOWN_SPECIALS else char for char in str(value))


def format_int(value: float) -> str:
    """Entier : 194892.4 -> « 194 892 »."""
    return f"{value:,.0f}".replace(",", NBSP)


def format_count(count: int, singular: str, plural: str) -> str:
    """Un nombre et son nom accordé : « 1 offre », « 327 offres » (0 et 1 au singulier)."""
    return f"{format_int(count)}{NBSP}{singular if count < 2 else plural}"


MONTHS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)


def format_period(period: str) -> str:
    """Mois d'une colonne posting_period : « 2026-03 » -> « mars 2026 »."""
    year, month = period.split("-")
    return f"{MONTHS[int(month) - 1]}{NBSP}{year}"


def format_usd(value: float) -> str:
    """Montant en dollars, à l'unité : 194892.4 -> « 194 892 $ »."""
    return f"{format_int(value)}{NBSP}$"


def format_score(value: float) -> str:
    """Score sur 100 à une décimale : 87.46 -> « 87,5 / 100 »."""
    return f"{value:.1f}".replace(".", ",") + f"{NBSP}/{NBSP}100"


def format_pct(value: float) -> str:
    """Pourcentage à une décimale : 9.04 -> « 9,0 % », -3.21 -> « −3,2 % »."""
    number = f"{value:.1f}"
    if number == "-0.0":  # -0.04 s'arrondit à zéro : pas de signe
        number = "0.0"
    return number.replace(".", ",").replace("-", MINUS) + f"{NBSP}%"


def format_signed_pct(value: float) -> str:
    """Écart en pourcentage, avec son signe : 8.59 -> « +8,6 % », -3.21 -> « −3,2 % »."""
    text = format_pct(value)
    return f"+{text}" if value > 0 and text != format_pct(0) else text
