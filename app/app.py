"""Dashboard AI Jobs Market 2025–2026 — interface Streamlit.

Affichage uniquement : la connexion est dans db.py, les requêtes SQL dans queries.py,
les figures Plotly dans charts.py, le texte des analyses dans analyses.py, l'appel à la
gateway IA dans llm.py et le contexte envoyé au modèle dans assistant.py.
Les résultats des requêtes sont gardés en cache (st.cache_data).
Lancement : streamlit run app/app.py
"""

import logging
import time
from dataclasses import replace

import analyses
import assistant
import charts
import db
import llm
import pandas as pd
import queries
import streamlit as st
from formatting import (
    escape_markdown,
    format_count,
    format_int,
    format_period,
    format_score,
    format_usd,
)
from sqlalchemy.exc import SQLAlchemyError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
logger = logging.getLogger("app")  # __name__ vaudrait « __main__ » dans les logs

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


def show_text(text: str) -> None:
    """Texte Markdown où « $ » reste un dollar.

    Streamlit lit ce qui est entre deux « $ » comme une formule mathématique : tout texte
    de la page passe par ici, qu'il cite un montant aujourd'hui ou non.
    """
    st.markdown(text.replace("$", "\\$"))


def bullets(items: tuple) -> str:
    """Liste à puces Markdown, une puce par élément."""
    return "\n".join(f"- {item}" for item in items)


def show_reading(
    data: str, method: str, interpretation: str | None, no_result: str, caveats: tuple
) -> None:
    """Le texte d'une analyse, en quatre blocs séparés (issue #43).

    Ce qui vient des données, le calcul effectué, ce qu'on en conclut, et les réserves :
    le lecteur voit toujours à quel niveau se situe une phrase. `no_result` remplace
    l'interprétation quand les offres filtrées ne permettent aucune comparaison.
    """
    show_text(f"**Données.** {data}")
    show_text(f"**Traitement.** {method}")
    with st.container(border=True):
        show_text("**Interprétation**")
        show_text(no_result if interpretation is None else interpretation)
    show_text("**À lire avec prudence**\n" + bullets(caveats))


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


# Réponses de l'IA, gardées d'un affichage à l'autre : emplacement (« assistant », « kpi »,
# un graphique…) -> réponse. Chacune porte la signature (filtres, mode) pour laquelle elle a
# été générée : un clic ailleurs ne relance pas de génération, et une réponse n'est plus
# montrée quand les filtres ou le mode changent.
ANSWERS_KEY = "ai_answers"
# Résultat du filtre en langage naturel : filtres posés et par où la demande est passée
NL_FILTER_KEY = "nl_filter_result"
# Une réponse JSON de filtres tient en peu de jetons ; à température nulle, le modèle
# s'écarte moins de la liste des valeurs permises.
FILTER_MAX_TOKENS = 150
FILTER_TEMPERATURE = 0.0


def displayable(text: str) -> str:
    """Texte généré par le modèle (ou message d'erreur de la gateway), affiché tel quel.

    Rien n'est interprété : ni gras, ni lien, ni image (un lien ou une image glissés dans
    la réponse ne doivent pas s'afficher comme tels), ni formule entre deux « $ ».
    """
    return escape_markdown(text).replace("$", "\\$")


def via_caption(via: str) -> str:
    """Légende sous une réponse : par où elle est passée, et qu'elle peut se tromper."""
    return f"Réponse obtenue {displayable(via)}. Générée par un modèle : peut contenir des erreurs."


def show_answer(answer: dict) -> None:
    """Réponse gardée, réaffichée sans nouvelle génération."""
    show_text(f"**{escape_markdown(answer['title'])}**")
    with st.container(border=True):
        st.markdown(answer["text"])
    st.caption(via_caption(answer["via"]))


def ask_assistant(
    config: llm.LlmConfig, title: str, prompt: list, slot: str, signature: tuple
) -> None:
    """Génère une réponse en direct, puis la garde dans son emplacement.

    Une erreur de l'IA (absente, 503, 429, délai dépassé) s'affiche en message : jamais de
    trace d'erreur, et le reste de la page n'est pas touché.
    """
    show_text(f"**{escape_markdown(title)}**")
    stream = llm.ChatStream(config, prompt)
    started = time.perf_counter()
    try:
        with st.spinner("L'assistant rédige sa réponse…"), st.container(border=True):
            text = st.write_stream(displayable(chunk) for chunk in stream)
    except llm.LlmError as exc:
        logger.warning("Assistant IA (%s) : %s", slot, exc)
        st.error(displayable(str(exc)))
        return
    if not text:
        st.warning("Le modèle a renvoyé une réponse vide : réessayez.")
        return
    elapsed = time.perf_counter() - started
    logger.info("Assistant IA (%s) : réponse %s en %.1f s", slot, stream.via, elapsed)
    st.caption(via_caption(stream.via))
    answers = st.session_state.setdefault(ANSWERS_KEY, {})
    answers[slot] = {"signature": signature, "title": title, "text": text, "via": stream.via}


def stored_answer(slot: str, signature: tuple) -> dict | None:
    answer = st.session_state.get(ANSWERS_KEY, {}).get(slot)
    return answer if answer and answer["signature"] == signature else None


def ai_action(ai: dict, slot: str, label: str, title: str, prompt) -> None:
    """Un bouton de fonction IA : la génération ne part que sur un clic, jamais à l'affichage.

    `ai` regroupe la configuration (mode choisi compris) et la signature des réponses ;
    `prompt` construit les messages au moment du clic seulement.
    """
    if st.button(label, key=f"ai_{slot}", icon=":material/auto_awesome:"):
        try:
            messages = prompt()
        except llm.LlmError as exc:  # prompt système illisible
            st.error(displayable(str(exc)))
            return
        ask_assistant(ai["config"], title, messages, slot, ai["signature"])
    elif answer := stored_answer(slot, ai["signature"]):
        show_answer(answer)


def explain_chart(ai: dict | None, key: str, title: str, table: pd.DataFrame) -> None:
    """« Expliquer ce graphique » : le modèle ne reçoit que le tableau de ce graphique."""
    if ai is None or table.empty:
        return
    ai_action(
        ai,
        f"explain_{key}",
        "Expliquer ce graphique",
        f"Explication : {title}",
        lambda: assistant.messages(
            assistant.chart_context(ai["filters"], key, table), task=assistant.chart_task(title)
        ),
    )


def show_assistant(ai: dict, context: str) -> None:
    """Zone du bas : résumé de la sélection ou question libre, réponse dans un seul emplacement."""
    summarize = st.button("Résumer la sélection", key="assistant_summary")
    # Formulaire : taper la question ne relance pas la page, seul le bouton l'envoie
    with st.form("assistant_form"):
        question = st.text_area(
            "Une question sur ces résultats",
            max_chars=assistant.MAX_QUESTION_CHARS,
            placeholder="Ex. : quel pays paie le mieux les profils Senior ?",
            key="assistant_question",
        )
        asked = st.form_submit_button("Poser la question", key="assistant_ask")
    if asked and not question.strip():
        st.warning("Écrivez une question avant de l'envoyer.")
    elif summarize or asked:
        title = "Résumé de la sélection" if summarize else f"Question : {question.strip()}"
        try:
            prompt = assistant.messages(context, None if summarize else question)
        except llm.LlmError as exc:  # prompt système illisible
            st.error(displayable(str(exc)))
            return
        ask_assistant(ai["config"], title, prompt, "assistant", ai["signature"])
    elif answer := stored_answer("assistant", ai["signature"]):
        show_answer(answer)


def describe_selection(found: dict[str, list[str]]) -> str:
    return " ; ".join(
        f"{FILTER_LABELS[name]} = {', '.join(values)}" for name, values in found.items()
    )


def current_filters() -> dict[str, list[str]]:
    """Filtres cochés, lus dans st.session_state avant l'affichage des listes de choix."""
    return {
        name: st.session_state[filter_key(name)]
        for name in FILTER_LABELS
        if st.session_state.get(filter_key(name))
    }


def apply_natural_filter(config: llm.LlmConfig, request: str, options: dict) -> None:
    """Demande en langage naturel -> filtres cochés, valeurs de la base uniquement.

    Appelé avant les listes de choix : leurs valeurs peuvent encore être changées dans
    st.session_state. Les filtres non reconnus sont vidés : la demande remplace la sélection.
    """
    try:
        stream = llm.ChatStream(
            config,
            assistant.filter_messages(request, options),
            max_tokens=FILTER_MAX_TOKENS,
            temperature=FILTER_TEMPERATURE,
        )
        with st.spinner("Lecture de la demande…"):
            text = "".join(stream)
    except llm.LlmError as exc:
        logger.warning("Filtre en langage naturel : %s", exc)
        st.error(displayable(str(exc)))
        return
    found = assistant.parse_filters(text, options)
    logger.info("Filtre en langage naturel %s : %d filtre(s) reconnu(s)", stream.via, len(found))
    if not found:
        st.warning(
            "Je n'ai pas compris la demande : aucun filtre reconnu. Reformulez-la, ou "
            "choisissez les filtres ci-dessous."
        )
        st.caption(via_caption(stream.via))
        return
    for name in FILTER_LABELS:
        st.session_state[filter_key(name)] = found.get(name, [])
    st.session_state[NL_FILTER_KEY] = {"found": found, "via": stream.via}


def natural_filter(config: llm.LlmConfig, options: dict) -> None:
    """Champ « Filtrer en langage naturel », au-dessus des listes de choix."""
    with st.form("nl_filter_form"):
        request = st.text_input(
            "Filtrer en langage naturel",
            max_chars=assistant.MAX_REQUEST_CHARS,
            placeholder="Ex. : postes seniors en France en télétravail",
            key="nl_filter_request",
        )
        sent = st.form_submit_button(
            "Appliquer", key="nl_filter_apply", icon=":material/auto_awesome:"
        )
    if sent and not request.strip():
        st.warning("Écrivez une demande avant de l'envoyer.")
    elif sent:
        apply_natural_filter(config, request, options)
    # Résultat montré tant que les filtres sont ceux qu'il a posés
    result = st.session_state.get(NL_FILTER_KEY)
    if result and result["found"] == current_filters():
        st.success("Filtres appliqués : " + displayable(describe_selection(result["found"])))
        st.caption(via_caption(result["via"]))


@st.cache_data(ttl=10, show_spinner=False)
def backends_status(_config: llm.LlmConfig, gateway_url: str) -> llm.BackendsStatus | None:
    """État des deux backends, gardé dix secondes ; None si la gateway ne répond pas.

    Clé de cache : l'adresse de la gateway. Une gateway absente ne coûte donc qu'un essai
    de connexion toutes les dix secondes, pas un par clic.
    """
    try:
        return llm.fetch_status(_config)
    except llm.LlmError:
        return None


def status_lines(status: llm.BackendsStatus) -> list[str]:
    ollama = ":green[disponible]" if status.ollama_available else ":red[indisponible]"
    lines = [f"Ollama : {ollama} ({displayable(status.ollama_model)})"]
    if status.openrouter_configured:
        limit = f", {status.openrouter_rpm} requêtes/min au plus" if status.openrouter_rpm else ""
        lines.append(
            f"OpenRouter : :green[disponible] ({displayable(status.openrouter_model)}{limit})"
        )
    else:
        lines.append("OpenRouter : :gray[non configuré]")
    return lines


def choose_mode(config: llm.LlmConfig) -> llm.LlmConfig:
    """Choix du backend par l'utilisateur, avec l'état des deux, dans la barre latérale.

    Le mode choisi vaut pour toutes les fonctions IA de la page. Défaut : LLM_MODE.
    """
    mode = st.radio(
        "Modèle utilisé",
        llm.MODES,
        index=llm.MODES.index(config.mode),
        format_func=llm.MODE_LABELS.get,
        key="llm_mode",
        help="Le secours passe par OpenRouter seulement si Ollama ne répond pas.",
    )
    status = backends_status(config, config.gateway_url)
    if status is None:
        st.caption("État des modèles inconnu : gateway IA injoignable.")
    else:
        st.caption("  \n".join(status_lines(status)))
        if not status.usable(mode):
            st.warning(llm.UNAVAILABLE[mode])
    return replace(config, mode=mode)


# --------------------------------------------------------------------------- #
# Connexion et cache
# --------------------------------------------------------------------------- #

# Cache des résultats des requêtes (issue #32).
# Les données ne changent pas pendant que l'application tourne : elles sont importées une
# seule fois, à l'initialisation de la base, et l'application ne fait que lire. Un résultat
# reste donc juste longtemps. Le TTL de dix minutes est un garde-fou : si la base est
# réimportée sans que l'application redémarre (make db-reset, nouvelle image), un ancien
# résultat disparaît au plus tard dix minutes après. C'est aussi assez long pour qu'une
# démonstration, où l'on revient souvent sur les mêmes filtres, ne relance pas les requêtes.
CACHE_TTL_S = 600
# Les filtres se combinent : le nombre de résultats possibles est très grand, on borne la mémoire.
CACHE_MAX_ENTRIES = 500

DISCONNECTED = "Base non connectée"  # état affiché dans la barre latérale quand la base manque
DB_ADVICE = (
    "L'application reste disponible. Vérifiez que le service `db` est démarré "
    "(`docker compose ps`, `docker compose logs db`), puis réessayez."
)


@st.cache_resource(show_spinner="Connexion à la base de données…")
def get_connection():
    # Une exception n'est pas mise en cache : la connexion est retentée au prochain affichage.
    return db.connect()


@st.cache_data(ttl=CACHE_TTL_S, max_entries=CACHE_MAX_ENTRIES, show_spinner=False)
def run_query(_engine, _query, name: str, *args):
    """Résultat de `_query`, une fonction de queries.py, gardé en cache.

    Clé de cache : le nom de la fonction et ses arguments, donc les filtres (un objet
    queries.Filters) et, selon la requête, une limite ou un seuil. `_engine` et `_query`
    n'en font pas partie (le tiret bas les retire de la clé) : la connexion utilisée ne
    change pas le résultat, et la fonction est déjà désignée par son nom.
    Une requête qui échoue n'est pas mise en cache.
    """
    started = time.perf_counter()
    with _engine.connect() as conn:
        result = _query(conn, *args)
    # Une ligne par requête réellement envoyée à MySQL : absente quand le cache a répondu
    logger.info("Requête %s exécutée en %.0f ms", name, 1000 * (time.perf_counter() - started))
    return result


def forget_connection() -> None:
    """Oublie la connexion et les résultats en cache : tout sera relu à la reconnexion.

    Après une coupure, la base a pu être réinitialisée : un résultat d'avant la coupure
    ne doit pas être réaffiché comme s'il venait d'elle.
    """
    get_connection.clear()
    run_query.clear()


def stop_on_database_error(title: str, detail: str) -> None:
    """Message lisible et bouton « Réessayer », puis arrêt du script (issue #31).

    Jamais de trace d'erreur brute. L'application reste disponible : un clic sur le bouton
    relance le script, donc la connexion.
    """
    connection_status.error(DISCONNECTED)
    st.error(f"**{title}** {detail}\n\n{DB_ADVICE}")
    st.button("Réessayer")
    st.stop()


st.title("Marché de l'emploi IA 2025–2026")
st.caption("Projet Docker 4A — Streamlit + MySQL, orchestrés par Docker Compose")

# État de la connexion (issue #27), tout en haut de la barre latérale pour être visible dès
# l'ouverture. Un seul emplacement : « Base connectée » y est remplacé par « Base non
# connectée » si la base lâche plus bas dans le script, jamais les deux à la fois.
connection_status = st.sidebar.empty()

try:
    engine, config = get_connection()
except db.DatabaseConfigError as exc:
    # Pas de bouton « Réessayer » : il faut corriger la configuration et redémarrer le service
    logger.error("Configuration de la base invalide : %s", exc)
    connection_status.error(DISCONNECTED)
    st.error(f"**Configuration incomplète.** {exc}")
    st.stop()
except db.DatabaseUnavailable as exc:
    logger.error("Base indisponible : %s", exc)
    stop_on_database_error("Base de données injoignable.", str(exc))

# La connexion est gardée d'un affichage à l'autre et les résultats sont en cache : sans ce
# contrôle (un SELECT 1), la page afficherait encore « Base connectée » et d'anciens
# résultats après un arrêt de MySQL.
if not db.is_alive(engine):
    logger.error("La base ne répond plus : connexion et cache oubliés")
    forget_connection()
    stop_on_database_error("Base de données injoignable.", "Elle ne répond plus.")


def read(query, *args):
    """Résultat d'une fonction de queries.py, lu dans le cache ou dans la base.

    Si la base lâche en cours de route (arrêt de MySQL, tables absentes), la page affiche
    un message et s'arrête proprement au lieu d'une trace d'erreur.
    """
    try:
        return run_query(engine, query, query.__name__, *args)
    except SQLAlchemyError as exc:
        # exc.orig = erreur du pilote, sans la requête ni les paramètres
        logger.error("Lecture des données impossible : %s", getattr(exc, "orig", None) or exc)
        forget_connection()
        stop_on_database_error(
            "Lecture des données impossible.", "La base ne répond plus ou n'est pas initialisée."
        )


# --------------------------------------------------------------------------- #
# Barre latérale : état de la connexion, puis filtres (issue #28)
# --------------------------------------------------------------------------- #

options = read(queries.filter_options)

# La base a répondu et ses tables sont lisibles
with connection_status.container():
    st.success(f"Base connectée — MySQL {db.server_version(engine)}")
    st.caption(f"{config.host}:{config.port} · base `{config.database}`")

# Deux emplacements : les filtres en haut, l'assistant IA en dessous. L'assistant est rempli
# d'abord, car le filtre en langage naturel a besoin du mode choisi.
filters_box = st.sidebar.container()
ai_box = st.sidebar.container()

try:
    llm_config = llm.load_config()
except llm.LlmError as exc:
    llm_config = None
    llm_config_error = str(exc)

with ai_box:
    st.header("Assistant IA")
    if llm_config is None:
        st.caption("Assistant IA mal configuré : voir en bas de page.")
    elif not llm_config.enabled:
        st.caption("Assistant IA désactivé.")
    else:
        # Mode choisi par l'utilisateur : vaut pour toutes les fonctions IA de la page
        llm_config = choose_mode(llm_config)
ai_ready = llm_config is not None and llm_config.enabled

with filters_box:
    st.header("Filtres")
    st.caption("Un filtre laissé vide ne restreint rien. Les filtres se combinent entre eux.")
    if ai_ready:
        natural_filter(llm_config, options)
    selection = {
        name: st.multiselect(label, options[name], key=filter_key(name), placeholder="Tous")
        for name, label in FILTER_LABELS.items()
    }
    st.button("Réinitialiser les filtres", on_click=reset_filters, key="reset_filters")
# Valeurs triées : « USA puis France » et « France puis USA » désignent les mêmes offres et
# doivent donner la même clé de cache.
filters = queries.Filters(**{name: sorted(values) for name, values in selection.items()})
active_filters = {FILTER_LABELS[name]: values for name, values in selection.items() if values}
# Tout ce dont les fonctions IA ont besoin ; None = IA désactivée ou mal configurée.
# Une réponse gardée n'est réaffichée que pour la même signature (mêmes filtres, même mode).
ai = (
    {"config": llm_config, "filters": active_filters, "signature": (filters, llm_config.mode)}
    if ai_ready
    else None
)

# --------------------------------------------------------------------------- #
# Présentation (issue #27) : contexte, source et limites du dataset
# --------------------------------------------------------------------------- #

overview = read(queries.dataset_overview).iloc[0]
period = (
    f" publiées de {format_period(overview['periode_debut'])} "
    f"à {format_period(overview['periode_fin'])}"
    if overview["nb_offres"]
    else ""
)

show_text(
    "**Contexte.** Cette application analyse des offres d'emploi liées à l'intelligence "
    "artificielle : métiers, salaires, localisation, télétravail, compétences demandées et "
    "niveau de demande. C'est le rendu du projet Docker 4A : ce tableau de bord (Streamlit) "
    "et sa base de données (MySQL) sont deux services lancés par Docker Compose."
)
show_text(
    "**Source.** Dataset *AI Jobs Market 2025–2026* du sujet (fichier "
    "`ai_jobs_market_2025_2026.csv`, 25 colonnes). Le fichier est nettoyé, puis importé dans "
    "MySQL au premier démarrage de la base ; cette page ne lit que la base, jamais le "
    "fichier. La base contient "
    f"**{format_count(overview['nb_offres'], 'offre', 'offres')}**{period} : "
    f"{format_count(overview['nb_metiers'], 'métier', 'métiers')}, "
    f"{format_count(overview['nb_pays'], 'pays', 'pays')} (« Global » compris) et "
    f"{format_count(overview['nb_competences'], 'compétence', 'compétences')}."
)
show_text("**Limites du dataset.**\n" + bullets(analyses.DATASET_LIMITS))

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

if ai and nb_offres:
    left, right = st.columns(2, gap="large")
    with left:
        ai_action(
            ai,
            "kpi",
            "Ce qu'il faut retenir",
            "Ce qu'il faut retenir",
            lambda: assistant.messages(
                assistant.kpi_context(active_filters, kpi), task=assistant.KEY_FACTS_TASK
            ),
        )
    if active_filters:
        with right:
            # Indicateurs sans filtre : une requête de plus, en cache comme les autres
            ai_action(
                ai,
                "compare",
                "Comparer au marché entier",
                "La sélection face au marché entier",
                lambda: assistant.messages(
                    assistant.compare_context(
                        active_filters, kpi, read(queries.kpis, queries.Filters()).iloc[0]
                    ),
                    task=assistant.COMPARE_TASK,
                ),
            )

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
        explain_chart(ai, "by_job", "Quels métiers paient le plus ?", by_job)
    with right:
        show_chart(
            "Où les salaires sont-ils les plus élevés ?",
            "Salaire annuel moyen par pays. « Global » regroupe les offres sans pays.",
            charts.salary_by_country_chart(by_country, dark),
            by_country,
            {"pays": "Pays"} | SALARY_COLUMNS,
        )
        explain_chart(ai, "by_country", "Où les salaires sont-ils les plus élevés ?", by_country)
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
        explain_chart(ai, "remote_work", "Sur site, hybride ou à distance ?", remote_work)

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
        explain_chart(ai, "skills", "Quelles compétences sont les plus demandées ?", skills)
    with right:
        show_chart(
            "Combien l'expérience rapporte-t-elle ?",
            "Salaire annuel moyen et médian par niveau d'expérience, de Entry à Lead.",
            charts.salary_by_experience_chart(by_experience, dark),
            by_experience,
            {"niveau_experience": "Niveau d'expérience"} | SALARY_COLUMNS,
        )
        explain_chart(ai, "by_experience", "Combien l'expérience rapporte-t-elle ?", by_experience)

# --------------------------------------------------------------------------- #
# Analyses originales (issues #41, #42, #43) : une question, puis ce qui vient des
# données, le calcul effectué et ce qu'on en conclut, toujours dans cet ordre
# --------------------------------------------------------------------------- #

if nb_offres:
    llm_overall = read(queries.llm_vs_other, filters)
    llm_by_level = read(queries.llm_vs_other_by_experience, filters)
    min_skill_offers = analyses.skill_threshold(nb_offres)
    by_skill = read(queries.salary_by_skill, filters, min_skill_offers)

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
    llm_overall_named = llm_overall.assign(type_role=llm_overall["role_llm"].map(role_names))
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
        explain_chart(ai, "llm", question, llm_overall_named)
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
        explain_chart(ai, "by_skill", question, by_skill)
    with right:
        show_reading(
            data=(
                "Table de liaison `job_skills` (une ligne par offre et par compétence), jointe "
                f"aux offres retenues par les filtres ({format_int(nb_offres)}). Seules les "
                f"compétences demandées par au moins {min_skill_offers} offres sont gardées : "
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
                f"Moins de deux compétences sont demandées par au moins {min_skill_offers} "
                "offres retenues : il n'y a rien à comparer."
            ),
            caveats=analyses.SKILL_CAVEATS,
        )

    show_text("**Limites communes aux deux analyses**\n" + bullets(analyses.ANALYSIS_LIMITS))

# --------------------------------------------------------------------------- #
# Assistant IA (issues #76, #77) : résumé et questions sur les résultats ci-dessus
# --------------------------------------------------------------------------- #

st.subheader("Assistant IA")
st.caption(
    "Réponse générée par un modèle de langage, peut contenir des erreurs : vérifiez les "
    "chiffres dans les graphiques et tableaux ci-dessus. Le modèle ne lit que les résultats "
    "affichés pour les filtres actifs ; il n'interroge jamais la base."
)
if llm_config is None:
    st.warning(f"**Assistant IA mal configuré.** {displayable(llm_config_error)}")
elif not llm_config.enabled:
    # Aucune requête vers la gateway (AI_ENABLED=false)
    st.info("Assistant IA désactivé. Le reste du tableau de bord n'est pas concerné.")
elif not nb_offres:
    st.info("Aucune offre ne correspond aux filtres : il n'y a rien à résumer.")
else:
    results = {
        "by_job": by_job,
        "by_country": by_country,
        "remote_work": remote_work,
        "skills": skills,
        "by_experience": by_experience,
        "llm": llm_overall_named,
        "by_skill": by_skill,
    }
    show_assistant(ai, assistant.build_context(active_filters, kpi, results))

# Une ligne par affichage complet, après les lignes « Requête … » des requêtes réellement
# envoyées à MySQL : si elle est seule, toute la page est venue du cache.
logger.info("Page affichée : %d offre(s), filtres : %s", nb_offres, active_filters or "aucun")
