# Bonus Kubernetes

Ce document détaille le déploiement Kubernetes (bonus du sujet). Le rapport n'en garde qu'un résumé (section E3) ;
les commandes sont dans le [README §8](../README.md#8-kubernetes-bonus).

## 1. Choix de Kind

Le sujet propose Minikube ou Kind. Kind a été retenu : un nœud Kubernetes y est un simple conteneur Docker, donc
rien d'autre que Docker n'est nécessaire ; le cluster se crée en moins d'une minute et se supprime sans laisser de
trace. Le même outil a permis de déployer une seconde production sur le serveur sans modifier sa configuration
réseau (section 5).

## 2. Correspondance Compose → Kubernetes

| Compose | Kubernetes (`k8s/`) |
|---|---|
| `.env` | ConfigMap `ai-jobs-config` + Secrets `ai-jobs-db`, `ai-jobs-llm` (valeurs pédagogiques) |
| Service `db` + volume `mysql_data` | Deployment `mysql` + PVC `mysql-data` + Service `mysql` |
| Service `app` + port 8501 | Deployment `app` (2 répliques) + Service NodePort 30851 |
| Service `gateway` | Deployment `gateway` + Service `gateway` |
| Healthchecks | Sondes `startupProbe`, `readinessProbe`, `livenessProbe` |
| Réseau interne | NetworkPolicy : seuls les pods `app` joignent la gateway ; la base n'accepte que `app` et le Job d'import |
| Import au premier démarrage | Job `mysql-import`, rejoué à chaque déploiement |

Les images construites par Compose sont chargées dans le nœud (`kind load docker-image`) : aucun registre n'est
nécessaire. Tout le cycle passe par `make k8s-up`, `make k8s-test` et `make k8s-down`.

## 3. Choix expliqués

- **Stratégie `Recreate` pour MySQL** : la stratégie par défaut démarre le nouveau pod avant d'arrêter l'ancien,
  et deux MySQL écriraient dans le même volume.
- **`startupProbe` sur MySQL** : sans elle, la sonde de vie tuerait MySQL en plein import initial, en boucle.
- **Job d'import sans copie de la logique** : il utilise l'image de la base et le même script que Compose, dirigé
  vers le Service `mysql`, et ne peut donc pas diverger. Base complète, il ne fait rien ; base vidée ou abîmée,
  il réimporte. Comme un Job terminé ne se relance pas, il est supprimé puis rejoué à chaque déploiement.
- **Deux répliques de l'application** et des **pods durcis** : non root, système de fichiers en lecture seule,
  aucune capacité Linux, aucun jeton d'API monté.
- **Arrêt propre** : Kubernetes envoie l'arrêt au pod en même temps qu'il le retire du Service ; au premier essai,
  8 requêtes sur 122 ont échoué. Un délai de 5 s avant l'arrêt (`preStop`) supprime la coupure.

## 4. Validation

`make k8s-test` rejoue les étapes du sujet. Preuves dans `rapport/preuves/K8s_*.txt`.

```
[K8s] 12:29:30.38 suppression de app-5d85b69b4-dfrm2
[K8s] 2 pods app prêts de nouveau après 12 s
[K8s] 12:29:42.23 suppression de app-5d85b69b4-tgcks
[K8s] 2 pods app prêts de nouveau après 11 s
[K8s] sonde http://127.0.0.1:30851/_stcore/health : 123 réponse(s) 200 sur 123 pendant l'opération
```

*Résilience : les deux pods `app` supprimés tour à tour sont recréés, sans requête perdue (`K8s_resilience_app.txt`).*

```
[K8s] marqueur écrit : k8s-1796729396-21533 ; volumes avant : 1500/93/9428
[K8s] nouveau pod mysql-5bc469b55d-cr85b prêt après 6 s
[K8s] marqueur retrouvé : 1 ; volumes après : 1500/93/9428
[K8s] offres lues par l'app (pod app → Service mysql) : 1500
[K8s] OK : nouveau pod, mêmes données (PVC mysql-data)
```

*Persistance : le pod MySQL recréé retrouve ses données sur le même PVC (`K8s_persistance_mysql.txt`).*

## 5. Seconde production sur le serveur

Les mêmes manifests tournent sur le serveur (`ai-jobs-k8s.calixteair.fr`), à côté de la production Compose.
Kind a été préféré à k3s, qui aurait modifié le pare-feu du serveur et pris les ports 80 et 443, déjà utilisés :
avec Kind, tout Kubernetes reste dans un conteneur, vers lequel le reverse proxy existant envoie le trafic.
`deploy/k8s/` adapte les manifests sans les dupliquer (kustomize) : vrais secrets lus dans OpenBao, volume inclus
dans les sauvegardes du serveur, modèle Ollama du réseau privé. `deploy.sh` crée le cluster si besoin, charge les
images, applique les manifests et attend la fin du Job d'import.

## 6. Difficultés

| Problème | Cause | Solution |
|---|---|---|
| Configuration modifiée non prise en compte (la gateway gardait l'ancien modèle) | Les pods ne lisent leur ConfigMap qu'au démarrage | `deploy.sh` pose une empreinte de la configuration en annotation du modèle de pod : les pods ne sont relancés que si elle change, jamais MySQL |
| MySQL tué à l'arrêt du serveur (code 137) | `docker stop` n'attend que 10 s, le nœud Kind en demande environ 90 | Délai d'arrêt porté à 120 s |
| Requêtes perdues pendant un remplacement de pod | Arrêt envoyé en même temps que le retrait du Service | `preStop` de 5 s |
