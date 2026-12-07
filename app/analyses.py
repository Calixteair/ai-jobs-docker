"""Analyses originales : des résultats de queries.py vers un texte d'interprétation.

Fonctions pures, sans Streamlit ni base. Les nombres cités dans les phrases sont
recalculés à partir des offres filtrées ; seules les mises en garde sont du texte fixe.
Elles viennent des constats de docs/data/decisions_nettoyage.md.
"""

import math

import pandas as pd
from formatting import escape_markdown, format_pct, format_signed_pct, format_usd

# --------------------------------------------------------------------------- #
# Analyse n°1 : les rôles LLM sont-ils mieux payés ? (issue #41)
# --------------------------------------------------------------------------- #

# Métiers dont les offres ont is_llm_role à vrai dans le dataset. La liste est recoupée
# avec la base par tests/integration/test_queries_analyses_db.py.
LLM_ROLE_TITLES = (
    "LLM Engineer",
    "Generative AI Engineer",
    "Prompt Engineer",
    "AI Agent Developer",
    "RAG Engineer",
)

LLM_CAVEATS = (
    "« Rôle LLM » est défini par l'intitulé du métier : "
    f"{', '.join(LLM_ROLE_TITLES[:-1])} et {LLM_ROLE_TITLES[-1]}. On compare donc "
    "des métiers entre eux, pas des personnes.",
    "Le dataset ne dit pas comment la prime IA est calculée, ni si elle est déjà comprise "
    "dans le salaire : un salaire plus élevé avec une prime plus faible n'est pas forcément "
    "contradictoire.",
)


def relative_gap(value: float, reference: float) -> float:
    """Écart de `value` par rapport à `reference`, en % de la référence."""
    return 100 * (value - reference) / reference


def split_roles(table: pd.DataFrame) -> tuple[pd.Series, pd.Series] | None:
    """Les lignes « rôles LLM » et « autres rôles » d'un résultat de queries.llm_vs_other.

    None si les offres filtrées ne contiennent qu'un seul type de rôle : rien à comparer.
    """
    by_role = table.set_index("role_llm")
    if True not in by_role.index or False not in by_role.index:
        return None
    return by_role.loc[True], by_role.loc[False]


def llm_gap_by_level(by_level: pd.DataFrame) -> pd.DataFrame:
    """Écart de salaire moyen entre rôles LLM et autres rôles, niveau par niveau.

    Entrée : queries.llm_vs_other_by_experience. Colonnes : niveau_experience, ecart_pct.
    Seuls les niveaux qui ont les deux types de rôle sont gardés, dans l'ordre de la requête.
    """
    rows = []
    for level, group in by_level.groupby("niveau_experience", sort=False):
        roles = split_roles(group)
        if roles is not None:
            llm, other = roles
            gap = relative_gap(llm["salaire_moyen"], other["salaire_moyen"])
            rows.append({"niveau_experience": level, "ecart_pct": gap})
    return pd.DataFrame(rows, columns=["niveau_experience", "ecart_pct"])


def llm_interpretation(overall: pd.DataFrame, by_level: pd.DataFrame) -> str | None:
    """Ce que montrent les offres filtrées sur les rôles LLM, en phrases (Markdown).

    None si la comparaison est impossible (un seul type de rôle parmi les offres filtrées).
    """
    roles = split_roles(overall)
    if roles is None:
        return None
    llm, other = roles
    gap = relative_gap(llm["salaire_moyen"], other["salaire_moyen"])
    sentences = [
        f"Sur les offres retenues, les rôles LLM affichent un salaire moyen de "
        f"**{format_usd(llm['salaire_moyen'])}**, contre **{format_usd(other['salaire_moyen'])}** "
        f"pour les autres rôles, soit **{format_signed_pct(gap)}**."
    ]

    premium_gap = llm["prime_ia_moyenne"] - other["prime_ia_moyenne"]
    if round(premium_gap, 1) == 0:
        sentences.append(
            f"Leur prime IA moyenne est la même : {format_pct(llm['prime_ia_moyenne'])}."
        )
    else:
        direction = "plus élevée" if premium_gap > 0 else "plus faible"
        # « pourtant » seulement quand salaire et prime vont dans des sens opposés
        link = "elle aussi" if (premium_gap > 0) == (gap > 0) else "pourtant"
        sentences.append(
            f"Leur prime IA moyenne est {link} {direction} : "
            f"{format_pct(llm['prime_ia_moyenne'])} contre {format_pct(other['prime_ia_moyenne'])}."
        )

    gaps = llm_gap_by_level(by_level)
    if len(gaps) >= 2:
        lowest = gaps.loc[gaps["ecart_pct"].idxmin()]
        highest = gaps.loc[gaps["ecart_pct"].idxmax()]
        low_level = escape_markdown(lowest["niveau_experience"])
        high_level = escape_markdown(highest["niveau_experience"])
        sentences.append(
            f"À niveau d'expérience égal, l'écart de salaire va de "
            f"{format_signed_pct(lowest['ecart_pct'])} ({low_level}) à "
            f"{format_signed_pct(highest['ecart_pct'])} ({high_level})."
        )
    return " ".join(sentences)


# --------------------------------------------------------------------------- #
# Analyse n°2 : quelles compétences vont avec les meilleurs salaires ? (issue #42)
# --------------------------------------------------------------------------- #

MIN_SKILL_OFFERS = 10  # en dessous, une moyenne ne dit rien, quel que soit le filtre
SKILL_SHARE = 30  # une compétence doit être demandée par au moins 1 offre filtrée sur 30

SKILL_CAVEATS = (
    "Une compétence signale surtout un métier : les mieux placées sont celles des métiers "
    "les mieux payés. On ne peut pas en déduire qu'apprendre cette compétence augmente "
    "un salaire.",
    "Une offre demande plusieurs compétences (environ six) : les groupes comparés se recoupent.",
    "Les libellés proches ne sont pas fusionnés, par exemple « Cloud » et « Cloud "
    "(AWS/GCP/Azure) » : chaque libellé est compté à part, le classement dépend donc "
    "des libellés du dataset.",
)


def skill_threshold(nb_offres: int) -> int:
    """Nombre minimal d'offres pour qu'une compétence entre dans l'analyse.

    Une offre filtrée sur SKILL_SHARE, jamais moins de MIN_SKILL_OFFERS : le seuil suit
    la taille de la sélection.
    """
    return max(MIN_SKILL_OFFERS, math.ceil(nb_offres / SKILL_SHARE))


def skills_interpretation(table: pd.DataFrame, mean_salary: float) -> str | None:
    """Ce que montrent les offres filtrées sur compétences et salaires, en phrases (Markdown).

    Entrée : queries.salary_by_skill (écart le plus favorable d'abord) et le salaire moyen
    des offres filtrées. None s'il reste moins de deux compétences : rien à comparer.
    """
    if len(table) < 2:
        return None
    # Les libellés viennent du dataset : échappés pour ne pas casser la mise en forme
    table = table.assign(competence=table["competence"].map(escape_markdown))
    best = table.iloc[0]
    worst = table.iloc[-1]
    sentences = [
        f"Parmi les {len(table)} compétences retenues, **{best['competence']}** est associée "
        f"au salaire moyen le plus élevé : {format_usd(best['salaire_moyen'])}, soit "
        f"**{format_signed_pct(best['ecart_pct'])}** par rapport au salaire moyen des offres "
        f"retenues ({format_usd(mean_salary)})."
    ]
    # Les suivantes seulement s'il reste assez de compétences pour ne pas citer aussi la dernière
    if len(table) >= 4:
        second, third = table.iloc[1], table.iloc[2]
        sentences.append(
            f"Viennent ensuite {second['competence']} ({format_signed_pct(second['ecart_pct'])}) "
            f"et {third['competence']} ({format_signed_pct(third['ecart_pct'])})."
        )
    sentences.append(
        f"À l'opposé, **{worst['competence']}** est associée au salaire moyen le plus bas : "
        f"{format_usd(worst['salaire_moyen'])}, soit **{format_signed_pct(worst['ecart_pct'])}**."
    )
    return " ".join(sentences)


# --------------------------------------------------------------------------- #
# Limites du dataset (page d'accueil, issue #27) et limites communes aux deux analyses
# --------------------------------------------------------------------------- #

# Chiffres de docs/data/decisions_nettoyage.md (K2, K5, K6). Ils sont écrits ici, mais
# tests/integration/test_presentation_db.py les recalcule sur les données : si le dataset
# change, ce test échoue au lieu de laisser une phrase fausse à l'écran.
SALARY_CAP = "1,2"  # le salaire ne dépasse jamais 1,2 fois le maximum de la fourchette (K2)
EARLY_2026_SHARE = "58,4 %"  # part des offres publiées de janvier à mars 2026 (K5)
GLOBAL_OFFERS = 82  # offres sans pays, rangées sous « Global » (K6)

DATASET_LIMITS = (
    "Le dataset est pédagogique et vraisemblablement généré : les salaires sont plafonnés "
    f"à {SALARY_CAP} fois le maximum de la fourchette du métier. Les résultats décrivent ce "
    "jeu de données, pas le marché réel.",
    f"{EARLY_2026_SHARE} des offres datent de janvier à mars 2026 : les résultats reflètent "
    "surtout cette période, et comparer 2025 et 2026 en nombre d'offres n'aurait pas de sens.",
    "Le niveau d'expérience utilisé est `experience_level` ; les années d'expérience du "
    "dataset n'ont aucun lien avec lui et ne servent à aucun calcul.",
    f"{GLOBAL_OFFERS} offres n'ont pas de pays : elles sont regroupées sous « Global », "
    "qui n'est pas un pays.",
)

ANALYSIS_LIMITS = (
    "Un filtre étroit laisse peu d'offres par groupe : une moyenne sur quelques offres "
    "varie beaucoup. L'effectif de chaque groupe est dans le tableau de données.",
    "Les limites du dataset, en haut de page, valent aussi ici : les écarts décrivent ce "
    "jeu de données, pas le marché réel.",
)
