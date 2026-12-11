# IA intégrée au dashboard

Ce document détaille les choix de conception de l'IA du dashboard. Le rapport n'en garde qu'un résumé (section E2) ;
l'utilisation et la configuration sont dans le [README §5](../README.md#5-ia-dans-le-dashboard-gateway-llm).

## 1. Fonctions

L'IA est **facultative** et ne se déclenche que sur un clic : sans elle, le dashboard est identique.

| Où | Fonction | Contexte envoyé au modèle |
|---|---|---|
| Barre latérale | Filtrer en langage naturel | La demande et les valeurs possibles des filtres |
| Sous les indicateurs | Ce qu'il faut retenir ; Comparer au marché entier | Les indicateurs (et ceux de toutes les offres) |
| Sous chaque graphique | Expliquer ce graphique | Les lignes tracées par ce graphique |
| Bas de page | Résumer la sélection, poser une question | Un extrait borné des résultats de la page |

Dans la barre latérale, l'utilisateur **choisit le backend** : « Ollama, secours OpenRouter » (par défaut),
« Ollama seul » ou « OpenRouter seul », avec l'état des deux backends en direct. **Sous chaque réponse**, un libellé
indique d'où elle vient : « via Ollama (qwen2.5:7b) » ou « via OpenRouter — secours, Ollama indisponible ».

![« Ce qu'il faut retenir », réponse via Ollama (qwen2.5:7b)](../rapport/preuves/fig_ia_retenir_ollama.png)

![« Expliquer ce graphique » sous le graphique des salaires par niveau d'expérience, via OpenRouter](../rapport/preuves/fig_ia_expliquer.png)

## 2. Pourquoi une gateway

L'application ne parle jamais directement à un modèle : elle passe par la **gateway** (`gateway/gateway.py`),
un petit service FastAPI à l'API compatible OpenAI, qui choisit le backend.

- **La clé OpenRouter reste dans la gateway**, l'application ne la voit jamais. La gateway ne relaie qu'une liste
  fermée de champs et plafonne la longueur des réponses : la clé ne peut servir ni à un autre modèle, ni à générer
  sans limite.
- **Le modèle est un réglage de la gateway** : en changer ne touche pas à l'application, ce qui a servi deux fois
  (passage à `qwen2.5:7b`, remplacement du modèle OpenRouter).
- **Le dashboard ne dépend pas de l'IA** : sans modèle joignable, la gateway reste saine et répond 503, et seule
  la fonction demandée affiche un message.
- **La bascule est centralisée** : la disponibilité d'Ollama est testée en 1,5 s au plus et gardée 30 s. Les
  en-têtes `X-LLM-Backend` et `X-LLM-Model` indiquent le backend et le modèle qui ont répondu.

## 3. Où tourne le modèle

| Environnement | Ollama | Secours OpenRouter |
|---|---|---|
| Local (correcteur) | Conteneur `ollama`, `qwen2.5:0.5b`, sur CPU | Seulement si une clé est mise dans `.env` |
| Staging, prod Compose, prod Kubernetes | `qwen2.5:7b`, sur un PC de l'équipe (GPU intégré, Vulkan) | `qwen/qwen-2.5-72b-instruct` |

Le serveur n'a pas de carte graphique : un essai sur son processeur donnait environ 27 s par réponse, en chargeant
les autres services. Le modèle tourne donc sur un PC de l'équipe, que le serveur joint par un réseau privé chiffré
(tailnet) ; Ollama n'est exposé qu'à ce réseau. PC éteint, le mode par défaut bascule sur OpenRouter.
En local, le très petit `qwen2.5:0.5b` rend la stack autonome, sans clé ni carte graphique.

## 4. Choix du modèle

| Modèle | Temps de réponse | Qualité |
|---|---|---|
| `qwen2.5-coder:7b` | 20,9 s | Réponse longue, une interprétation incohérente sur les salaires |
| `qwen2.5:7b` | 16,6 s | Comparaison juste et lisible |

`qwen2.5:7b` a été retenu : plus rapide, plus juste, et de la même famille que le modèle de secours.

Le secours visait d'abord `qwen/qwen-2.5-7b-instruct`. En testant sur le staging, une erreur 404 a montré
qu'OpenRouter ne servait plus ce modèle : le secours était cassé sans que rien ne le signale. Il a été remplacé par
`qwen/qwen-2.5-72b-instruct`, même famille en plus grand. Dans la même correction, le délai de l'application est
passé de 60 à 120 s, aligné sur la gateway : au premier appel, le chargement de `qwen2.5:7b` dépassait 60 s.

## 5. Sécurité

- **Aucun SQL généré.** Le modèle ne reçoit que des résultats déjà calculés par MySQL ; sa réponse est affichée,
  jamais exécutée (un test vérifie qu'une réponse contenant `DROP TABLE jobs` n'envoie aucune requête).
- **Filtre en langage naturel par liste blanche.** C'est la seule réponse qui a un effet : du JSON renvoyé, seules
  les six clés connues et les valeurs présentes dans la base sont gardées, puis passées en paramètres liés.
- **Contextes bornés** (3 500 caractères de données, 500 pour une question) et nettoyés. Le risque d'injection de
  consignes est réduit sans être nul, mais le modèle n'a accès à rien d'autre, ne déclenche aucune action et ne voit
  aucun secret. Les réponses sont affichées sans interpréter liens, images ni HTML.
- **Coût d'OpenRouter.** La gateway limite les appels à `OPENROUTER_RPM` par minute (10 par défaut), secours
  compris, et répond 429 au-delà.

## 6. Tests et mesures

- **Unitaires**, à chaque build : modes, bascule quand Ollama est éteint ou coupe en pleine réponse, liste blanche,
  limite de requêtes.
- **« IA indisponible »** dans `make smoke` : la gateway reste saine, le dashboard répond 200.
- **De bout en bout** avec `make test-ia` : une vraie génération par un conteneur Ollama, sans clé. 2 min 21 s au
  premier build Jenkins, puis 36 s (modèle en cache) ; il ne tourne que sur `dev`, `main` et les PR qui touchent l'IA.

Mesures faites sur le staging le 9 décembre 2026 :

| Fonction | OpenRouter seul (`qwen-2.5-72b-instruct`) | Ollama `qwen2.5:7b` |
|---|---|---|
| Ce qu'il faut retenir | 2,1 s | — |
| Expliquer ce graphique | 4,0 s | — |
| Filtre en langage naturel | 1,6 s | 22 s |
| Comparer au marché entier | 3,5 s | — |
| Question « Quel métier paie le mieux ? » | — | 19,5 s, réponse juste (AI Solutions Architect, 251 577 $) |

En local, `qwen2.5:0.5b` est rapide mais se trompe souvent (il a pris « seniors » pour des intitulés de métier) :
d'où la mention « Réponse générée par un modèle de langage, peut contenir des erreurs ».
