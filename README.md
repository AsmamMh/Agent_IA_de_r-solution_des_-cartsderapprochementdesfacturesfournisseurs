# InvoiceFlow — Agent IA de résolution des écarts de rapprochement

> Application web où un agent IA traite les exceptions du rapprochement à trois voies
> (bon de commande / bon de livraison / facture fournisseur), avec une évaluation
> mesurée face aux règles classiques.
>
> **Projet de fin d'études 2026–2027 — Organisme d'accueil : Wimbee — Profil : Ingénieur informatique / Dév. web**

---

## 1. Contexte et problématique

> Le cadrage complet de la phase S1–S3 (étude de l'existant, état de l'art
> sourcé, cahier des charges du jalon **P1**) se trouve dans
> [`docs/phase-1/S1-S3_etude-cadrage.md`](docs/phase-1/S1-S3_etude-cadrage.md),
> également disponible en
> [PDF paginé et sommaire cliquable](docs/phase-1/S1-S3_etude-cadrage.pdf).

Avant de payer un fournisseur, l'entreprise rapproche trois documents : le bon de
commande (ce qui a été commandé), le bon de livraison (ce qui a été reçu) et la
facture (ce qui est facturé). Les ERP automatisent ce contrôle par des règles : si
l'écart de prix ou de quantité dépasse la tolérance fixée, la facture est bloquée
au paiement.

Ces écarts sont variés (prix différent de la commande, livraison partielle facturée
en totalité, article hors commande, frais non prévus) et **ne sont pas forcément des
erreurs** : la règle n'en donne que le type, ni la cause ni la décision à prendre.

> **Problématique** — Comment un agent IA peut-il résoudre les écarts de
> rapprochement entre bon de commande, bon de livraison et facture fournisseur, que
> les règles classiques bloquent sans les expliquer, et avec quel gain mesurable
> par rapport à ces règles ?

## 2. Objectifs du projet

| | Objectif | Implémentation dans ce dépôt |
|---|---|---|
| **O1** | Automatiser le rapprochement **ligne à ligne** avec tolérances (moteur de règles servant de référence) | `backend/src/services/reconciliation/rule_engine.py` → table `reconciliation_lines` |
| **O2** | Concevoir un **agent IA** qui explique chaque écart et propose une décision (payer / payer partiellement / demander une correction), **validée par un humain** | `backend/src/services/agent/` → tables `decisions` + `validations`, écran `/decisions` |
| **O3** | Constituer un **jeu de données annoté** de cas d'exceptions (cible : ≥ 5 cas) | `backend/eval/cases/` (9 cas) + `backend/eval/PROTOCOL.md` |
| **O4** | Mesurer le **gain règles + agent vs règles seules** : taux de décisions correctes, approbations erronées, taux d'intervention humaine, coût et temps par facture | `backend/src/services/evaluation/` → écran `/evaluation`, rapport `backend/eval/REPORT.md` |
| **O5** | Garantir une **piste d'audit** complète pour chaque décision | `backend/src/services/audit.py` → table `audit_logs`, écran `/audit` |

## 3. Stack technique

| Couche | Technologie | Rôle |
|---|---|---|
| Backend | FastAPI, Python 3.11 | API REST |
| ORM / BD | PostgreSQL 16, SQLAlchemy 2.x, Alembic | 19 tables |
| **Extraction** | **LLM multimodal avec appel d'outils** | Extraction structurée BC / BL / Facture (Azure Form Recognizer **retiré**) |
| **Agent** | Boucle d'appel d'outils (function calling) | Explication de l'écart + proposition de décision |
| Observabilité | **Langfuse** | Traces, coûts, latences par appel LLM |
| Frontend | **React 18 + Vite 5 + TypeScript** | Application web (SPA) |
| Tests frontend | **Vitest** + Testing Library | Tests unitaires des composants et du client API |
| Règles | rapidfuzz | Appariement flou des lignes |
| PDF | PyMuPDF (rendu), reportlab (génération, dataset) | Rendu pour le LLM, rapports |
| Infra | Docker, Docker Compose | Déploiement |

> **Note** — Azure Form Recognizer a été retiré : il est payant et sans objet sur
> des données synthétiques. L'extraction passe désormais par un LLM multimodal
> OpenAI-compatible (MiniMax par défaut), avec sortie structurée garantie par
> appel d'outils.

## 4. Démarrage rapide

### Prérequis
- Docker & Docker Compose
- Une clé API LLM OpenAI-compatible (MiniMax, OpenAI, OpenRouter, vLLM…)

### Installation

```bash
git clone <repo> InvoiceFlow && cd InvoiceFlow

# 1. Configuration
cp .env.example .env      # ou:.env.dist
#    renseigner LLM_API_KEY (obligatoire pour l'extraction et l'agent)

# 2. Build + démarrage
docker compose up -d --build

# 3. Migrations
docker compose exec backend alembic upgrade head
```

> **Poste à accès registre restreint** — si `minio/minio` n'est pas
> téléchargeable (registre Docker Hub restreint), un override remplace
> MinIO par `adobe/s3mock`, strictement compatible S3 :
> ```bash
> docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
> ```
> Le override déplace aussi le stockage objet sur les ports 9200/9201
> (9100/9101 sont réservés par le proxy de Docker Desktop sur ce poste).
> La console MinIO n'existe pas en mode s3mock ; le backend crée le bucket
> `invoiceflow` au premier usage.

### Accès

| Service | URL |
|---|---|
| Application web (nginx, build statique) | http://localhost:3100 |
| API (OpenAPI) | http://localhost:8100/docs |
| PostgreSQL | `localhost:5440` — `invoiceflow` / `invoiceflow_dev` |
| Stockage objet (MinIO, ou s3mock en override) | `localhost:9100` / `localhost:9200` |
| Langfuse (traces, coûts) | http://localhost:3000 |

Le frontend est servi en **build statique** par nginx (SPA avec fallback
`index.html`). Pour le développement avec rechargement à chaud, le service
`frontend-dev` (profil `dev`) lance le serveur Vite sur le port 3200 :

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml \
               --profile dev up -d frontend-dev
```

### Variables d'environnement

| Variable | Défaut | Rôle |
|---|---|---|
| `LLM_BASE_URL` | `https://api.minimax.io/v1` | Endpoint OpenAI-compatible |
| `LLM_API_KEY` | — | **Requis** pour l'extraction et l'agent |
| `LLM_MODEL` | `MiniMax-M3.1-Flash` | Modèle multimodal + tool calling |
| `LLM_ENABLED` | `true` | `false` = pipeline sans appel LLM (CI) |
| `LLM_MODE` | `real` | `mock` = LLM simulé, aucun appel réseau (démo, CI) |
| `PROMPT_VERSION` | `v1` | Versionné sur chaque décision (reproductibilité) |
| `LANGFUSE_ENABLED` | `false` | Active le tracing |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | — | Clés Langfuse |
| `LANGFUSE_HOST` | `http://langfuse:3000` | Instance Langfuse |
| `TOLERANCE_PRICE_PCT` | `0.02` | Tolérance prix unitaire (2 %) |
| `TOLERANCE_QUANTITY` | `0` | Tolérance quantité absolue |
| `TOLERANCE_AMOUNT` | `0.01` | Tolérance sur les montants de ligne |
| `TOLERANCE_TAX_PCT` | `0.001` | Tolérance sur le taux de TVA |
| `ESCALATION_THRESHOLD_AMOUNT` | `5000` | Au-delà, escalade humaine obligatoire |
| `VITE_API_URL` | `http://localhost:8100` | URL de l'API vue par le navigateur (build) |

### Mode LLM simulé (`LLM_MODE=mock`)

Sans clé API, toute la chaîne **agent → outils → décision → validation →
audit** reste exécutable : le mode `mock` rejoue la boucle d'appel d'outils
avec un modèle simulé qui applique la politique de référence du moteur de
règles. Les campagnes ainsi obtenues sont marquées `"simulated_agent": true`
(elles valident la chaîne, **pas** le gain de l'agent). L'extraction de
documents, elle, exige un LLM multimodal réel : le mode simulé le refuse
explicitement.

## 5. Architecture

```mermaid
graph TB
    subgraph "Frontend — React + Vite"
        UI[Pages React]
        VIT[Vitest]
    end

    subgraph "Backend — FastAPI"
        API[Routers REST]
        ING[DocumentProcessor<br/>rendu PDF → image]
        RULE[RuleEngine<br/>rapprochement ligne à ligne]
        AG[AgentRunner<br/>appel d'outils]
        EVAL[EvaluationRunner<br/>règles vs règles+agent]
        AUD[AuditService]
        TRACE[Langfuse tracing]
    end

    subgraph "LLM"
        MLLM[LLM multimodal<br/>extraction + agent]
    end

    subgraph "Stockage"
        DB[(PostgreSQL<br/>19 tables)]
        S3[(MinIO / S3)]
        LF[(Langfuse)]
    end

    UI --> API
    API --> ING --> MLLM
    API --> RULE
    API --> AG --> MLLM
    API --> EVAL --> RULE
    API --> EVAL --> AG
    ING --> S3
    RULE --> DB
    AG --> DB
    AG --> AUD
    EVAL --> DB
    MLLM --> TRACE --> LF
```

## 6. Modèle de données

```
workspaces
documents ──┬── purchase_orders ── purchase_order_lines
             ├── delivery_notes ─── delivery_note_lines      (BL = entité propre)
             └── invoices ───────── invoice_lines

reconciliations ── reconciliation_lines ── (po_line, dn_line, invoice_line + variances)
                └── discrepancies
                └── decisions ── validations
audit_logs                                    (piste d'audit)
annotated_cases ── evaluation_runs ── evaluation_results
```

Points structurants :
- le **BL est une entité de premier plan** (en-tête + lignes + référence BC), pas un
  simple drapeau de type de document : une facture peut être légitimement payée sur
  une livraison partielle ;
- chaque **ligne de rapprochement** porte les quantités commandée / livrée / facturée,
  les prix et les variances calculées ;
- `decisions` (proposition de l'agent) et `validations` (décision humaine) sont
  distinctes : la validation humaine est l'étape O2.

## 7. Utilisation

Deux voies d'ingestion sont possibles, comme le permet la fiche :

| Voie | Comment | Prérequis |
|---|---|---|
| **Document** | `POST /api/documents/upload` (PDF ou DOCX) → extraction | clé LLM |
| **Données structurées** | `POST /api/purchase-orders`, `/api/delivery-notes`, `/api/invoices` (JSON) | aucun |

Le parcours, une fois les pièces présentes :

1. **Créer un workspace** (écran *Workspaces*).
2. **Déposer les documents** : le BC, le BL et la facture. Le type est détecté
   depuis le nom du fichier ; l'extraction est faite par le LLM multimodal
   (rendu PDF → image, puis appel d'outils structuré).
   *En mode `mock`, l'extraction n'est pas disponible : saisissez les pièces
   en données structurées.*
3. **Lancer le rapprochement** : le moteur de règles produit les lignes de
   rapprochement et les écarts détectés.
4. **Lancer l'agent** : l'agent explique chaque écart et propose une décision
   (*payer*, *payer partiellement*, *demander une correction*, *escalader*).
5. **Valider** (écran *Decisions*) : un acheteur approuve, rejette ou modifie la
   proposition. C'est la validation humaine exigée par O2.
6. **Consulter la piste d'audit** (écran *Audit*) : chaque action est horodatée et
   rattachée à son entité. Elle **survit** à la suppression du workspace.
7. **Évaluer** (écran *Evaluation*) : lancer les deux bras (règles seules vs
   règles + agent) et comparer les métriques.

## 8. Évaluation

Le protocole est décrit dans [`backend/eval/PROTOCOL.md`](backend/eval/PROTOCOL.md),
le rapport d'exécution dans [`backend/eval/REPORT.md`](backend/eval/REPORT.md).

```bash
# Régénérer le jeu de données annoté (déterministe)
docker compose exec backend python -m eval.generate_dataset

# Lancer les deux bras, hors ligne (LLM simulé) et écrire le rapport
docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T -e LLM_MODE=mock \
  backend python -m src.services.evaluation.runner --report /app/eval/report_mock.json

# Lancer un seul bras, ou la campagne publiable avec un LLM réel
docker compose exec -e LLM_MODE=real backend \
  python -m src.services.evaluation.runner --mode rules_only --report /app/eval/report_rules_only.json

# Ou via l'API
curl -X POST localhost:8100/api/evaluation/runs -H 'Content-Type: application/json' \
     -d '{"mode":"rules_only"}'
curl "localhost:8100/api/evaluation/compare?rules_run_id=<ID>&agent_run_id=<ID>"
```

Métriques : taux de décisions correctes, approbations erronées, taux d'intervention
humaine, précision/rappel sur les types d'écarts, coût (USD) et temps (ms) par
facture.

> **Résultats de référence** (28/11/2026, 9 cas) : règles seules **9/9** décisions
> correctes, précision/rappel 1,000, **0 approbation erronée**, latence moyenne
> 202 ms/case. Le bras agent a été exécuté en **mode simulé** (aucune clé LLM
> réelle disponible sur le poste) : le rapport produit porte
> `"simulated_agent": true` et ne doit pas être publié comme une mesure de gain.
> L'analyse complète (et le plan de vague 2 du dataset) est dans `REPORT.md`.

## 9. Tests

```bash
# Backend (49 tests)
docker compose exec backend python -m pytest tests -q

# Frontend (60 tests)
cd frontend && npm test

# Parcours de bout en bout de l'API (workspace -> rapprochement -> agent ->
# validation -> audit -> rapports PDF/JSON/CSV)
python backend/scripts/e2e_check.py
```

Le script `backend/scripts/e2e_check.py` rejoue un dossier complet (livraison
partielle : 8 livrés sur 10, 10 facturés) et vérifie le montant proposé
(800,00 €), la validation humaine, la piste d'audit et les rapports.

## 10. Structure du dépôt

```
InvoiceFlow/
├── backend/
│   ├── src/
│   │   ├── api/           # routers REST
│   │   ├── core/          # config, DB
│   │   ├── models/        # 15 modèles ORM
│   │   ├── services/
│   │   │   ├── agent/     # agent IA + outils
│   │   │   ├── evaluation/# protocole d'évaluation
│   │   │   ├── extraction/# extraction LLM multimodal
│   │   │   ├── llm/       # client OpenAI-compatible (+ mock.py)
│   │   │   ├── reconciliation/ # moteur de règles (O1)
│   │   │   ├── audit.py   # piste d'audit (O5)
│   │   │   └── tracing.py # Langfuse
│   │   └── main.py
│   ├── alembic/           # migrations
│   ├── eval/              # jeu de données annoté + PROTOCOL.md + REPORT.md
│   └── tests/
├── docs/
│   └── phase-1/           # S1–S3 : étude de l'existant, état de l'art, cahier des charges
├── frontend/              # React + Vite + Vitest (build statique nginx)
├── docker-compose.yml
└── README.md
```

## 11. Statut de la livraison

| Élément | État |
|---|---|
| Modèle de données (19 tables) + migrations `b7c1e4a9d210`, `c9e3a1b74d52` | ✅ appliquées |
| API FastAPI (36 routes OpenAPI) | ✅ conforme à `backend/CONTRACTS.md` |
| Moteur de règles (O1) + agent à outils (O2) + audit (O5) | ✅ 49 tests backend verts |
| Frontend React + Vite + Vitest | ✅ 60 tests verts, build nginx OK |
| Langfuse (traces, coûts) | ✅ service up sur `:3000` — clés à renseigner |
| Jeu de données annoté + protocole (O3) | ✅ 9 cas, `PROTOCOL.md` |
| Campagne d'évaluation (O4) | ⚠️ bras agent exécuté **en mode simulé** : pas de clé LLM réelle sur le poste |
| Extraction LLM multimodal | ⚠️ code prêt, non exercé en conditions réelles (clé absente) |
| Parcours de bout en bout | ✅ `backend/scripts/e2e_check.py` — toutes les vérifications passent |

## 12. Licence

MIT
