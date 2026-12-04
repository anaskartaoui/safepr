# SafePR

Système multi-agents qui analyse une pull request et signale les problèmes de sécurité : secrets exposés, injections, API dangereuses et dépendances vulnérables.

> **Statut :** en cours de développement.

---

## Le problème

Une revue de code manuelle rate souvent des failles de sécurité. Les outils automatiques (Semgrep, Bandit…) en trouvent beaucoup, mais ils produisent aussi **beaucoup de faux positifs**. Les développeurs finissent par ignorer les alertes.

## L'idée

Combiner :
- de **vrais outils de sécurité** pour détecter,
- des **agents LLM** pour vérifier chaque alerte dans son contexte, rejeter les faux positifs et expliquer clairement la faille.

Les outils détectent, et les agents vérifient et expliquent.

---

## Architecture

```
                    ┌────────────────┐
     diff de PR ──▶ │ Orchestrateur  │
                    └───────┬────────┘
            ┌───────────────┼───────────────┐
            ▼               ▼               ▼
     ┌────────────┐  ┌────────────┐  ┌──────────────┐
     │  Secrets   │  │    Code    │  │ Dépendances  │
     │ (gitleaks) │  │ (semgrep,  │  │ (pip-audit)  │
     │            │  │  bandit)   │  │              │
     └─────┬──────┘  └─────┬──────┘  └──────┬───────┘
           └───────────────┼────────────────┘
                           ▼
                    ┌──────────────┐
                    │ Vérificateur │  rejette les faux positifs
                    └──────┬───────┘
                           ▼
                    ┌──────────────┐
                    │  Rédacteur   │  commentaire de revue final
                    └──────────────┘
```

| Agent | Rôle | Outils |
|---|---|---|
| **Orchestrateur** | Lit le diff et choisit quels experts appeler | Lecture du diff |
| **Secrets** | Cherche clés API, mots de passe, tokens | `gitleaks` |
| **Code** | Cherche injections SQL, commandes système, désérialisation risquée | `semgrep`, `bandit`, lecture de fichiers |
| **Dépendances** | Vérifie les failles connues des bibliothèques ajoutées | `pip-audit` |
| **Vérificateur** | Relit chaque alerte avec le code autour et garde seulement les vraies failles | Lecture de fichiers |
| **Rédacteur** | Écrit le rapport : faille, gravité, ligne, correction proposée | — |

---

## Stack technique

- **Langage :** Python
- **Orchestration des agents :** LangGraph
- **LLM :** Mistral (offre gratuite) par défaut, Groq en option, interchangeables via `.env`
- **Outils de sécurité :** gitleaks, semgrep, bandit, pip-audit
- **Livraison :** FastAPI, Docker

---

## Feuille de route

On construit **un agent à la fois**. Chaque étape doit marcher avant de passer à la suivante.

### Étape 0 : découvrir les outils (sans code)
- [x] Installer `semgrep` et `gitleaks`
- [x] Les lancer sur un dépôt existant
- [x] Lire les résultats : quelles alertes sont vraies, lesquelles sont des faux positifs ? → [docs/etape0.md](docs/etape0.md)

### Étape 1 : un seul agent
- [x] Script Python qui récupère le diff d'un commit
- [x] Agent **Code** : lance `semgrep` sur les fichiers modifiés et explique chaque alerte
- [x] Sortie en JSON strict : fichier, ligne, type de faille, gravité, explication → [docs/etape1.md](docs/etape1.md)

### Étape 2 : les autres experts
- [ ] Agent **Secrets** avec `gitleaks`
- [ ] Agent **Dépendances** avec `pip-audit`
- [ ] **Orchestrateur** qui choisit quels experts appeler selon les fichiers modifiés

### Étape 3 : vérification et rapport
- [ ] Agent **Vérificateur** : relit chaque alerte avec le contexte du code
- [ ] Agent **Rédacteur** : produit le commentaire de revue final

### Étape 4 : évaluation
- [ ] Construire un jeu de test à partir de commits réels ayant introduit puis corrigé une CVE
- [ ] Comparer trois versions sur les mêmes commits (voir ci-dessous)

### Étape 5 : livraison
- [ ] API FastAPI : envoyer un diff, recevoir le rapport
- [ ] Image Docker
- [ ] Démo (GIF) et résultats dans ce README

---

## Évaluation

Trois versions sont comparées sur les mêmes commits vulnérables :

1. **Semgrep seul** (référence)
2. **Un seul agent** qui fait tout
3. **Le système multi-agents**

Métriques :

$$\text{précision} = \frac{\text{vraies failles signalées}}{\text{alertes totales}}$$

$$\text{rappel} = \frac{\text{vraies failles signalées}}{\text{failles réelles}}$$

**Objectif :** montrer que le système multi-agents garde un bon rappel tout en réduisant fortement les faux positifs.

*Les résultats seront ajoutés ici une fois l'évaluation terminée.*

---

## Garde-fous

- **Lecture seule :** le système n'exécute jamais le code de la PR et ne le modifie pas.
- **Sources obligatoires :** chaque faille signalée pointe vers un fichier et une ligne précis.
- **Pas d'invention :** si le vérificateur n'est pas sûr, l'alerte est marquée « à vérifier par un humain » au lieu d'être affirmée.

---

## Structure du dépôt

```
safepr/
├── cli.py           # point d'entrée en ligne de commande
├── agents/          # un fichier par agent (+ llm.py : accès au LLM)
├── tools/           # appels à git, semgrep, gitleaks, bandit, pip-audit
├── tests/           # tests automatiques (pytest)
├── docs/            # explication détaillée de chaque étape
├── evaluation/      # jeu de test et scripts de mesure   (à venir)
├── api/             # FastAPI                            (à venir)
├── Dockerfile
└── README.md
```

---

## Auteur

Anas Kartaoui, élève-ingénieur en informatique à l'ENSICAEN (majeure IA et cybersécurité)