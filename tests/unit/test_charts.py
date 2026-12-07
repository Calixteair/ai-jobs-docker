"""Tests unitaires de app/charts.py : DataFrame -> figure Plotly, sans Streamlit ni base.

Les tableaux d'entrée ont la forme des résultats de queries.py. On vérifie ce que le
lecteur verra : valeurs tracées, ordre des barres, couleurs et infobulles.
"""

import charts
import pandas as pd
import pytest

SALARY_ROWS = {
    "nb_offres": [2, 1, 3],
    "salaire_moyen": [300000.0, 200000.0, 100000.0],
    "salaire_median": [290000.0, 200000.0, 90000.0],
    "salaire_min": [250000, 200000, 80000],
    "salaire_max": [350000, 200000, 130000],
}
BY_JOB = pd.DataFrame({"metier": ["LLM Engineer", "Data Scientist", "AI Engineer"]} | SALARY_ROWS)
BY_COUNTRY = pd.DataFrame({"pays": ["USA", "Global", "India"]} | SALARY_ROWS)
BY_EXPERIENCE = pd.DataFrame(
    {"niveau_experience": ["Entry (0-2 yrs)", "Mid (3-5 yrs)", "Lead (10+ yrs)"]} | SALARY_ROWS
)
SKILLS = pd.DataFrame(
    {"competence": ["Python", "SQL"], "nb_offres": [3, 1], "part_offres_pct": [75.0, 25.0]}
)
# Ordre de la requête : la plus fréquente d'abord, pas l'ordre d'affichage
REMOTE_WORK = pd.DataFrame(
    {
        "mode_travail": ["Hybrid", "Fully Remote", "On-site"],
        "nb_offres": [5, 3, 2],
        "part_pct": [50.0, 30.0, 20.0],
        "salaire_moyen": [190000.0, 200000.0, 195000.0],
    }
)


# --------------------------------------------------------------------------- #
# Barres horizontales classées : métiers, pays, compétences
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("build", "table", "label"),
    [
        (charts.salary_by_job_chart, BY_JOB, "metier"),
        (charts.salary_by_country_chart, BY_COUNTRY, "pays"),
    ],
)
def test_salary_bars_plot_the_mean_salary_in_the_order_of_the_query(build, table, label):
    fig = build(table)

    (bars,) = fig.data
    assert bars.type == "bar"
    assert bars.orientation == "h"
    assert list(bars.y) == list(table[label])
    assert list(bars.x) == [300000.0, 200000.0, 100000.0]
    # Première ligne de la requête (le mieux payé) en haut du graphique
    assert fig.layout.yaxis.autorange == "reversed"


def test_bars_of_one_series_share_one_color():
    """La longueur porte déjà la valeur : pas de dégradé ni de couleur par barre."""
    (bars,) = charts.salary_by_job_chart(BY_JOB).data

    assert bars.marker.color == charts.SERIES_LIGHT[0]


def test_salary_tooltip_carries_median_range_and_job_count():
    (bars,) = charts.salary_by_job_chart(BY_JOB).data

    # salaire moyen, médian, min, max, nombre d'offres de la première barre
    assert list(bars.customdata[0]) == [300000.0, 290000.0, 250000, 350000, 2]
    for expected in ("Salaire moyen", "Salaire médian", "Offres"):
        assert expected in bars.hovertemplate


def test_salary_axis_starts_at_zero():
    """Une barre se lit par sa longueur : l'axe ne doit pas être tronqué."""
    fig = charts.salary_by_job_chart(BY_JOB)

    assert fig.layout.xaxis.rangemode == "tozero"


def test_chart_height_grows_with_the_number_of_bars():
    short = charts.salary_by_job_chart(BY_JOB.head(1))
    tall = charts.salary_by_job_chart(BY_JOB)

    assert tall.layout.height - short.layout.height == 2 * charts.BAR_SLOT_PX


def test_top_skills_plot_the_share_of_jobs():
    fig = charts.top_skills_chart(SKILLS)

    (bars,) = fig.data
    assert list(bars.y) == ["Python", "SQL"]
    assert list(bars.x) == [75.0, 25.0]
    assert fig.layout.xaxis.ticksuffix == " %"
    assert [row[0] for row in bars.customdata] == [3, 1]  # nombre d'offres dans l'infobulle


def test_numbers_use_french_separators():
    """Virgule décimale et espace entre les milliers dans les axes et les infobulles."""
    assert charts.top_skills_chart(SKILLS).layout.separators == ", "


# --------------------------------------------------------------------------- #
# Modes de travail : une barre de 100 % en segments
# --------------------------------------------------------------------------- #


def test_remote_work_segments_follow_the_fixed_order_not_the_ranking():
    fig = charts.remote_work_chart(REMOTE_WORK)

    assert [segment.name for segment in fig.data] == ["On-site", "Hybrid", "Fully Remote"]
    assert fig.layout.barmode == "overlay"


def test_remote_work_segments_tile_the_bar_with_a_gap_between_them():
    fig = charts.remote_work_chart(REMOTE_WORK)

    gap = charts.SEGMENT_GAP
    starts = [segment.base[0] for segment in fig.data]
    lengths = [segment.x[0] for segment in fig.data]
    # On-site 20 %, puis Hybrid 50 %, puis Fully Remote 30 %
    assert starts == pytest.approx([gap / 2, 20 + gap / 2, 70 + gap / 2])
    assert lengths == pytest.approx([20 - gap, 50 - gap, 30 - gap])
    assert list(fig.layout.xaxis.range) == [0, 100]


def test_remote_work_segments_are_labelled_with_their_share():
    fig = charts.remote_work_chart(REMOTE_WORK)

    assert [segment.text[0] for segment in fig.data] == ["20,0 %", "50,0 %", "30,0 %"]
    assert fig.layout.showlegend is True


def test_a_remote_work_mode_keeps_its_color_when_another_is_filtered_out():
    full = {s.name: s.marker.color for s in charts.remote_work_chart(REMOTE_WORK).data}
    without_on_site = REMOTE_WORK[REMOTE_WORK["mode_travail"] != "On-site"]

    filtered = {s.name: s.marker.color for s in charts.remote_work_chart(without_on_site).data}

    assert list(filtered) == ["Hybrid", "Fully Remote"]
    assert filtered == {mode: full[mode] for mode in filtered}
    assert len(set(full.values())) == 3


def test_an_unknown_remote_work_mode_is_drawn_last_in_gray():
    table = pd.concat(
        [
            REMOTE_WORK,
            pd.DataFrame(
                {
                    "mode_travail": ["Autre"],
                    "nb_offres": [0],
                    "part_pct": [0.0],
                    "salaire_moyen": [0.0],
                }
            ),
        ]
    )

    last = charts.remote_work_chart(table).data[-1]

    assert last.name == "Autre"
    assert last.marker.color == charts.OTHER_COLOR


# --------------------------------------------------------------------------- #
# Niveaux d'expérience : moyenne et médiane côte à côte
# --------------------------------------------------------------------------- #


def test_experience_chart_compares_mean_and_median_per_level():
    fig = charts.salary_by_experience_chart(BY_EXPERIENCE)

    mean, median = fig.data
    assert (mean.name, median.name) == ("Salaire moyen", "Salaire médian")
    assert list(mean.y) == [300000.0, 200000.0, 100000.0]
    assert list(median.y) == [290000.0, 200000.0, 90000.0]
    assert fig.layout.barmode == "group"
    assert fig.layout.showlegend is True
    assert mean.marker.color != median.marker.color


def test_experience_levels_keep_the_order_of_the_query():
    fig = charts.salary_by_experience_chart(BY_EXPERIENCE)

    assert fig.layout.xaxis.categoryorder == "array"
    assert list(fig.layout.xaxis.categoryarray) == [
        "Entry (0-2 yrs)",
        "Mid (3-5 yrs)",
        "Lead (10+ yrs)",
    ]


# --------------------------------------------------------------------------- #
# Analyse n°1 : rôles LLM et autres rôles, par niveau d'expérience
# --------------------------------------------------------------------------- #

# Forme de queries.llm_vs_other_by_experience ; aucun rôle LLM au niveau Lead
LLM_BY_LEVEL = pd.DataFrame(
    {
        "niveau_experience": [
            "Entry (0-2 yrs)",
            "Entry (0-2 yrs)",
            "Mid (3-5 yrs)",
            "Mid (3-5 yrs)",
            "Lead (10+ yrs)",
        ],
        "role_llm": [False, True, False, True, False],
        "nb_offres": [10, 4, 8, 6, 5],
        "salaire_moyen": [100000.0, 110000.0, 150000.0, 180000.0, 250000.0],
        "prime_ia_moyenne": [11.0, 9.0, 12.0, 8.5, 10.0],
        "demand_score_moyen": [80.0, 90.0, 82.0, 93.0, 85.0],
    }
)


def test_llm_chart_draws_one_series_per_kind_of_role():
    fig = charts.llm_salary_by_experience_chart(LLM_BY_LEVEL)

    other, llm = fig.data
    assert (other.name, llm.name) == ("Autres rôles", "Rôles LLM")
    assert list(other.x) == ["Entry (0-2 yrs)", "Mid (3-5 yrs)", "Lead (10+ yrs)"]
    assert list(other.y) == [100000.0, 150000.0, 250000.0]
    # Aucun rôle LLM en Lead : pas de colonne, plutôt qu'une colonne à zéro
    assert list(llm.x) == ["Entry (0-2 yrs)", "Mid (3-5 yrs)"]
    assert list(llm.y) == [110000.0, 180000.0]
    assert fig.layout.barmode == "group"
    assert fig.layout.showlegend is True


def test_llm_chart_keeps_every_level_in_the_order_of_the_query():
    fig = charts.llm_salary_by_experience_chart(LLM_BY_LEVEL)

    assert list(fig.layout.xaxis.categoryarray) == [
        "Entry (0-2 yrs)",
        "Mid (3-5 yrs)",
        "Lead (10+ yrs)",
    ]
    assert fig.layout.yaxis.rangemode == "tozero"


def test_llm_chart_tooltip_carries_the_ai_premium_and_job_count():
    _, llm = charts.llm_salary_by_experience_chart(LLM_BY_LEVEL).data

    assert list(llm.customdata[0]) == [9.0, 4]  # prime IA moyenne, nombre d'offres
    for expected in ("Salaire moyen", "Prime IA moyenne", "Offres"):
        assert expected in llm.hovertemplate


def test_a_kind_of_role_keeps_its_color_when_the_other_is_filtered_out():
    full = {
        series.name: series.marker.color
        for series in charts.llm_salary_by_experience_chart(LLM_BY_LEVEL).data
    }

    (only,) = charts.llm_salary_by_experience_chart(LLM_BY_LEVEL[LLM_BY_LEVEL["role_llm"]]).data

    assert only.name == "Rôles LLM"
    assert only.marker.color == full["Rôles LLM"]
    assert full["Rôles LLM"] != full["Autres rôles"]


# --------------------------------------------------------------------------- #
# Analyse n°2 : écart de salaire par compétence, de part et d'autre de zéro
# --------------------------------------------------------------------------- #

# Forme de queries.salary_by_skill : écart le plus favorable d'abord
SKILL_GAPS = pd.DataFrame(
    {
        "competence": ["System Design", "Python", "Excel"],
        "nb_offres": [60, 400, 55],
        "salaire_moyen": [250000.0, 202000.0, 150000.0],
        "ecart_pct": [25.0, 1.0, -25.0],
    }
)


def many_skills(count: int) -> pd.DataFrame:
    """`count` compétences « C1 », « C2 »… de l'écart le plus favorable au moins favorable."""
    gaps = [float(count - 2 * rank) for rank in range(count)]
    return pd.DataFrame(
        {
            "competence": [f"C{rank + 1}" for rank in range(count)],
            "nb_offres": 50,
            "salaire_moyen": [200000 + 1000 * gap for gap in gaps],
            "ecart_pct": gaps,
        }
    )


def test_skill_gap_bars_spread_on_both_sides_of_zero():
    fig = charts.skill_salary_gap_chart(SKILL_GAPS)

    (bars,) = fig.data
    assert bars.orientation == "h"
    assert list(bars.y) == ["System Design", "Python", "Excel"]
    assert list(bars.x) == [25.0, 1.0, -25.0]
    assert fig.layout.yaxis.autorange == "reversed"  # l'écart le plus favorable en haut
    assert fig.layout.xaxis.zeroline is True  # le zéro est le salaire moyen des offres
    assert fig.layout.xaxis.ticksuffix == " %"


def test_skill_gap_color_tells_above_from_below_the_mean():
    (bars,) = charts.skill_salary_gap_chart(SKILL_GAPS).data

    above, below = charts.ABOVE_BELOW_LIGHT
    assert list(bars.marker.color) == [above, above, below]
    assert above != below


def test_skill_gap_tooltip_carries_the_mean_salary_and_job_count():
    (bars,) = charts.skill_salary_gap_chart(SKILL_GAPS).data

    assert list(bars.customdata[0]) == [250000.0, 60]
    for expected in ("Salaire moyen", "Offres"):
        assert expected in bars.hovertemplate


def test_skill_gap_chart_keeps_both_ends_of_a_long_ranking():
    (bars,) = charts.skill_salary_gap_chart(many_skills(20), top=3).data

    assert list(bars.y) == ["C1", "C2", "C3", "C18", "C19", "C20"]


def test_skill_gap_chart_draws_every_skill_of_a_short_ranking():
    """Jusqu'à 2 × top compétences, rien n'est retiré (aucune ne serait tracée deux fois)."""
    (bars,) = charts.skill_salary_gap_chart(many_skills(6), top=3).data

    assert list(bars.y) == ["C1", "C2", "C3", "C4", "C5", "C6"]


def test_skill_gap_chart_accepts_an_empty_table():
    """app.py construit la figure avant de savoir s'il reste des compétences."""
    (bars,) = charts.skill_salary_gap_chart(SKILL_GAPS.head(0)).data

    assert len(bars.x) == 0


# --------------------------------------------------------------------------- #
# Thème
# --------------------------------------------------------------------------- #


def test_dark_theme_changes_the_colors_of_the_analyses_too():
    (bars,) = charts.skill_salary_gap_chart(SKILL_GAPS, dark=True).data
    other, llm = charts.llm_salary_by_experience_chart(LLM_BY_LEVEL, dark=True).data

    above, below = charts.ABOVE_BELOW_DARK
    assert list(bars.marker.color) == [above, above, below]
    assert (other.marker.color, llm.marker.color) == charts.SERIES_DARK[:2]


def test_dark_theme_uses_the_colors_tuned_for_a_dark_background():
    light = charts.salary_by_job_chart(BY_JOB).data[0].marker.color
    dark = charts.salary_by_job_chart(BY_JOB, dark=True).data[0].marker.color

    assert light == charts.SERIES_LIGHT[0]
    assert dark == charts.SERIES_DARK[0]
    assert light != dark
