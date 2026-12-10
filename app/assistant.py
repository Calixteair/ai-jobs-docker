"""Assistant IA : des résultats de queries.py vers les messages envoyés au modèle (issue #77).

Fonctions pures, sans Streamlit ni base ni réseau : l'appel à la gateway est dans llm.py.
Le modèle ne voit que les résultats déjà calculés par MySQL pour les filtres actifs, jamais
la base ni le CSV, et ce qu'il répond est seulement affiché : aucun texte généré n'est
exécuté (pas de SQL généré, donc pas d'injection SQL possible par ce chemin).

Contre l'injection de consignes (prompt injection), les libellés du dataset et la question
de l'utilisateur sont nettoyés, bornés en longueur et placés entre balises, que le prompt
système (prompts/assistant_systeme.txt, versionné) désigne comme des données.

Le filtre en langage naturel est le seul cas où une réponse du modèle a un effet : elle
coche des filtres. Le modèle renvoie un JSON {filtre: [valeurs]}, et seules les valeurs
présentes dans les options lues dans la base (queries.filter_options) sont gardées : rien
d'autre que des choix déjà proposés à l'utilisateur ne peut en sortir, et jamais du SQL.
"""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from charts import SKILLS_PER_SIDE
from formatting import format_int, format_pct, format_score, format_signed_pct, format_usd
from llm import LlmError

PROMPT_FILE = Path(__file__).resolve().parent / "prompts" / "assistant_systeme.txt"
FILTER_PROMPT_FILE = Path(__file__).resolve().parent / "prompts" / "filtre_systeme.txt"

# Bornes de taille : un petit modèle local a une fenêtre de contexte courte, et un contexte
# borné limite aussi ce qu'un libellé malveillant pourrait y glisser.
MAX_CONTEXT_CHARS = 3500
MAX_LABEL_CHARS = 60
MAX_QUESTION_CHARS = 500
MAX_REQUEST_CHARS = 200  # demande de filtre en langage naturel
MAX_OPTIONS = 40  # valeurs proposées au modèle par filtre

SUMMARY_TASK = (
    "Résume ces données en quatre à six phrases courtes, une idée par phrase : salaire moyen, "
    "métier et pays les mieux payés, compétence la plus demandée, effet de l'expérience. Cite "
    "quelques chiffres clés sans recopier les listes. Termine par une précaution de lecture."
)

KEY_FACTS_TASK = (
    "Donne exactement trois puces courtes, chacune commençant par « - », sur ces indicateurs : "
    "ce qu'il faut en retenir. Cite les chiffres tels quels. Rien avant ni après les puces."
)
COMPARE_TASK = (
    "En une ou deux phrases, compare la sélection au marché entier : nombre d'offres, salaire "
    "moyen et médian, score de demande. Cite les chiffres tels quels."
)


def chart_task(title: str) -> str:
    """Explication d'un graphique ; `title` est un titre du dashboard, jamais une saisie."""
    return (
        f"Ces données sont celles du graphique « {clean(title, 120)} ». Explique-le en deux à "
        "quatre phrases courtes : ce qu'il montre, le point le plus marquant, une précaution "
        "de lecture. Cite les chiffres tels quels."
    )


# Colonne d'un résultat de queries.py -> (libellé, mise en forme) dans le contexte
VALUE_COLUMNS = {
    "nb_offres": ("offres", format_int),
    "part_pct": ("part des offres", format_pct),
    "part_offres_pct": ("part des offres", format_pct),
    "salaire_moyen": ("salaire moyen", format_usd),
    "salaire_median": ("salaire médian", format_usd),
    "prime_ia_moyenne": ("prime IA moyenne", format_pct),
    "ecart_pct": ("écart", format_signed_pct),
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
    Section("by_job", "Salaire annuel par métier, du mieux au moins payé", "metier", 6),
    Section("by_country", "Salaire annuel par pays, du mieux au moins payé", "pays", 6),
    Section("remote_work", "Modes de travail", "mode_travail", 5),
    Section("skills", "Compétences les plus demandées", "competence", 8),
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


def rows_kept(table: pd.DataFrame, section: Section, rows: int | None = None) -> pd.DataFrame:
    rows = section.rows if rows is None else rows
    if len(table) <= rows:
        return table
    if section.both_ends:
        half = rows // 2
        return pd.concat([table.head(half), table.tail(rows - half)])
    return table.head(rows)


def describe_row(row: pd.Series, label: str) -> str:
    values = [
        f"{name} {fmt(row[column])}"
        for column, (name, fmt) in VALUE_COLUMNS.items()
        if column in row.index and not pd.isna(row[column])
    ]
    return f"- {clean(row[label], MAX_LABEL_CHARS)} : {' ; '.join(values)}"


# Résultat -> sa section, pour expliquer un seul graphique
SECTIONS_BY_KEY = {section.key: section for section in SECTIONS}


def describe_section(
    table: pd.DataFrame | None, section: Section, rows: int | None = None
) -> list[str]:
    """Titre puis une ligne par résultat (au plus `rows`, section.rows par défaut).

    Un extrait est annoncé comme tel au modèle : sans cela, il décrit l'extrait comme le
    graphique entier (« six métiers » quand le graphique en montre 25).
    """
    if table is None or table.empty:
        return []
    kept = rows_kept(table, section, rows)
    if len(kept) == len(table):
        more = f" (tableau complet, {len(table)} lignes)"
    elif section.both_ends:
        more = f" (extrait : les premières et les dernières, {len(kept)} lignes sur {len(table)})"
    else:
        more = f" (extrait : les {len(kept)} premières lignes sur {len(table)})"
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
    return bounded("\n".join(lines))


def bounded(context: str) -> str:
    """Contexte coupé à MAX_CONTEXT_CHARS, à la fin d'une ligne."""
    if len(context) <= MAX_CONTEXT_CHARS:
        return context
    return context[:MAX_CONTEXT_CHARS].rsplit("\n", 1)[0] + "\n(contexte tronqué)"


def chart_context(
    active_filters: dict[str, list[str]], key: str, table: pd.DataFrame | None
) -> str:
    """Contexte d'un seul graphique : les filtres, puis les lignes que ce graphique trace.

    Toutes les lignes, et pas l'extrait du résumé : avec les 6 premiers métiers sur 25, le
    modèle décrivait « un graphique de six métiers » et se trompait sur le moins payé. Seul
    le graphique des compétences et salaires se limite aux SKILLS_PER_SIDE premières et
    dernières compétences (charts.skill_salary_gap_chart) : le modèle reçoit les mêmes.
    """
    section = SECTIONS_BY_KEY[key]
    rows = 2 * SKILLS_PER_SIDE if section.both_ends else len(table) if table is not None else 0
    lines = [describe_filters(active_filters)] + describe_section(table, section, rows)
    return bounded("\n".join(lines))


def kpi_context(active_filters: dict[str, list[str]], kpi: pd.Series) -> str:
    """Contexte des indicateurs clés de la sélection."""
    return bounded(f"{describe_filters(active_filters)}\n{describe_kpis(kpi)}")


def compare_context(active_filters: dict[str, list[str]], kpi: pd.Series, market: pd.Series) -> str:
    """Indicateurs de la sélection, puis ceux du marché entier (sans filtre)."""
    return bounded(
        f"{describe_filters(active_filters)}\nSélection. {describe_kpis(kpi)}\n"
        f"Marché entier (toutes les offres). {describe_kpis(market)}"
    )


def system_prompt(path: Path | None = None) -> str:
    """Prompt système versionné (PROMPT_FILE par défaut), sans ses lignes de commentaire."""
    try:
        text = (path or PROMPT_FILE).read_text(encoding="utf-8")
    except OSError:
        raise LlmError("Prompt de l'assistant introuvable : image incomplète ?") from None
    return "\n".join(line for line in text.splitlines() if not line.startswith("#")).strip()


def messages(
    context: str, question: str | None = None, task: str | None = None
) -> list[dict[str, str]]:
    """Messages au format OpenAI : prompt système, puis données et demande.

    Sans question ni tâche : résumé de la sélection. Une question est nettoyée et bornée à
    MAX_QUESTION_CHARS ; une tâche (explication d'un graphique, points à retenir) est un
    texte du dashboard, jamais une saisie de l'utilisateur.
    """
    if question is not None:
        task = (
            "Réponds à la question de l'utilisateur sur ces données :\n"
            f"<question>\n{clean(question, MAX_QUESTION_CHARS)}\n</question>"
        )
    user = (
        "Données du tableau de bord pour les filtres actifs :\n"
        f"<donnees>\n{context}\n</donnees>\n\n{task or SUMMARY_TASK}"
    )
    return [{"role": "system", "content": system_prompt()}, {"role": "user", "content": user}]


# --------------------------------------------------------------------------- #
# Filtre en langage naturel : demande -> JSON du modèle -> valeurs de la liste blanche
# --------------------------------------------------------------------------- #

# Clé attendue dans le JSON du modèle -> champ de queries.Filters. Des clés françaises
# courtes : un petit modèle les recopie plus sûrement que « experience_levels ».
FILTER_KEYS = {
    "pays": "countries",
    "experience": "experience_levels",
    "secteur": "industries",
    "mode_travail": "remote_work",
    "categorie": "job_categories",
    "metier": "job_titles",
}


def filter_messages(request: str, options: dict[str, list[str]]) -> list[dict[str, str]]:
    """Messages pour traduire une demande en filtres : les valeurs permises, puis la demande."""
    lines = [
        f"{key} : " + " | ".join(clean(v, MAX_LABEL_CHARS) for v in options[name][:MAX_OPTIONS])
        for key, name in FILTER_KEYS.items()
    ]
    user = (
        "Valeurs permises pour chaque filtre :\n"
        "<valeurs>\n" + "\n".join(lines) + "\n</valeurs>\n\n"
        "Demande de l'utilisateur :\n"
        f"<demande>\n{clean(request, MAX_REQUEST_CHARS)}\n</demande>"
    )
    return [
        {"role": "system", "content": system_prompt(FILTER_PROMPT_FILE)},
        {"role": "user", "content": user},
    ]


def normalize(value: str) -> str:
    return " ".join(str(value).lower().split())


def match_option(value: object, choices: list[str]) -> str | None:
    """L'option de la base que désigne `value`, ou None.

    Égalité sans tenir compte de la casse, ou nom court sans la parenthèse (« Senior » pour
    « Senior (6-9 yrs) »). Le résultat est toujours une option de `choices`, jamais `value`.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    wanted = normalize(value)
    for choice in choices:
        if normalize(choice) == wanted or normalize(choice.split(" (")[0]) == wanted:
            return choice
    return None


def json_object(text: str) -> dict | None:
    """Le premier objet JSON de la réponse (le modèle l'entoure parfois de texte ou de ```)."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def parse_filters(text: str, options: dict[str, list[str]]) -> dict[str, list[str]]:
    """Filtres reconnus dans la réponse du modèle : {champ de Filters: [options]}.

    Clé inconnue, valeur hors des options de la base, JSON invalide : ignorés. Un résultat
    vide veut dire « rien compris ».
    """
    data = json_object(text) or {}
    found = {}
    for key, raw in data.items():
        name = FILTER_KEYS.get(normalize(key))
        if name is None:
            continue
        values = raw if isinstance(raw, list) else [raw]
        matched = [match_option(v, options.get(name, [])) for v in values[:MAX_OPTIONS]]
        kept = sorted({m for m in matched if m is not None}, key=options[name].index)
        if kept:
            found[name] = kept
    return found
