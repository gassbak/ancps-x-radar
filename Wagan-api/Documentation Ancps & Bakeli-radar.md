# Scraping ANCPS et assistant Radar AI

Ce document décrit les dossiers concernés, les flux de données, les commandes
disponibles et le lancement local de l’assistant. Il distingue le scraping des
offres d’emploi du scraping des certifications ANCPS.

## 1. Où se trouve le travail ?

Le projet est séparé en deux dossiers :

| Dossier | Rôle |
| --- | --- |
| `Wagan-api/` | Backend Django : collecte, base de données, API et préparation du contexte IA. |
| `bakeli-radar/` | Frontend React/Vite : pages Radar, tendances, formations et fenêtre Radar AI. |

### Fichiers précis du backend (`Wagan-api/`)

Le code principal est dans l’application Django **`Wagan-api/radar_jobs/`**.
Voici les sous-dossiers et fichiers à ouvrir selon la partie recherchée :

| Partie | Fichier dans le dépôt | Rôle |
| --- | --- | --- |
| Scraping ANCPS par API | `Wagan-api/radar_jobs/management/commands/scrape_ancps_certifications.py` | Définit la commande `python manage.py scrape_ancps_certifications`. |
| Logique du scraping par API | `Wagan-api/radar_jobs/services/ancps_certifications.py` | Appelle l’API ANCPS, vérifie les fiches et les enregistre. |
| Scraping de l’annuaire web | `Wagan-api/radar_jobs/management/commands/sync_ancps_certifications.py` | Définit la commande `python manage.py sync_ancps_certifications`. |
| Logique du scraping web | `Wagan-api/radar_jobs/services/ancps_sync.py` | Parcourt l’annuaire rendu avec Chromium/Nodriver et extrait les fiches. |
| Modèle de données ANCPS | `Wagan-api/radar_jobs/models.py` | Contient le modèle Django `ANCPSCertification`. |
| Évolution de la base | `Wagan-api/radar_jobs/migrations/0002_ancpscertification.py`, `0003_ancpscertification_schema_compat.py`, `0004_restore_scraped_certification_visibility.py` | Créent et font évoluer la table des certifications. |
| API des certifications | `Wagan-api/radar_jobs/views_certifications.py` | Retourne la liste et le détail des certifications publiées. |
| Déclaration des routes | `Wagan-api/radar_jobs/urls.py` | Relie les URLs API aux vues Django, dont les certifications et le chat. |
| Endpoint et logique de Radar AI | `Wagan-api/radar_jobs/views_chat.py` | Reçoit les messages, trouve des offres/certifications pertinentes et prépare le contexte. |
| Appel au modèle IA | `Wagan-api/radar_jobs/utils/ai_client.py` | Envoie la requête au modèle Groq et traite sa réponse. |
| Recherche et préparation des offres | `Wagan-api/radar_jobs/views_helpers.py` | Fonctions utilisées pour rechercher et préparer les données d’offres. |
| Lecture du CSV d’offres | `Wagan-api/radar_jobs/services/jobs_store.py` | Charge les données d’offres utilisées par l’API et l’assistant. |
| Tests ciblés ANCPS | `Wagan-api/radar_jobs/test_ancps_certifications.py` | Tests du modèle et des endpoints de certifications. |
| Configuration Django | `Wagan-api/wagan_project/settings/base.py`, `local.py`, `prod.py` | Réglages communs, locaux et de production, notamment pour l’API et CORS. |

### Frontend

- `bakeli-radar/src/components/RadarAiModal.jsx` : fenêtre de conversation Radar AI.
- `bakeli-radar/src/services/api.js` : appels HTTP vers le backend, dont le chat et les certifications.
- `bakeli-radar/src/pages/MarketInsightsPage.jsx` : chargement des données de la page Tendances.
- `bakeli-radar/src/components/MarketTrends.jsx` : affichage de l’indicateur et du graphique des certifications.

## 2. Deux méthodes de collecte ANCPS

Le dépôt contient deux implémentations de collecte. Elles alimentent le même
modèle, mais n’utilisent pas la même source ni le même format de stockage.

### A. Import depuis l’API ANCPS

Commande :

```powershell
python manage.py scrape_ancps_certifications
```

Essai limité :

```powershell
python manage.py scrape_ancps_certifications --limit 10
```

Fonctionnement :

1. Appelle l’API ANCPS configurée dans `radar_jobs/services/ancps_certifications.py`.
2. Parcourt les pages, avec un maximum de 100 fiches par page.
3. Vérifie la structure de la réponse, le total annoncé, les identifiants et les titres.
4. Enregistre le contenu source dans `ANCPSCertification.payload`.

Sans `--limit`, les fiches qui ne sont plus renvoyées sont supprimées lors du
remplacement complet. Avec `--limit`, le reste du catalogue est conservé.

### B. Extraction depuis l’annuaire web rendu

Commande :

```powershell
python manage.py sync_ancps_certifications
```

La commande utilise Nodriver et Chromium sans interface graphique pour :

1. Ouvrir l’annuaire ANCPS.
2. Extraire les liens et titres des fiches visibles.
3. Comparer le nombre de fiches extraites au nombre annoncé sur la page.
4. Ouvrir les fiches et extraire les champs disponibles : type, domaine, niveau,
   durée, modalité, organisme, description, objectifs, compétences, métiers,
   établissements, statut et URL source.
5. Enregistrer les données normalisées dans `ANCPSCertification.data`.

Les écritures sont transactionnelles. Si aucune fiche n’est récupérée, la
commande ne désactive aucune certification. Si la collecte réussit, les fiches
absentes du nouvel inventaire sont marquées comme non publiées.

L’URL de l’annuaire peut être remplacée avec la variable backend
`ANCPS_ANNUAIRE_URL`. Nodriver et un navigateur Chromium doivent être disponibles.

### Choisir une méthode

Les deux commandes sont distinctes : ne les lancez pas automatiquement l’une
après l’autre. Choisissez celle qui correspond à la source actuellement fiable.
Pour une synchronisation complète, vérifiez toujours le résultat affiché avant
de considérer le catalogue actualisé.

Dans le travail effectué ici, nous avons utilisé les certifications déjà
présentes dans la base locale : le test du backend en retournait **95 publiées**.
La rédaction de cette documentation n’a lancé aucun scraping ni nouvel appel à
l’API ANCPS.

## 3. Modèle et API des certifications

Le modèle `ANCPSCertification` conserve notamment :

- `source_id` : identifiant unique de la fiche ;
- `title` et `source_url` ;
- `payload` : contenu importé par le scraper API ;
- `data` : contenu structuré par la synchronisation de l’annuaire ;
- `is_published` : visibilité de la fiche ;
- dates de collecte et de synchronisation.

L’API de Radar expose :

| Méthode et route | Utilisation |
| --- | --- |
| `GET /api/radar_jobs/certifications/?published=true` | Liste des certifications publiées. |
| `GET /api/radar_jobs/certifications/<source_id>/` | Détail d’une certification publiée. |
| `POST /api/radar_jobs/chat/` | Conversation avec Radar AI. |
| `GET /api/radar_jobs/status/` | Statistiques issues du CSV d’offres. |
| `GET /api/radar_jobs/partners/` | Partenaires agrégés depuis les offres. |

Les vues des certifications sont en lecture seule et publiques. Les migrations
du modèle se trouvent dans `radar_jobs/migrations/`; elles doivent être
appliquées sur la base de production lors du déploiement.

## 4. Fonctionnement de Radar AI

### Parcours d’une question

1. `RadarAiModal.jsx` rassemble le message et l’historique de la conversation.
2. `api.js` envoie un POST à `/api/radar_jobs/chat/` avec des messages au format
   `{ "role": "...", "content": "..." }`.
3. `views_chat.py` charge les offres du fichier traité
   `settings.PROCESSED_FILE` et les certifications publiées dans la base.
4. La recherche sélectionne les données pertinentes et compose le contexte.
5. `radar_jobs/utils/ai_client.py` envoie ce contexte au modèle Groq.
6. Le backend renvoie le texte dans la propriété `response`; le frontend
   l’affiche dans le fil de discussion.

### Données utilisées comme contexte

- **Offres** : données locales chargées par `jobs_store.py`. La recherche
  sélectionne jusqu’à dix offres. Les requêtes informatiques ont un classement
  spécialisé; les autres recherches utilisent une recherche floue.
- **Certifications** : seules les fiches `is_published=True` sont examinées. La
  recherche normalise les accents et les mots, compare le titre et le domaine,
  puis fournit jusqu’à cinq fiches pertinentes au prompt.
- **Statistiques** : quelques statistiques du marché sont ajoutées au contexte
  pour aider les réponses générales.

Le prompt demande à l’assistant de s’appuyer sur les données fournies, de ne
pas inventer d’offres ni de certifications et de distinguer les formations des
emplois.

### Appel au modèle et limites

La clé `GROQ_API_KEY` est lue **par le backend**. Le modèle principal est choisi
avec `GROQ_MODEL`; les modèles de secours sont définis par
`GROQ_FALLBACK_MODELS` dans les réglages. L’appel est effectué par
`requests.post()` vers Groq, avec un délai maximal de 60 secondes.

Le cache du chat conserve une réponse pendant cinq minutes pour une requête
normalisée. Les erreurs 429 sont renvoyées au frontend avec un délai de reprise.
Le modal impose aussi un court délai entre deux envois.

La question « comment postuler » possède une réponse directe dans le backend
lorsque des liens d’offres sont disponibles; ce chemin ne nécessite pas
d’appel au modèle.

**Le serveur et l’interface peuvent tourner en local, mais la génération IA
n’est pas hors ligne : les messages et le contexte transmis au modèle sont
envoyés à Groq.** Ne mettez jamais `GROQ_API_KEY` dans le frontend, dans
`.env.local` ou dans une variable `VITE_*`.

## 5. Lancement local sous Windows

### Terminal 1 : backend

Depuis la racine du dépôt :

```powershell
cd "C:\Users\UNCHK\Desktop\Sauvegarde-projets\ancps-x-radar\Wagan-api"
$env:PYTHONUTF8 = "1"
.\.venv311\Scripts\python.exe manage.py migrate
.\.venv311\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

L’environnement Python 3.11 `.venv311` est celui qui a été testé sur cette
machine. Pour une nouvelle installation Windows, créez un environnement Python
3.11 et installez les dépendances :

```powershell
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install -r requirements.txt
```

Le fichier `Wagan-api/.env` doit contenir la clé Groq côté backend :

```env
GROQ_API_KEY=votre_cle_groq
GROQ_MODEL=openai/gpt-oss-20b
```

Ne publiez jamais ce fichier. La clé configurée localement n’est pas reproduite
dans cette documentation. Les migrations sont à lancer après installation
initiale ou après une nouvelle migration du code; elles ne sont pas nécessaires
à chaque démarrage.

### Terminal 2 : frontend local

```powershell
cd "C:\Users\UNCHK\Desktop\Sauvegarde-projets\ancps-x-radar\bakeli-radar"
npm.cmd run dev
```

Si les dépendances frontend ne sont pas encore installées, exécutez une fois
`npm.cmd install` dans `bakeli-radar/`.

Le fichier `bakeli-radar/.env.local` doit pointer vers le backend local :

```env
VITE_API_BASE_URL=http://127.0.0.1:8000/api/radar_jobs
```

Ouvrir ensuite `http://localhost:5173`, cliquer sur **Radar AI** et saisir une
question. Le backend doit être accessible sur le port 8000. Cette configuration
ne change pas l’URL d’API compilée dans le site Cloudflare.

Vérifications utiles :

```powershell
Invoke-WebRequest http://127.0.0.1:8000/api/radar_jobs/health/
Invoke-WebRequest "http://127.0.0.1:8000/api/radar_jobs/certifications/?published=true"
Invoke-WebRequest http://127.0.0.1:8000/api/radar_jobs/partners/
```

Pour une conversation qui appelle vraiment l’IA, le backend doit aussi avoir
une `GROQ_API_KEY` valide et un accès réseau à Groq. Un message de test qui
emprunte la réponse directe « comment postuler » vérifie le transport entre le
frontend et Django, mais ne valide pas l’accès au modèle.

## 6. Tendances et comptage des certifications

La page `MarketInsightsPage.jsx` charge les statistiques d’emploi et appelle
également `apiService.getCertifications()`. `MarketTrends.jsx` affiche le nombre
de certifications publiées comme indicateur séparé et une barre
« Certificats » dans la répartition par type.

Les régions, contrats, secteurs et le total « Offres actives » restent basés sur
les offres d’emploi. Les certifications ne sont pas comptées comme des emplois.
Si le chargement des certifications échoue, l’interface le signale et conserve
les autres statistiques.

## 7. Déploiement en ligne et état observé

Le frontend publié utilise l’API de production `api-wagan.bakeli.tech` par défaut.
La variable Vite `VITE_API_BASE_URL`, si elle est définie dans Cloudflare, est
intégrée **au moment du build**; une variable d’exécution du Worker ne remplace
pas cette valeur dans le JavaScript déjà compilé. Pour le site en ligne, ne
configurez pas `127.0.0.1` comme API : cette adresse désignerait l’ordinateur
de chaque visiteur.

Le domaine Cloudflare Workers suivant a été ajouté à la liste CORS de
`wagan_project/settings/prod.py` :

```text
https://bakeli-radar.kheus-toure30.workers.dev
```

Cette modification ne s’applique à la production qu’après le déploiement du
backend. Lors de la vérification du 4 décembre 2026 :

- l’API production `/api/radar_jobs/partners/` répondait avec 143 partenaires,
  mais ne renvoyait pas `Access-Control-Allow-Origin` pour le site Radar ;
- `/api/radar_jobs/certifications/` répondait 404 en production, alors que la
  route existe dans le code backend local ;
- le backend local renvoyait 95 certifications publiées et 143 partenaires.

### Étapes à réaliser pour mettre les corrections en ligne

1. Déployer la version du backend contenant la route certifications et
   l’autorisation CORS ci-dessus.
2. Exécuter `python manage.py migrate` sur la base de production.
3. Vérifier que les certifications déjà scrapées sont présentes dans cette
   base. Ne relancez pas de scraping si vous souhaitez réutiliser les données
   existantes.
4. Vérifier depuis le navigateur que les deux endpoints répondent avec
   `Access-Control-Allow-Origin: https://bakeli-radar.kheus-toure30.workers.dev`.
5. Reconstruire et redéployer le frontend Cloudflare pour publier l’indicateur
   Certifications dans la page Tendances.

Tant que le backend de production n’est pas redéployé, les pages en ligne
peuvent encore afficher les erreurs CORS ou 404, même si les mêmes fonctionnalités
marchent en local.
