"""Tests unitaires de app/analyses.py et app/formatting.py : texte d'interprétation.

Les tableaux d'entrée ont la forme des résultats de queries.py. On vérifie que les
phrases citent les bons nombres et disent le bon sens (plus élevé, plus faible).
"""

import analyses
import pandas as pd
import pytest
from formatting import (
    MINUS,
    NBSP,
    escape_markdown,
    format_count,
    format_pct,
    format_period,
    format_signed_pct,
    format_usd,
)


def llm_table(rows: list[tuple]) -> pd.DataFrame:
    """Résultat de queries.llm_vs_other : (role_llm, nb_offres, salaire, prime IA)."""
    table = pd.DataFrame(
        rows, columns=["role_llm", "nb_offres", "salaire_moyen", "prime_ia_moyenne"]
    )
    return table.assign(demand_score_moyen=80.0)


def by_level_table(rows: list[tuple]) -> pd.DataFrame:
    """Résultat de queries.llm_vs_other_by_experience : (niveau, role_llm, salaire)."""
    table = pd.DataFrame(rows, columns=["niveau_experience", "role_llm", "salaire_moyen"])
    return table.assign(nb_offres=10, prime_ia_moyenne=10.0, demand_score_moyen=80.0)


OVERALL = llm_table([(False, 1173, 200000.0, 11.4), (True, 327, 220000.0, 9.0)])
BY_LEVEL = by_level_table(
    [
        ("Entry (0-2 yrs)", False, 150000.0),
        ("Entry (0-2 yrs)", True, 151500.0),  # +1 %
        ("Mid (3-5 yrs)", False, 170000.0),
        ("Mid (3-5 yrs)", True, 187000.0),  # +10 %
        ("Senior (6-9 yrs)", False, 200000.0),
        ("Senior (6-9 yrs)", True, 224000.0),  # +12 %
        ("Lead (10+ yrs)", False, 230000.0),  # aucun rôle LLM à ce niveau
    ]
)
NO_LEVEL = by_level_table([])


# --------------------------------------------------------------------------- #
# Nombres à la française
# --------------------------------------------------------------------------- #


def test_amounts_use_a_space_between_thousands():
    assert format_usd(194892.4) == f"194{NBSP}892{NBSP}$"


def test_counts_agree_with_their_noun():
    assert format_count(0, "offre", "offres") == f"0{NBSP}offre"
    assert format_count(1, "offre", "offres") == f"1{NBSP}offre"
    assert format_count(1500, "offre", "offres") == f"1{NBSP}500{NBSP}offres"


def test_markdown_characters_of_a_label_are_escaped():
    assert escape_markdown("C*") == "C\\*"
    assert escape_markdown("snake_case") == "snake\\_case"
    assert escape_markdown("[beta] `x`") == "\\[beta\\] \\`x\\`"


def test_an_ordinary_label_is_left_as_it_is():
    assert escape_markdown("Cloud (AWS/GCP/Azure)") == "Cloud (AWS/GCP/Azure)"
    assert escape_markdown("Entry (0-2 yrs)") == "Entry (0-2 yrs)"


def test_posting_periods_are_written_as_a_month_and_a_year():
    assert format_period("2026-03") == f"mars{NBSP}2026"
    assert format_period("2025-12") == f"décembre{NBSP}2025"


def test_percentages_use_a_decimal_comma():
    assert format_pct(9.04) == f"9,0{NBSP}%"
    assert format_pct(-3.21) == f"{MINUS}3,2{NBSP}%"


def test_gaps_always_carry_their_sign():
    assert format_signed_pct(8.59) == f"+8,6{NBSP}%"
    assert format_signed_pct(-3.21) == f"{MINUS}3,2{NBSP}%"


def test_a_gap_that_rounds_to_zero_has_no_sign():
    assert format_signed_pct(0.04) == f"0,0{NBSP}%"
    assert format_signed_pct(-0.04) == f"0,0{NBSP}%"


# --------------------------------------------------------------------------- #
# Analyse n°1 : rôles LLM
# --------------------------------------------------------------------------- #


def test_llm_caveat_names_every_job_title_counted_as_an_llm_role():
    for title in analyses.LLM_ROLE_TITLES:
        assert title in analyses.LLM_CAVEATS[0]


def test_llm_interpretation_quotes_both_salaries_and_the_gap():
    text = analyses.llm_interpretation(OVERALL, NO_LEVEL)

    assert format_usd(220000) in text
    assert format_usd(200000) in text
    assert f"**{format_signed_pct(10)}**" in text  # 220 k contre 200 k


def test_llm_interpretation_points_out_a_premium_going_the_other_way():
    text = analyses.llm_interpretation(OVERALL, NO_LEVEL)

    assert "pourtant plus faible" in text
    assert f"{format_pct(9.0)} contre {format_pct(11.4)}" in text


def test_llm_interpretation_says_when_salary_and_premium_agree():
    overall = llm_table([(False, 10, 200000.0, 9.0), (True, 10, 220000.0, 11.4)])

    assert "elle aussi plus élevée" in analyses.llm_interpretation(overall, NO_LEVEL)


def test_llm_interpretation_handles_llm_roles_paid_less():
    overall = llm_table([(False, 10, 200000.0, 9.0), (True, 10, 180000.0, 11.4)])

    text = analyses.llm_interpretation(overall, NO_LEVEL)

    assert f"**{format_signed_pct(-10)}**" in text
    assert "pourtant plus élevée" in text


def test_llm_interpretation_says_when_premiums_are_equal():
    overall = llm_table([(False, 10, 200000.0, 10.0), (True, 10, 220000.0, 10.0)])

    assert "est la même" in analyses.llm_interpretation(overall, NO_LEVEL)


@pytest.mark.parametrize(
    "rows",
    [
        [(True, 5, 220000.0, 9.0)],  # seulement des rôles LLM
        [(False, 5, 200000.0, 11.4)],  # aucun rôle LLM
        [],  # aucune offre
    ],
)
def test_llm_interpretation_needs_both_kinds_of_roles(rows):
    assert analyses.llm_interpretation(llm_table(rows), NO_LEVEL) is None


def test_llm_gap_by_level_keeps_only_levels_with_both_kinds_of_roles():
    gaps = analyses.llm_gap_by_level(BY_LEVEL)

    assert gaps["niveau_experience"].tolist() == [
        "Entry (0-2 yrs)",
        "Mid (3-5 yrs)",
        "Senior (6-9 yrs)",
    ]
    assert gaps["ecart_pct"].tolist() == pytest.approx([1.0, 10.0, 12.0])


def test_llm_interpretation_gives_the_range_of_gaps_across_levels():
    text = analyses.llm_interpretation(OVERALL, BY_LEVEL)

    assert (
        f"va de {format_signed_pct(1)} (Entry (0-2 yrs)) à "
        f"{format_signed_pct(12)} (Senior (6-9 yrs))"
    ) in text


def test_llm_interpretation_skips_levels_when_only_one_can_be_compared():
    one_level = BY_LEVEL[BY_LEVEL["niveau_experience"] == "Mid (3-5 yrs)"]

    assert "niveau d'expérience égal" not in analyses.llm_interpretation(OVERALL, one_level)


# --------------------------------------------------------------------------- #
# Analyse n°2 : compétences et salaires
# --------------------------------------------------------------------------- #


def skill_table(rows: list[tuple]) -> pd.DataFrame:
    """Résultat de queries.salary_by_skill : (compétence, salaire moyen, écart en %)."""
    table = pd.DataFrame(rows, columns=["competence", "salaire_moyen", "ecart_pct"])
    return table.assign(nb_offres=60)


SKILLS = skill_table(
    [
        ("System Design", 250000.0, 25.0),
        ("RAG", 240000.0, 20.0),
        ("MLOps", 230000.0, 15.0),
        ("Python", 202000.0, 1.0),
        ("Business Analysis", 140000.0, -30.0),
    ]
)


def test_skills_interpretation_names_the_best_and_the_worst_paid_skills():
    text = analyses.skills_interpretation(SKILLS, mean_salary=200000.0)

    assert "Parmi les 5 compétences retenues, **System Design**" in text
    assert f"**{format_signed_pct(25)}**" in text
    assert format_usd(200000) in text  # la référence est citée
    assert "**Business Analysis** est associée au salaire moyen le plus bas" in text
    assert f"**{format_signed_pct(-30)}**" in text


def test_skills_interpretation_keeps_its_formatting_whatever_the_skill_names():
    """Un libellé du dataset avec « * » ou « _ » ne déplace pas le gras de la phrase."""
    table = skill_table([("C*", 250000.0, 25.0), ("snake_case", 140000.0, -30.0)])

    text = analyses.skills_interpretation(table, mean_salary=200000.0)

    assert "**C\\*** est associée" in text
    assert "**snake\\_case** est associée" in text


def test_skills_interpretation_names_the_next_two_skills():
    text = analyses.skills_interpretation(SKILLS, mean_salary=200000.0)

    assert f"RAG ({format_signed_pct(20)}) et MLOps ({format_signed_pct(15)})" in text


def test_skills_interpretation_does_not_quote_a_skill_twice_in_a_short_list():
    text = analyses.skills_interpretation(SKILLS.iloc[[0, 1, 4]], mean_salary=200000.0)

    assert "Viennent ensuite" not in text
    assert text.count("Business Analysis") == 1


@pytest.mark.parametrize("kept", [0, 1])
def test_skills_interpretation_needs_two_skills(kept):
    assert analyses.skills_interpretation(SKILLS.head(kept), mean_salary=200000.0) is None


@pytest.mark.parametrize(
    ("nb_offres", "threshold"),
    [
        (1500, 50),  # toutes les offres : une sur trente
        (1499, 50),  # arrondi au-dessus
        (300, 10),
        (66, 10),  # petite sélection : jamais moins de dix offres
        (0, 10),
    ],
)
def test_skill_threshold_follows_the_size_of_the_selection(nb_offres, threshold):
    assert analyses.skill_threshold(nb_offres) == threshold
