"""Assistant IA : des résultats de queries.py vers les messages envoyés au modèle (issue #77).

Fonctions pures, sans Streamlit ni base ni réseau : l'appel à la gateway est dans llm.py.
Le modèle ne voit que les résultats déjà calculés par MySQL pour les filtres actifs, jamais
la base ni le CSV, et ce qu'il répond est seulement affiché : aucun texte généré n'est
exécuté (pas de SQL généré, donc pas d'injection SQL possible par ce chemin).

Contre l'injection de consignes (prompt injection), les libellés du dataset et la question
de l'utilisateur sont nettoyés, bornés en longueur et placés entre balises, que le prompt
système (prompts/assistant_systeme.txt, versionné) désigne comme des données.
"""

import math
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from formatting import format_int, format_pct, format_score, format_signed_pct, format_usd
from llm import LlmError

PROMPT_FILE = Path(__file__).resolve().parent / "prompts" / "assistant_systeme.txt"

# Bornes de taille : un petit modèle local a une fenêtre de contexte courte, et un contexte
# borné limite aussi ce qu'un libellé malveillant pourrait y glisser.
MAX_CONTEXT_CHARS = 3500
MAX_LABEL_CHARS = 60
MAX_QUESTION_CHARS = 500

SUMMARY_TASK = (
    "Résume en cinq à huit phrases ce que montrent ces données : indicateurs clés, métiers et "
    "pays les mieux payés, modes de travail, compétences demandées, effet de l'expérience. "
    "Cite les chiffres. Termine par une précaution de lecture."
)

# Colonne d'un résultat de queries.py -> (libellé, mise en forme) dans le contexte
VALUE_COLUMNS = {
    "nb_offres": ("offres", format_int),
    "part_pct": ("part des offres", format_pct),
    "part_offres_pct": ("part des offres", format_pct),
    "salaire_moyen": ("salaire moyen", format_usd),
    "salaire_median": ("salaire médian", format_usd),
    "prime_ia_moyenne": ("prime IA moyenne", format_pct),
    "ecart_pct": ("écart au salaire moyen de la sélection", format_signed_pct),
}


@dataclass(frozen=True)
class Section:
    """Un résultat de queries.py tel qu'il est résumé pour le modèle."""

    key: str  # clé du résultat dans le dictionnaire passé à build_context
    title: str
    label: str  # colonne qui nomme chaque ligne
    rows: int  # nombre maximal de lignes gardées
    both_ends: bool = False  # garder les premières ET les dernières lignes (classement)


# Dans l'ordre de la page ; un résultat absent ou vide est sauté
SECTIONS = (
    Section("by_job", "Salaire annuel par métier, du mieux au moins payé", "metier", 8),
    Section("by_country", "Salaire annuel par pays, du mieux au moins payé", "pays", 8),
    Section("remote_work", "Modes de travail", "mode_travail", 5),
    Section("skills", "Compétences les plus demandées", "competence", 10),
    Section("by_experience", "Salaire annuel par niveau d'expérience", "niveau_experience", 6),
    Section("llm", "Rôles LLM comparés aux autres rôles", "type_role", 2),
    Section(
        "by_skill",
        "Compétences et salaires (écart au salaire moyen de la sélection)",
        "competence",
        6,
        both_ends=True,
    ),
)


def clean(value: object, limit: int) -> str:
    """Texte venu des données ou de l'utilisateur, sur une ligne, sans balise, borné.

    Les retours à la ligne et caractères de contrôle deviennent des espaces, « < » et « > »
    sont retirés : un libellé ne peut ni fermer la balise <donnees> ni imiter une consigne
    sur une ligne à part.
    """
    text = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(value))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def rows_kept(table: pd.DataFrame, section: Section) -> pd.DataFrame:
    if len(table) <= section.rows:
        return table
    if section.both_ends:
        half = section.rows // 2
        return pd.concat([table.head(half), table.tail(section.rows - half)])
    return table.head(section.rows)


def describe_row(row: pd.Series, label: str) -> str:
    values = [
        f"{name} {fmt(row[column])}"
        for column, (name, fmt) in VALUE_COLUMNS.items()
        if column in row.index and not pd.isna(row[column])
    ]
    return f"- {clean(row[label], MAX_LABEL_CHARS)} : {' ; '.join(values)}"


def describe_section(table: pd.DataFrame | None, section: Section) -> list[str]:
    if table is None or table.empty:
        return []
    kept = rows_kept(table, section)
    more = f" ({len(kept)} sur {len(table)})" if len(kept) < len(table) else ""
    return [f"{section.title}{more} :"] + [
        describe_row(row, section.label) for _, row in kept.iterrows()
    ]


def describe_filters(active_filters: dict[str, list[str]]) -> str:
    if not active_filters:
        return "Filtres actifs : aucun (toutes les offres)."
    parts = [
        f"{label} = {', '.join(clean(v, MAX_LABEL_CHARS) for v in values)}"
        for label, values in active_filters.items()
    ]
    return "Filtres actifs : " + " ; ".join(parts) + "."


def describe_kpis(kpi: pd.Series) -> str:
    def number(value: float, fmt) -> str:
        return "non calculable" if value is None or math.isnan(value) else fmt(value)

    return (
        f"Indicateurs : {format_int(kpi['nb_offres'])} offres ; salaire annuel moyen "
        f"{number(kpi['salaire_moyen'], format_usd)} ; salaire annuel médian "
        f"{number(kpi['salaire_median'], format_usd)} ; score de demande moyen "
        f"{number(kpi['demand_score_moyen'], format_score)}."
    )


def build_context(
    active_filters: dict[str, list[str]], kpi: pd.Series, results: dict[str, pd.DataFrame]
) -> str:
    """Contexte envoyé au modèle : filtres, indicateurs, puis un extrait de chaque résultat.

    Borné à MAX_CONTEXT_CHARS : au-delà, les dernières lignes sont retirées (les sections
    sont dans l'ordre de la page, les indicateurs passent toujours).
    """
    lines = [describe_filters(active_filters), describe_kpis(kpi)]
    for section in SECTIONS:
        lines += describe_section(results.get(section.key), section)
    context = "\n".join(lines)
    if len(context) <= MAX_CONTEXT_CHARS:
        return context
    kept = context[:MAX_CONTEXT_CHARS].rsplit("\n", 1)[0]
    return kept + "\n(contexte tronqué)"


def system_prompt() -> str:
    """Prompt système versionné, sans ses lignes de commentaire."""
    try:
        text = PROMPT_FILE.read_text(encoding="utf-8")
    except OSError:
        raise LlmError("Prompt de l'assistant introuvable : image incomplète ?") from None
    return "\n".join(line for line in text.splitlines() if not line.startswith("#")).strip()


def messages(context: str, question: str | None = None) -> list[dict[str, str]]:
    """Messages au format OpenAI : prompt système, puis données et demande.

    Sans question : résumé de la sélection. Avec une question : elle est nettoyée et bornée
    à MAX_QUESTION_CHARS.
    """
    if question is None:
        task = SUMMARY_TASK
    else:
        task = (
            "Réponds à la question de l'utilisateur sur ces données :\n"
            f"<question>\n{clean(question, MAX_QUESTION_CHARS)}\n</question>"
        )
    user = (
        "Données du tableau de bord pour les filtres actifs :\n"
        f"<donnees>\n{context}\n</donnees>\n\n{task}"
    )
    return [{"role": "system", "content": system_prompt()}, {"role": "user", "content": user}]
