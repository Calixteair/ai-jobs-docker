"""Graphiques du dashboard : fonctions pures DataFrame -> figure Plotly.

Aucune dépendance à Streamlit ni à la base : chaque fonction reçoit le résultat d'une
fonction de queries.py et renvoie une figure. Le module se teste seul ; l'affichage
(titres, colonnes, tableaux de données) reste dans app.py.

Règles communes :
- une seule série = une seule couleur ; la longueur de la barre porte déjà la valeur ;
- une couleur suit ce qu'elle désigne (un mode de travail garde la sienne quand un
  filtre en retire un autre), jamais son rang dans le résultat ;
- un seul axe de valeurs par graphique ; le détail (médiane, nombre d'offres) est dans
  l'infobulle et dans le tableau affiché sous le graphique.
"""

import pandas as pd
import plotly.graph_objects as go

# Trois premières teintes d'une palette catégorielle lisible par les daltoniens, dans un
# ordre fixe. Mêmes teintes dans les deux thèmes, ajustées au fond clair ou sombre.
SERIES_LIGHT = ("#257de0", "#f47230", "#00b894")  # bleu, orange, turquoise
SERIES_DARK = ("#338ced", "#e76624", "#00a888")
OTHER_COLOR = "#8a8a8a"  # valeur inattendue : gris neutre, jamais une teinte de série
LABEL_IN_FILL = "#ffffff"  # texte posé sur une couleur de série
# Écart à une référence : bleu au-dessus, rouge en dessous (deux teintes qui s'opposent)
ABOVE_BELOW_LIGHT = ("#257de0", "#ec4647")
ABOVE_BELOW_DARK = ("#338ced", "#eb6263")

# Ordre de l'ENUM remote_work (01_schema.sql), du plus présentiel au plus distant
REMOTE_WORK_ORDER = ("On-site", "Hybrid", "Fully Remote")

BAR_SLOT_PX = 26  # hauteur réservée à chaque barre horizontale (barre + espace)
SEGMENT_GAP = 0.6  # espace entre deux segments de la barre des modes de travail, en points de %


def series_colors(dark: bool) -> tuple[str, ...]:
    return SERIES_DARK if dark else SERIES_LIGHT


def _base_layout(fig: go.Figure, height: int) -> go.Figure:
    fig.update_layout(
        height=height,
        margin={"l": 0, "r": 16, "t": 8, "b": 0},
        separators=", ",  # virgule décimale, espace entre les milliers
        barcornerradius=4,  # extrémité arrondie côté valeur, droite côté axe
        showlegend=False,
        hoverlabel={"align": "left"},
    )
    # Graphiques en barres : le zoom n'apporte rien et se déclenche par erreur au glisser.
    # Étiquettes d'axe toujours horizontales, même quand la colonne est étroite.
    fig.update_xaxes(fixedrange=True, tickangle=0)
    fig.update_yaxes(fixedrange=True)
    return fig


def _ranked_bars(
    table: pd.DataFrame,
    label: str,
    value: str,
    hover: str,
    customdata: list[str],
    dark: bool,
    **xaxis,
) -> go.Figure:
    """Barres horizontales dans l'ordre du tableau (le premier en haut), une seule couleur."""
    fig = go.Figure(
        go.Bar(
            orientation="h",
            x=table[value],
            y=table[label],
            customdata=table[customdata],
            hovertemplate=hover + "<extra></extra>",
            marker_color=series_colors(dark)[0],
        )
    )
    _base_layout(fig, height=48 + BAR_SLOT_PX * len(table))
    fig.update_layout(bargap=0.3)
    # Peu de graduations : elles restent lisibles côte à côte dans une demi-largeur de page
    fig.update_xaxes(rangemode="tozero", nticks=4, **xaxis)
    # Plotly place la première catégorie en bas : on inverse pour lire de haut en bas
    fig.update_yaxes(autorange="reversed", ticksuffix="  ")
    return fig


SALARY_HOVER = (
    "<b>%{y}</b><br>"
    "Salaire moyen : %{customdata[0]:,.0f} $<br>"
    "Salaire médian : %{customdata[1]:,.0f} $<br>"
    "De %{customdata[2]:,.0f} $ à %{customdata[3]:,.0f} $<br>"
    "Offres : %{customdata[4]:,.0f}"
)
SALARY_DETAILS = ["salaire_moyen", "salaire_median", "salaire_min", "salaire_max", "nb_offres"]
# Axe des salaires en milliers (0, 100k, 200k…), sans unité répétée à chaque graduation :
# le texte au-dessus du graphique dit que ce sont des dollars, l'infobulle donne la valeur exacte.
SALARY_AXIS = {"tickformat": "~s"}


def salary_by_job_chart(table: pd.DataFrame, dark: bool = False) -> go.Figure:
    """Salaire annuel moyen par métier (résultat de queries.salary_by_job)."""
    return _ranked_bars(
        table, "metier", "salaire_moyen", SALARY_HOVER, SALARY_DETAILS, dark, **SALARY_AXIS
    )


def salary_by_country_chart(table: pd.DataFrame, dark: bool = False) -> go.Figure:
    """Salaire annuel moyen par pays (résultat de queries.salary_by_country)."""
    return _ranked_bars(
        table, "pays", "salaire_moyen", SALARY_HOVER, SALARY_DETAILS, dark, **SALARY_AXIS
    )


def top_skills_chart(table: pd.DataFrame, dark: bool = False) -> go.Figure:
    """Part des offres qui demandent chaque compétence (résultat de queries.top_skills)."""
    hover = "<b>%{y}</b><br>%{x:.1f} % des offres<br>Offres : %{customdata[0]:,.0f}"
    return _ranked_bars(
        table, "competence", "part_offres_pct", hover, ["nb_offres"], dark, ticksuffix=" %"
    )


def remote_work_chart(table: pd.DataFrame, dark: bool = False) -> go.Figure:
    """Répartition des offres par mode de travail (queries.remote_work_distribution).

    Une seule barre de 100 % découpée en segments, plutôt qu'un camembert : les parts se
    comparent sur une même ligne. Les segments suivent l'ordre On-site, Hybrid, Fully
    Remote et chaque mode garde sa couleur, quels que soient les filtres.
    """
    rows = table.set_index("mode_travail")
    colors = dict(zip(REMOTE_WORK_ORDER, series_colors(dark), strict=True))
    modes = [mode for mode in REMOTE_WORK_ORDER if mode in rows.index]
    modes += [mode for mode in rows.index if mode not in colors]

    fig = go.Figure()
    start = 0.0
    for mode in modes:
        share = float(rows.at[mode, "part_pct"])
        fig.add_bar(
            orientation="h",
            name=mode,
            y=["Offres"],
            # Segment raccourci de SEGMENT_GAP et centré : l'espace entre deux segments
            # est le fond de la page, pas une bordure.
            x=[max(share - SEGMENT_GAP, 0)],
            base=[start + SEGMENT_GAP / 2],
            width=[0.5],
            marker_color=colors.get(mode, OTHER_COLOR),
            text=[f"{share:.1f}".replace(".", ",") + " %"],
            textposition="inside",
            insidetextanchor="start",
            textfont={"color": LABEL_IN_FILL},
            customdata=[[rows.at[mode, "nb_offres"], share, rows.at[mode, "salaire_moyen"]]],
            hovertemplate=(
                f"<b>{mode}</b><br>"
                "%{customdata[1]:.1f} % des offres<br>"
                "Offres : %{customdata[0]:,.0f}<br>"
                "Salaire moyen : %{customdata[2]:,.0f} $<extra></extra>"
            ),
        )
        start += share

    _base_layout(fig, height=110)
    fig.update_layout(
        barmode="overlay",
        margin={"l": 0, "r": 0, "t": 36, "b": 0},
        showlegend=True,
        legend={
            "orientation": "h",
            "x": 0,
            "y": 1,
            "yanchor": "bottom",
            "traceorder": "normal",
            # Masquer un segment au clic fausserait une barre censée faire 100 %
            "itemclick": False,
            "itemdoubleclick": False,
        },
        # Un pourcentage qui ne tient pas dans son segment n'est pas affiché (ni réduit, ni coupé)
        uniformtext={"minsize": 12, "mode": "hide"},
    )
    fig.update_xaxes(visible=False, range=[0, 100])
    fig.update_yaxes(visible=False)
    return fig


def salary_by_experience_chart(table: pd.DataFrame, dark: bool = False) -> go.Figure:
    """Salaire moyen et médian par niveau d'expérience (queries.salary_by_experience).

    Deux colonnes par niveau, de Entry à Lead : l'écart entre moyenne et médiane montre
    si quelques salaires élevés tirent la moyenne vers le haut.
    """
    colors = series_colors(dark)
    fig = go.Figure()
    for name, column, color in (
        ("Salaire moyen", "salaire_moyen", colors[0]),
        ("Salaire médian", "salaire_median", colors[1]),
    ):
        fig.add_bar(
            name=name,
            x=table["niveau_experience"],
            y=table[column],
            marker_color=color,
            customdata=table[["nb_offres"]],
            hovertemplate=(
                "<b>%{x}</b><br>"
                f"{name} : " + "%{y:,.0f} $<br>"
                "Offres : %{customdata[0]:,.0f}<extra></extra>"
            ),
        )

    return _salary_columns_by_level(fig, list(table["niveau_experience"]))


def _salary_columns_by_level(fig: go.Figure, levels: list[str]) -> go.Figure:
    """Mise en page commune aux colonnes groupées par niveau d'expérience (deux séries)."""
    _base_layout(fig, height=380)
    fig.update_layout(
        barmode="group",
        bargap=0.35,
        bargroupgap=0.08,
        margin={"l": 0, "r": 0, "t": 44, "b": 0},
        showlegend=True,
        legend={"orientation": "h", "x": 0, "y": 1, "yanchor": "bottom", "traceorder": "normal"},
    )
    # L'ordre des niveaux vient de la requête (experience_rank), pas de l'alphabet.
    # « Entry (0-2 yrs) » sur deux lignes : les quatre étiquettes tiennent sans se pencher.
    fig.update_xaxes(
        categoryorder="array",
        categoryarray=levels,
        tickvals=levels,
        ticktext=[level.replace(" (", "<br>(") for level in levels],
    )
    fig.update_yaxes(rangemode="tozero", **SALARY_AXIS)
    return fig


# --------------------------------------------------------------------------- #
# Analyses originales
# --------------------------------------------------------------------------- #

# Nom et rang de couleur de chaque type de rôle : fixes, même si un filtre en retire un
ROLE_SERIES = {False: ("Autres rôles", 0), True: ("Rôles LLM", 1)}


def llm_salary_by_experience_chart(table: pd.DataFrame, dark: bool = False) -> go.Figure:
    """Salaire moyen des rôles LLM et des autres rôles, à niveau d'expérience égal.

    Entrée : queries.llm_vs_other_by_experience. Deux colonnes par niveau ; un niveau où
    un seul type de rôle existe n'en a qu'une.
    """
    colors = series_colors(dark)
    fig = go.Figure()
    for is_llm, (name, slot) in ROLE_SERIES.items():
        rows = table[table["role_llm"] == is_llm]
        if rows.empty:
            continue
        fig.add_bar(
            name=name,
            x=rows["niveau_experience"],
            y=rows["salaire_moyen"],
            marker_color=colors[slot],
            customdata=rows[["prime_ia_moyenne", "nb_offres"]],
            hovertemplate=(
                f"<b>{name}</b> — " + "%{x}<br>"
                "Salaire moyen : %{y:,.0f} $<br>"
                "Prime IA moyenne : %{customdata[0]:.1f} %<br>"
                "Offres : %{customdata[1]:,.0f}<extra></extra>"
            ),
        )
    # dict.fromkeys : niveaux sans doublon, dans l'ordre de la requête
    return _salary_columns_by_level(fig, list(dict.fromkeys(table["niveau_experience"])))


SKILLS_PER_SIDE = 8  # compétences tracées de chaque côté quand elles sont trop nombreuses


def skill_salary_gap_chart(
    table: pd.DataFrame, dark: bool = False, top: int = SKILLS_PER_SIDE
) -> go.Figure:
    """Écart au salaire moyen des offres, par compétence (queries.salary_by_skill).

    Barres de part et d'autre de zéro : à droite et en bleu, les compétences associées à
    un salaire au-dessus de la moyenne ; à gauche et en rouge, en dessous. Au-delà de
    2 × `top` compétences, seules les `top` premières et les `top` dernières sont tracées ;
    le tableau de données les donne toutes.
    """
    shown = table if len(table) <= 2 * top else pd.concat([table.head(top), table.tail(top)])
    above, below = ABOVE_BELOW_DARK if dark else ABOVE_BELOW_LIGHT
    fig = go.Figure(
        go.Bar(
            orientation="h",
            x=shown["ecart_pct"],
            y=shown["competence"],
            marker_color=[above if gap >= 0 else below for gap in shown["ecart_pct"]],
            customdata=shown[["salaire_moyen", "nb_offres"]],
            hovertemplate=(
                "<b>%{y}</b><br>"
                "%{x:+.1f} % par rapport au salaire moyen<br>"
                "Salaire moyen : %{customdata[0]:,.0f} $<br>"
                "Offres : %{customdata[1]:,.0f}<extra></extra>"
            ),
        )
    )
    _base_layout(fig, height=48 + BAR_SLOT_PX * len(shown))
    fig.update_layout(bargap=0.3)
    # La ligne du zéro est la référence : le salaire moyen des offres filtrées
    fig.update_xaxes(nticks=5, ticksuffix=" %", zeroline=True, zerolinewidth=1)
    fig.update_yaxes(autorange="reversed", ticksuffix="  ")
    return fig
