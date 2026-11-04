# ReviewOps

ReviewOps automatise la revue de code des pull requests GitHub. À chaque
événement pertinent, l'application vérifie la signature du webhook, récupère le
contexte et les fichiers modifiés, lance des scanners de sécurité isolés, puis
publie les résultats sur la pull request. Si les scanners ne trouvent aucun
problème, une revue structurée est demandée au modèle de langage configuré.

> ReviewOps est un outil d'aide à la revue : les résultats doivent être
> vérifiés par un développeur et ne remplacent pas une revue humaine.

## Fonctionnalités

- Réception et validation des webhooks GitHub avec signature HMAC-SHA256.
- Traitement des pull requests ouvertes, rouvertes, mises à jour ou marquées
  comme prêtes à être examinées.
- Analyse de sécurité avec Semgrep, Trivy et CodeQL dans un conteneur Docker
  isolé.
- Revue par LLM avec sortie structurée, via l'API OpenAI ou un fournisseur
  compatible OpenAI (dont Google AI Studio).
- Publication des conclusions sous forme de commentaires de revue, avec
  déduplication et suivi du cycle de publication.
- Stockage des exécutions dans SQLite par défaut ou PostgreSQL.
- Vérifications de santé de l'API et du planificateur de récupération.

## Prérequis

- Python **3.14** et [uv](https://docs.astral.sh/uv/).
- Docker installé et démarré, nécessaire pour lancer les scanners.
- Une application GitHub ou un jeton disposant des droits nécessaires sur les
  dépôts à analyser.
- Une clé API pour le fournisseur de modèle de langage choisi.
- Un endpoint HTTPS accessible depuis GitHub pour le webhook (en production).

## Installation et démarrage local

1. Clonez le dépôt et placez-vous dans son dossier :

   ```powershell
   git clone https://github.com/DhiaaKch/ReviewOps.git
   cd ReviewOps
   ```

2. Installez les dépendances, y compris celles nécessaires aux tests :

   ```powershell
   uv sync --group dev
   ```

3. Créez votre fichier de configuration local et renseignez vos clés :

   ```powershell
   Copy-Item .env.example .env
   ```

   Le fichier `.env` est ignoré par Git. Ne publiez jamais de jeton GitHub, de
   clé LLM ou de secret de webhook.

4. Construisez l'image des scanners depuis la racine du dépôt :

   ```powershell
   docker build -t reviewops-scanner:dev .\scanner
   ```

   Cette étape télécharge les outils de scan et leurs bases. Elle nécessite
   une connexion réseau et peut prendre plusieurs minutes.

5. Démarrez l'API :

   ```powershell
   uv run fastapi dev main.py
   ```

   L'application est disponible sur `http://127.0.0.1:8000`. Vérifiez son état
   avec `http://127.0.0.1:8000/health` ou ouvrez
   `http://127.0.0.1:8000/docs` pour la documentation interactive de l'API.

Pour les commandes dans un shell POSIX, remplacez `Copy-Item` par
`cp .env.example .env` et le chemin Docker Windows par `./scanner`.

## Configuration

Complétez `.env` avant de démarrer l'application :

| Variable | Obligatoire | Description |
| --- | --- | --- |
| `GITHUB_TOKEN` | Oui | Jeton utilisé pour lire la pull request et publier la revue. |
| `GITHUB_WEBHOOK_SECRET` | Oui | Secret partagé avec la configuration du webhook GitHub. |
| `LLM_API_KEY` | Oui | Clé API du fournisseur de modèle. |
| `LLM_PROVIDER` | Non | Fournisseur; mettre `google` pour Google AI Studio. Par défaut, l'API OpenAI est utilisée. |
| `LLM_BASE_URL` | Non | URL de base personnalisée pour une API compatible OpenAI. Pour Google AI Studio : `https://generativelanguage.googleapis.com/v1beta/openai/`. |
| `LLM_MODEL` | Non | Modèle à utiliser. Valeur par défaut : `gpt-4o-mini` (ou `gemini-3.5-flash-lite` avec `LLM_PROVIDER=google`). |
| `DATABASE_URL` | Non | URL SQLAlchemy asynchrone. Par défaut : `sqlite+aiosqlite:///./reviewops.db`. |
| `SCANNER_IMAGE` | Non | Image Docker des scanners. Par défaut : `reviewops-scanner:dev`. |
| `ENABLE_NGROK` | Non | Mettre `true` pour demander à l'application de créer un tunnel ngrok au démarrage. |
| `NGROK_AUTHTOKEN` | Si ngrok activé | Jeton d'authentification ngrok. |
| `NGROK_PORT` | Non | Port local exposé par ngrok. Pour le serveur FastAPI indiqué plus haut : `8000`. |
| `NGROK_DOMAIN` | Non | Domaine ngrok réservé, si vous en utilisez un. |
| `QDRANT_URL` | Non | Endpoint Qdrant du dédoublonneur sémantique expérimental. Valeur par défaut : `http://localhost:6333`. |
| `QDRANT_COLLECTION` | Non | Collection Qdrant. Valeur par défaut : `reviewops_findings`. |

`QDRANT_URL` et `QDRANT_COLLECTION` concernent le service de dédoublonnage
sémantique, qui n'est pas encore intégré au traitement des pull requests.
Qdrant n'est donc pas requis pour démarrer ReviewOps.

Pour PostgreSQL, fournissez une URL telle que
`postgresql://utilisateur:mot-de-passe@hote:5432/reviewops`. Le pilote
asynchrone est sélectionné automatiquement. Au premier démarrage, l'application
crée les tables manquantes. `create_all()` ne modifie pas les tables déjà
présentes : pour une base PostgreSQL existante qui contient déjà
`finding_fingerprints`, appliquez
[`migrations/20261014_add_finding_publication_lifecycle.sql`](./migrations/20261014_add_finding_publication_lifecycle.sql)
avant le déploiement.

## Configurer GitHub

1. Créez une GitHub App (recommandé) ou un jeton à durée limitée réservé à
   l'application.
2. Accordez au minimum les permissions de dépôt suivantes :
   - **Pull requests** : lecture et écriture (lecture des pull requests et
     publication des revues).
   - **Contents** : lecture (récupération de l'archive source).
   - **Metadata** : lecture.
3. Abonnez le webhook à l'événement **Pull requests**. ReviewOps traite les
   actions `opened`, `reopened`, `synchronize` et `ready_for_review`; les
   autres événements/actions sont ignorés.
4. Configurez l'URL comme `https://<votre-hôte>/webhook` et entrez le même
   secret que `GITHUB_WEBHOOK_SECRET` dans `.env`.
5. Installez l'application sur les dépôts qui doivent être analysés, puis
   ouvrez ou mettez à jour une pull request pour vérifier le flux.

En développement, exposez le port local avec un tunnel HTTPS. Le tunnel ngrok
intégré peut être activé avec `ENABLE_NGROK=true`, `NGROK_AUTHTOKEN` et
`NGROK_PORT=8000`. Pour la production, préférez un endpoint HTTPS stable,
l'utilisation de secrets gérés par l'environnement de déploiement et des
jetons renouvelés automatiquement.

## Déroulement d'une revue

1. GitHub envoie un événement à `POST /webhook`; la signature est validée et
   chaque livraison est dédupliquée.
2. L'API répond `accepted` et exécute la revue en tâche de fond.
3. ReviewOps récupère les informations de la pull request, son diff et une
   archive source bornée (250 Mio maximum).
4. Semgrep, Trivy et CodeQL analysent le contenu dans le conteneur configuré.
   Si un scanner échoue ou si son rapport est invalide, l'exécution est marquée
   en échec : l'échec n'est jamais présenté comme un scan sans problème.
5. Si un scanner trouve des problèmes, ses résultats sont publiés et l'appel
   LLM est ignoré. Sinon, le LLM produit une revue structurée.
6. La revue est publiée sur GitHub et les données de l'exécution sont stockées
   dans la base configurée.

Le conteneur de scan n'a pas d'accès réseau, ne reçoit pas les identifiants
GitHub, n'a pas accès au socket Docker et monte les sources en lecture seule.
Il utilise un système de fichiers racine en lecture seule ainsi que des limites
de ressources. Les bases Trivy sont intégrées à l'image au moment de sa
construction et leur ancienneté est limitée à 14 jours : reconstruisez l'image
si une analyse échoue parce que ces bases sont trop anciennes.

## Endpoints

| Méthode | URL | Utilité |
| --- | --- | --- |
| `GET` | `/` | Vérification simple, renvoie le nom de l'application. |
| `GET` | `/health` | Vérification de disponibilité de l'API. |
| `GET` | `/health/recovery` | État du planificateur, métriques et nombre d'éléments en dead-letter. Peut répondre `503` si la base est indisponible. |
| `POST` | `/webhook` | Réception des événements GitHub. |
| `GET` | `/docs` | Documentation OpenAPI interactive de FastAPI. |

Le planificateur de récupération actuel repère un lot borné d'empreintes en
attente ou en échec et publie des métriques. Il ne relance pas encore les
analyses ni ne republie les commentaires automatiquement.

## Tests

```powershell
uv run --group dev pytest
```

Les tests utilisent des dépendances simulées et ne nécessitent pas de véritable
jeton GitHub ni de clé LLM. Les tests qui lancent les scanners en conditions
réelles nécessitent Docker.

## Dépannage

- **`GITHUB_TOKEN is required` ou `LLM_API_KEY is required`** : vérifiez que
  `.env` existe à la racine, contient les clés requises et est chargé par le
  processus qui démarre l'application.
- **Échec de signature du webhook** : le secret configuré dans GitHub doit
  correspondre exactement à `GITHUB_WEBHOOK_SECRET`.
- **GitHub ne peut pas joindre le webhook** : vérifiez que l'URL est publique,
  en HTTPS et se termine par `/webhook`.
- **Erreur Docker ou image introuvable** : démarrez Docker puis reconstruisez
  l'image avec la commande de la section d'installation. Si vous avez choisi
  un autre tag, adaptez `SCANNER_IMAGE`.
- **Erreur de scan Trivy liée à l'ancienneté de la base** : reconstruisez
  l'image scanner pour télécharger des bases à jour.
- **Erreur de connexion à PostgreSQL** : vérifiez l'URL, le pilote réseau et
  que la base est joignable depuis l'application.

## Sécurité et limites

- Ne commitez jamais `.env`, les jetons ou les données de production. Utilisez
  des secrets gérés pour tout déploiement.
- N'accordez au jeton GitHub que les permissions et dépôts nécessaires.
- Les fichiers et le contexte transmis au fournisseur LLM sont soumis aux
  conditions de ce fournisseur; validez votre politique de confidentialité
  avant d'analyser du code privé.
- Les résultats automatiques peuvent être incomplets ou incorrects : faites
  valider les conclusions avant de les traiter comme des vulnérabilités.
- Le dédoublonnage sémantique via Qdrant est autonome et expérimental; il n'est
  pas utilisé par le flux principal.
