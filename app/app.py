"""Dashboard AI Jobs Market 2025–2026 — interface Streamlit.

Affichage uniquement : la connexion est dans db.py, les requêtes SQL dans queries.py,
les figures Plotly dans charts.py, le texte des analyses dans analyses.py.
Lancement : streamlit run app/app.py
"""

import logging

import analyses
import charts
import db
import pandas as pd
import queries
import streamlit as st
from formatting import format_count, format_int, format_score, format_usd
from sqlalchemy.exc import SQLAlchemyError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
logger = logging.getLogger(__name__)

st.set_page_config(page_title="AI Jobs Market 2025–2026", page_icon="📊", layout="wide")

# Filtres de la barre latérale : champ de queries.Filters -> libellé affiché.
# Les valeurs proposées sont lues dans la base (queries.filter_options), jamais codées ici.
FILTER_LABELS = {
    "countries": "Pays",
    "experience_levels": "Niveau d'expérience",
    "industries": "Secteur",
    "remote_work": "Mode de travail",
    "job_categories": "Catégorie de métier",
    "job_titles": "Métier",
}

NO_VALUE = "—"  # KPI sans valeur : aucune offre ne correspond aux filtres


def filter_key(name: str) -> str:
    """Clé du widget d'un filtre dans st.session_state."""
    return f"filter_{name}"


def reset_filters() -> None:
    for name in FILTER_LABELS:
        st.session_state[filter_key(name)] = []


def dark_theme() -> bool:
    """Thème de la page ; clair tant que le navigateur ne l'a pas indiqué."""
    return getattr(st.context.theme, "type", None) == "dark"


# Colonnes des tableaux affichés sous les graphiques : nom dans queries.py -> en-tête
SALARY_COLUMNS = {
    "nb_offres": "Offres",
    "salaire_moyen": "Salaire moyen ($)",
    "salaire_median": "Salaire médian ($)",
    "salaire_min": "Salaire min ($)",
    "salaire_max": "Salaire max ($)",
}
ONE_DECIMAL = {"prime_ia_moyenne", "demand_score_moyen"}  # colonnes affichées à une décimale
PLOTLY_CONFIG = {"displayModeBar": False}  # pas de barre d'outils au survol


def show_reading(
    data: str, method: str, interpretation: str | None, no_result: str, caveats: tuple
) -> None:
    """Le texte d'une analyse, en quatre blocs séparés (issue #43).

    Ce qui vient des données, le calcul effectué, ce qu'on en conclut, et les réserves :
    le lecteur voit toujours à quel niveau se situe une phrase. `no_result` remplace
    l'interprétation quand les offres filtrées ne permettent aucune comparaison.
    """
    st.markdown(f"**Données.** {data}")
    st.markdown(f"**Traitement.** {method}")
    with st.container(border=True):
        st.markdown("**Interprétation**")
        # « \$ » : sans cela Streamlit lit ce qui est entre deux « $ » comme une formule
        st.markdown(no_result if interpretation is None else interpretation.replace("$", "\\$"))
    st.markdown("**À lire avec prudence**\n" + "\n".join(f"- {caveat}" for caveat in caveats))


def show_chart(title: str, caption: str, figure, table: pd.DataFrame, columns: dict) -> None:
    """Un graphique sous son titre (voir show_figure)."""
    st.markdown(f"#### {title}")
    show_figure(title, caption, figure, table, columns)


def show_figure(title: str, caption: str, figure, table: pd.DataFrame, columns: dict) -> None:
    """Un graphique avec sa légende et son tableau de données repliable.

    Le tableau donne les mêmes valeurs que le graphique : rien n'est lisible seulement
    au survol. `columns` choisit les colonnes du tableau et leur en-tête ; `title` sert
    de texte de remplacement au graphique.
    """
    st.caption(caption)
    if table.empty:
        st.info("Aucune donnée à afficher pour ces filtres.")
        return
    st.plotly_chart(figure, width="stretch", config=PLOTLY_CONFIG, alt=f"{title}. {caption}")
    with st.expander("Voir les données"):
        # Salaires à l'unité, pourcentages et scores à une décimale : arrondir relève de l'affichage
        decimals = {
            name: 1 if name in ONE_DECIMAL or name.endswith("_pct") else 0 for name in columns
        }
        shown = table[list(columns)].round(decimals).rename(columns=columns)
        numeric = shown.select_dtypes("number").columns
        st.dataframe(
            shown,
            hide_index=True,
            column_config={
                name: st.column_config.NumberColumn(format="localized") for name in numeric
            },
        )


@st.cache_resource(show_spinner="Connexion à la base de données…")
def get_connection():
    # Une exception n'est pas mise en cache : la connexion est retentée au prochain affichage.
    return db.connect()


st.title("Marché de l'emploi IA 2025–2026")
st.caption("Projet Docker 4A — Streamlit + MySQL, orchestrés par Docker Compose")

try:
    engine, config = get_connection()
except db.DatabaseConfigError as exc:
    logger.error("Configuration de la base invalide : %s", exc)
    st.error(f"**Configuration incomplète.** {exc}")
    st.stop()
except db.DatabaseUnavailable as exc:
    logger.error("Base indisponible : %s", exc)
    st.error(
        f"**Base de données injoignable.** {exc}\n\n"
        "L'application reste disponible. Vérifiez que le service `db` est démarré "
        "(`docker compose ps`, `docker compose logs db`), puis réessayez."
    )
    st.button("Réessayer")  # un clic relance le script, donc la connexion
    st.stop()


def read(query, *args):
    """Exécute une fonction de queries.py sur une connexion du pool.

    Si la base lâche en cours de route (arrêt de MySQL, tables absentes), la page affiche
    un message et s'arrête proprement au lieu d'une trace d'erreur.
    """
    try:
        with engine.connect() as conn:
            return query(conn, *args)
    except SQLAlchemyError as exc:
        # exc.orig = erreur du pilote, sans la requête ni les paramètres
        logger.error("Lecture des données impossible : %s", getattr(exc, "orig", None) or exc)
        get_connection.clear()  # la connexion sera refaite au prochain affichage
        st.error(
            "**Lecture des données impossible.** La base ne répond plus ou n'est pas "
            "initialisée. Vérifiez le service `db` (`docker compose ps`, "
            "`docker compose logs db`), puis réessayez."
        )
        st.button("Réessayer")
        st.stop()


# --------------------------------------------------------------------------- #
# Barre latérale : filtres (issue #28), puis état de la connexion
# --------------------------------------------------------------------------- #

options = read(queries.filter_options)

st.sidebar.header("Filtres")
st.sidebar.caption("Un filtre laissé vide ne restreint rien. Les filtres se combinent entre eux.")
selection = {
    name: st.sidebar.multiselect(label, options[name], key=filter_key(name), placeholder="Tous")
    for name, label in FILTER_LABELS.items()
}
filters = queries.Filters(**selection)
st.sidebar.button("Réinitialiser les filtres", on_click=reset_filters)

st.sidebar.divider()
st.sidebar.success(f"Base connectée — MySQL {db.server_version(engine)}")
st.sidebar.caption(f"{config.host}:{config.port} · base `{config.database}`")

# --------------------------------------------------------------------------- #
# Présentation
# --------------------------------------------------------------------------- #

st.markdown(
    """
Cette application analyse **1 500 offres d'emploi** liées à l'intelligence artificielle
(dataset *AI Jobs Market 2025–2026*) : métiers, salaires, localisation, télétravail,
compétences demandées et niveau de demande.

Les données sont lues dans la base MySQL ; le fichier CSV ne sert qu'à l'import initial.

> Le dataset est un support pédagogique : les résultats ne constituent pas un recensement
> exhaustif du marché réel.
"""
)

# --------------------------------------------------------------------------- #
# Indicateurs clés (issue #29) : calculés par MySQL sur les offres filtrées
# --------------------------------------------------------------------------- #

kpi = read(queries.kpis, filters).iloc[0]
nb_offres = int(kpi["nb_offres"])

st.subheader("Indicateurs clés")
if nb_offres == 0:
    # Les trois moyennes valent NaN : on n'affiche pas de nombre plutôt qu'un zéro trompeur
    st.warning(
        "Aucune offre ne correspond aux filtres sélectionnés. "
        "Retirez un filtre ou réinitialisez-les."
    )

kpi_values = {
    "Offres": format_int(nb_offres),
    "Salaire annuel moyen": format_usd(kpi["salaire_moyen"]) if nb_offres else NO_VALUE,
    "Salaire annuel médian": format_usd(kpi["salaire_median"]) if nb_offres else NO_VALUE,
    "Score de demande moyen": format_score(kpi["demand_score_moyen"]) if nb_offres else NO_VALUE,
}
# Rangée qui passe à la ligne sur un écran étroit : chaque indicateur garde sa largeur,
# au lieu de quatre colonnes égales qui tronquent les nombres (« 194 8… »).
with st.container(horizontal=True, wrap=True, horizontal_alignment="distribute", gap="medium"):
    for label, value in kpi_values.items():
        st.metric(label, value, width="content")

# --------------------------------------------------------------------------- #
# Visualisations (issue #30) : cinq graphiques, tous recalculés sur les offres filtrées
# --------------------------------------------------------------------------- #

if nb_offres:
    dark = dark_theme()
    by_job = read(queries.salary_by_job, filters)
    by_country = read(queries.salary_by_country, filters)
    remote_work = read(queries.remote_work_distribution, filters)
    skills = read(queries.top_skills, filters)
    by_experience = read(queries.salary_by_experience, filters)

    st.subheader("Visualisations")
    st.caption(
        "Salaires annuels en dollars. Survolez un graphique pour le détail ; "
        "« Voir les données » affiche les mêmes valeurs en tableau."
    )

    left, right = st.columns(2, gap="large")
    with left:
        show_chart(
            "Quels métiers paient le plus ?",
            "Salaire annuel moyen par métier, du mieux au moins payé.",
            charts.salary_by_job_chart(by_job, dark),
            by_job,
            {"metier": "Métier"} | SALARY_COLUMNS,
        )
    with right:
        show_chart(
            "Où les salaires sont-ils les plus élevés ?",
            "Salaire annuel moyen par pays. « Global » regroupe les offres sans pays.",
            charts.salary_by_country_chart(by_country, dark),
            by_country,
            {"pays": "Pays"} | SALARY_COLUMNS,
        )
        show_chart(
            "Sur site, hybride ou à distance ?",
            "Part des offres par mode de travail.",
            charts.remote_work_chart(remote_work, dark),
            remote_work,
            {
                "mode_travail": "Mode de travail",
                "nb_offres": "Offres",
                "part_pct": "Part des offres (%)",
                "salaire_moyen": "Salaire moyen ($)",
            },
        )

    left, right = st.columns(2, gap="large")
    with left:
        show_chart(
            "Quelles compétences sont les plus demandées ?",
            "Part des offres qui demandent chaque compétence (les 15 premières).",
            charts.top_skills_chart(skills, dark),
            skills,
            {
                "competence": "Compétence",
                "nb_offres": "Offres",
                "part_offres_pct": "Part des offres (%)",
            },
        )
    with right:
        show_chart(
            "Combien l'expérience rapporte-t-elle ?",
            "Salaire annuel moyen et médian par niveau d'expérience, de Entry à Lead.",
            charts.salary_by_experience_chart(by_experience, dark),
            by_experience,
            {"niveau_experience": "Niveau d'expérience"} | SALARY_COLUMNS,
        )

# --------------------------------------------------------------------------- #
# Analyses originales (issues #41, #42, #43) : une question, puis ce qui vient des
# données, le calcul effectué et ce qu'on en conclut, toujours dans cet ordre
# --------------------------------------------------------------------------- #

if nb_offres:
    llm_overall = read(queries.llm_vs_other, filters)
    llm_by_level = read(queries.llm_vs_other_by_experience, filters)
    skill_threshold = analyses.skill_threshold(nb_offres)
    by_skill = read(queries.salary_by_skill, filters, skill_threshold)

    st.subheader("Analyses originales")
    st.caption(
        "Deux questions que les graphiques ci-dessus ne tranchent pas. Chaque analyse sépare "
        "les données utilisées, le calcul effectué et ce qu'on peut en conclure. "
        "Elles suivent les filtres, comme le reste de la page."
    )

    # Analyse n°1 (issue #41)
    question = "1. Les rôles LLM sont-ils mieux payés que les autres ?"
    nb_llm = int(llm_overall.loc[llm_overall["role_llm"], "nb_offres"].sum())
    role_names = {is_llm: name for is_llm, (name, _) in charts.ROLE_SERIES.items()}
    st.markdown(f"#### {question}")
    left, right = st.columns(2, gap="large")
    with left:
        show_figure(
            question,
            "Salaire annuel moyen des rôles LLM et des autres rôles, à niveau d'expérience égal.",
            charts.llm_salary_by_experience_chart(llm_by_level, dark),
            llm_by_level.assign(type_role=llm_by_level["role_llm"].map(role_names)),
            {
                "niveau_experience": "Niveau d'expérience",
                "type_role": "Type de rôle",
                "nb_offres": "Offres",
                "salaire_moyen": "Salaire moyen ($)",
                "prime_ia_moyenne": "Prime IA moyenne (%)",
            },
        )
    with right:
        show_reading(
            data=(
                f"{format_count(nb_offres, 'offre retenue', 'offres retenues')} par les filtres, "
                f"dont {format_count(nb_llm, 'rôle LLM', 'rôles LLM')} (colonne `is_llm_role`). "
                "Mesures : `annual_salary_usd`, `ai_salary_premium_pct` et `experience_level`."
            ),
            method=(
                "Moyenne du salaire annuel et de la prime IA par type de rôle, puis par niveau "
                "d'expérience (`GROUP BY` exécuté par MySQL). Écart = (moyenne des rôles LLM "
                "− moyenne des autres rôles) / moyenne des autres rôles."
            ),
            interpretation=analyses.llm_interpretation(llm_overall, llm_by_level),
            no_result=(
                "Les offres retenues ne contiennent qu'un seul type de rôle : "
                "il n'y a rien à comparer."
            ),
            caveats=analyses.LLM_CAVEATS,
        )

    # Analyse n°2 (issue #42)
    question = "2. Quelles compétences vont avec les meilleurs salaires ?"
    st.markdown(f"#### {question}")
    left, right = st.columns(2, gap="large")
    with left:
        show_figure(
            question,
            "Écart entre le salaire moyen des offres qui demandent la compétence et le salaire "
            "moyen de toutes les offres retenues : à droite en bleu au-dessus, à gauche en "
            "rouge en dessous.",
            charts.skill_salary_gap_chart(by_skill, dark),
            by_skill,
            {
                "competence": "Compétence",
                "nb_offres": "Offres",
                "salaire_moyen": "Salaire moyen ($)",
                "ecart_pct": "Écart à la moyenne (%)",
            },
        )
    with right:
        show_reading(
            data=(
                "Table de liaison `job_skills` (une ligne par offre et par compétence), jointe "
                f"aux offres retenues par les filtres ({format_int(nb_offres)}). Seules les "
                f"compétences demandées par au moins {skill_threshold} offres sont gardées : "
                f"il en reste {len(by_skill)}."
            ),
            method=(
                "Salaire moyen des offres qui demandent la compétence, comparé au salaire moyen "
                "de toutes les offres retenues. Écart = (moyenne de la compétence − moyenne "
                f"générale) / moyenne générale. Au-delà de {2 * charts.SKILLS_PER_SIDE} "
                f"compétences, le graphique ne trace que les {charts.SKILLS_PER_SIDE} écarts les "
                f"plus hauts et les {charts.SKILLS_PER_SIDE} plus bas ; le tableau les donne tous."
            ),
            interpretation=analyses.skills_interpretation(by_skill, kpi["salaire_moyen"]),
            no_result=(
                f"Moins de deux compétences sont demandées par au moins {skill_threshold} "
                "offres retenues : il n'y a rien à comparer."
            ),
            caveats=analyses.SKILL_CAVEATS,
        )

    st.markdown(
        "**Limites communes aux deux analyses**\n"
        + "\n".join(f"- {limit}" for limit in analyses.DATASET_LIMITS)
    )
