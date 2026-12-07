"""Dashboard AI Jobs Market 2025–2026 — interface Streamlit.

Affichage uniquement : la connexion est dans db.py, les requêtes SQL dans queries.py.
Lancement : streamlit run app/app.py
"""

import logging

import db
import queries
import streamlit as st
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

NBSP = " "  # espace insécable : un nombre n'est jamais coupé en fin de ligne
NO_VALUE = "—"  # KPI sans valeur : aucune offre ne correspond aux filtres


def filter_key(name: str) -> str:
    """Clé du widget d'un filtre dans st.session_state."""
    return f"filter_{name}"


def reset_filters() -> None:
    for name in FILTER_LABELS:
        st.session_state[filter_key(name)] = []


def format_int(value: float) -> str:
    """Entier à la française : 194892.4 -> « 194 892 »."""
    return f"{value:,.0f}".replace(",", NBSP)


def format_usd(value: float) -> str:
    return f"{format_int(value)}{NBSP}$"


def format_score(value: float) -> str:
    """Score sur 100 à une décimale, virgule décimale : 87.46 -> « 87,5 / 100 »."""
    return f"{value:.1f}".replace(".", ",") + f"{NBSP}/{NBSP}100"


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

col_offres, col_moyen, col_median, col_demande = st.columns(4)
col_offres.metric("Offres", format_int(nb_offres))
col_moyen.metric(
    "Salaire annuel moyen", format_usd(kpi["salaire_moyen"]) if nb_offres else NO_VALUE
)
col_median.metric(
    "Salaire annuel médian", format_usd(kpi["salaire_median"]) if nb_offres else NO_VALUE
)
col_demande.metric(
    "Score de demande moyen", format_score(kpi["demand_score_moyen"]) if nb_offres else NO_VALUE
)

st.info("Graphiques et analyses : à venir.")
