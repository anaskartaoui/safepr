# Étape 1 : un seul agent (l'agent Code)

> **Objectif de l'étape :** construire le premier morceau de SafePR. Un programme prend un commit git, lance semgrep **uniquement sur ce que le commit a ajouté**, puis demande à un LLM d'expliquer chaque alerte. Le résultat est un **JSON strict**.
>
> **Ce qu'on obtient à la fin :**
>
> ```bash
> python cli.py --repo ../un-projet --commit HEAD
> ```
>
> → une liste de failles avec, pour chacune : fichier, ligne, type de faille, gravité, explication.

---

## Sommaire

1. [Le plan de l'étape](#1-le-plan-de-létape)
2. [Les notions à connaître](#2-les-notions-à-connaître)
3. [Le choix du LLM](#3-le-choix-du-llm)
4. [L'organisation des fichiers](#4-lorganisation-des-fichiers)
5. [Pas à pas : comment le programme fonctionne](#5-pas-à-pas--comment-le-programme-fonctionne)
6. [Les tests](#6-les-tests)
7. [Les problèmes rencontrés](#7-les-problèmes-rencontrés)
8. [Résultat obtenu](#8-résultat-obtenu)
9. [Utiliser l'agent soi-même](#9-utiliser-lagent-soi-même)
10. [Limites actuelles et suite](#10-limites-actuelles-et-suite)

---

## 1. Le plan de l'étape

Le README demandait trois choses :

| # | Demande | Où c'est fait |
|---|---|---|
| 1 | Un script Python qui récupère le diff d'un commit | `tools/git_diff.py` |
| 2 | Un agent **Code** qui lance semgrep sur les fichiers modifiés et explique chaque alerte | `tools/semgrep_runner.py` + `agents/code_agent.py` |
| 3 | Une sortie en JSON strict : fichier, ligne, type de faille, gravité, explication | `Constat` et `Rapport` dans `agents/code_agent.py` |

Le programme suit **6 étapes**, toujours dans le même ordre :

```
 commit ──▶ ① lire le diff ──▶ ② extraire les fichiers ──▶ ③ lancer semgrep
                                                                │
 rapport JSON ◀── ⑥ assembler ◀── ⑤ demander au LLM ◀── ④ filtrer + regrouper
```

---

## 2. Les notions à connaître

### 2.1 Commit et diff

- Un **commit** est une photo du projet à un instant donné. Il est identifié par un **hash** (par exemple `e3de201…`).
- Le **diff** d'un commit est la liste des différences avec la photo précédente : lignes ajoutées (`+`) et lignes supprimées (`-`).

Exemple de diff :

```diff
+++ b/app.py
@@ -10,0 +11,2 @@
+name = request.args.get("name")
+cur.execute("SELECT ... '" + name + "'")
```

La ligne `@@ -10,0 +11,2 @@` s'appelle un **en-tête de bloc**. Elle se lit ainsi :

- `-10,0` : dans l'**ancienne** version, 0 ligne à partir de la ligne 10 (rien n'a été retiré) ;
- `+11,2` : dans la **nouvelle** version, **2 lignes à partir de la ligne 11** ont été ajoutées.

Le programme n'a besoin que de la partie `+11,2` : elle donne directement les numéros des lignes ajoutées (11 et 12). Si le nombre est omis (`+14`), il vaut 1.

### 2.2 Pourquoi seulement les lignes ajoutées ?

SafePR relit une **pull request**. Si le projet contenait déjà une faille avant la PR, l'auteur de la PR n'en est pas responsable, et la signaler serait du bruit. On ne garde donc que les alertes qui touchent **une ligne ajoutée par le commit**.

### 2.3 Qu'est-ce qu'un « agent » ici ?

Un **agent** combine un **LLM** et des **outils** pour accomplir une tâche. À cette étape, l'agent Code est volontairement simple. Il suit toujours le même chemin (outil, puis LLM) et ne décide encore rien seul. À l'étape 2, avec LangGraph, il deviendra un « nœud » d'un graphe, et l'orchestrateur choisira quand l'appeler.

### 2.4 JSON strict et validation

Un LLM produit du **texte**. Même quand on lui demande du JSON, il peut :

- renvoyer du texte autour (« Voici le JSON : … »),
- oublier un champ,
- inventer une valeur (par exemple une gravité « énorme »).

On utilise donc **Pydantic**, une bibliothèque qui vérifie qu'un JSON respecte un modèle précis :

```python
class ReponseLLM(BaseModel):
    type_faille: str
    gravite: Literal["critique", "haute", "moyenne", "basse"]   # seulement ces 4 valeurs
    explication: str
```

Si la réponse ne respecte pas ce modèle, Pydantic lève une erreur. Le programme renvoie alors la question au LLM avec l'erreur (voir 5.5).

### 2.5 Variables d'environnement et fichier `.env`

Une **clé API** est un mot de passe qui donne accès au LLM. Elle ne doit **jamais** être écrite dans le code ni commitée (c'est justement le genre de faille que SafePR cherche !).

On la met dans un fichier `.env`, listé dans `.gitignore`, donc jamais envoyé sur GitHub. La bibliothèque `python-dotenv` lit ce fichier au démarrage.

---

## 3. Le choix du LLM

### 3.1 La contrainte

Tu as demandé un modèle **« puissant mais gratuit »**. Les offres gratuites ont été vérifiées le 4 décembre 2026 :

| Option | Gratuit ? | Puissance | Problème |
|---|---|---|---|
| **Mistral** (mode Free) | ✅ sans carte bancaire | Bonne (Medium, Small) | Mistral Large n'est plus gratuit depuis octobre 2026. Les données envoyées peuvent servir à l'entraînement. |
| **Groq** (gpt-oss-120b) | ✅ | Très bonne | Limites basses : environ 1 000 requêtes par jour et 8 000 tokens par minute. |
| **Gemini** (Google) | ✅ | Très bonne | ❌ **L'offre gratuite n'a pas le droit de servir l'Europe.** Tu es en France, donc elle est exclue. |
| Claude, GPT | ❌ payant | Très bonne | — |
| Modèle local (Ollama) | ✅ | Faible ici | Un Mac Intel sans GPU serait trop lent. |

> ⚠️ Ces offres changent souvent. Vérifie les limites réelles dans la console de ton compte (onglet « Limits »).

### 3.2 La décision

- **Mistral par défaut** : gratuit, utilisable depuis la France, et c'était le choix du README.
- **Groq en option**, pour un modèle plus puissant quand les quotas suffisent.

### 3.3 L'astuce : une seule bibliothèque pour les deux

Mistral et Groq acceptent **le même format de requête que l'API d'OpenAI**. On utilise donc la bibliothèque `openai` et on change seulement trois choses :

| | Adresse du serveur | Clé | Modèle par défaut |
|---|---|---|---|
| Mistral | `https://api.mistral.ai/v1` | `MISTRAL_API_KEY` | `mistral-medium-latest` |
| Groq | `https://api.groq.com/openai/v1` | `GROQ_API_KEY` | `openai/gpt-oss-120b` |

Tout cela est rangé dans **un seul fichier**, `agents/llm.py`. Le reste du programme ne sait pas quel LLM il utilise. Pour changer de LLM, il suffit d'éditer une ligne du `.env` :

```bash
LLM_FOURNISSEUR=groq
```

C'est aussi utile pour l'étape 4 : on pourra comparer plusieurs modèles sur les mêmes commits.

---

## 4. L'organisation des fichiers

```
safepr/
├── cli.py                  # point d'entrée : lit les options, lance l'agent, affiche le JSON
├── agents/
│   ├── llm.py              # accès au LLM (Mistral ou Groq)
│   └── code_agent.py       # l'agent Code : enchaîne les 6 étapes
├── tools/
│   ├── git_diff.py         # lecture du commit (diff, fichiers, lignes ajoutées)
│   └── semgrep_runner.py   # lancement de semgrep, filtrage, regroupement
├── tests/
│   └── test_etape1.py      # 10 tests automatiques
├── requirements.txt        # bibliothèques Python nécessaires
├── pyproject.toml          # configuration du projet et de pytest
├── .env.example            # modèle du fichier .env (sans clés)
├── .venv/                  # environnement Python du projet   (non commité)
└── .tools/                 # environnement de semgrep + gitleaks (non commité)
```

**Principe :** les dossiers suivent le README.

- `tools/` contient ce qui **parle aux outils** : git, semgrep. Aucun LLM.
- `agents/` contient ce qui **réfléchit** avec le LLM.

Chaque fichier a un seul rôle, ce qui le rend facile à tester et à remplacer.

---

## 5. Pas à pas : comment le programme fonctionne

Tout est orchestré par la fonction `analyser_commit()` dans `agents/code_agent.py`. Voici ses étapes, une par une.

### ① Lire le diff : quels fichiers, quelles lignes ?

**Fichier :** `tools/git_diff.py`, fonctions `fichiers_modifies()` et `analyser_diff()`.

```bash
git show --format= --unified=0 --no-color --diff-filter=AM <commit>
```

| Option | Rôle |
|---|---|
| `--format=` | n'affiche pas le message du commit, seulement le diff |
| `--unified=0` | aucune ligne de contexte : on ne voit que les lignes changées |
| `--diff-filter=AM` | seulement les fichiers **A**joutés ou **M**odifiés (un fichier supprimé ne peut plus contenir de faille) |

Ensuite, `analyser_diff()` lit le texte ligne par ligne :

- une ligne `+++ b/app.py` annonce un nouveau fichier ;
- une ligne `@@ … +18,3 @@` ajoute les lignes 18, 19 et 20 à la liste de ce fichier (voir 2.1).

**Résultat :** `[FichierModifie(chemin="app.py", lignes_ajoutees={2, 3, 18, 32, …})]`.

On ne garde que les fichiers `.py`, car semgrep est configuré ici avec des règles Python.

> **Cas particulier :** le tout premier commit d'un dépôt n'a pas de commit précédent. `git show` traite alors tout son contenu comme ajouté, et un test vérifie ce cas.

### ② Extraire les fichiers dans un dossier temporaire

**Fichier :** `tools/git_diff.py`, fonction `extraire_fichiers()`.

**Problème :** le dossier de travail du dépôt n'est pas forcément dans l'état du commit. On peut être sur une autre branche, ou avoir des modifications en cours.

**Solution :** on récupère chaque fichier **tel qu'il est dans le commit** avec `git show <commit>:<chemin>`, et on l'écrit dans un dossier temporaire créé par `tempfile.TemporaryDirectory()`. Ce dossier est supprimé automatiquement à la fin.

**Deux garde-fous de sécurité :**

1. **On ne modifie jamais le dépôt analysé** (pas de `git checkout`).
2. **Protection contre les chemins piégés** : si un chemin contenait `../../`, il pourrait écrire en dehors du dossier temporaire. Le code vérifie que chaque fichier reste bien **à l'intérieur** du dossier :

```python
if not cible.is_relative_to(destination):
    raise ValueError(f"Chemin suspect refusé : {chemin}")
```

### ③ Lancer semgrep

**Fichier :** `tools/semgrep_runner.py`, fonction `lancer_semgrep()`.

```bash
semgrep scan --json --metrics=off --quiet \
  --config p/python --config p/bandit --config p/flask  app.py
```

- **Pourquoi ces trois jeux de règles ?** L'étape 0 a montré que `p/python` seul **rate `pickle`**. `p/bandit` et `p/flask` complètent la couverture.
- `--json` donne une sortie lisible par un programme.
- **Code de retour :** 0 veut dire « rien trouvé », 1 « alertes trouvées », au-delà c'est une vraie erreur.

La fonction `analyser_sortie_semgrep()` transforme le JSON de semgrep en objets `Alerte` simples : fichier, ligne, règle, message, sévérité.

### ④ Filtrer, puis regrouper

**Fichier :** `tools/semgrep_runner.py`.

**a) `garder_lignes_ajoutees()` :** on retire toute alerte qui ne touche **aucune** ligne ajoutée (voir 2.2).

**b) `regrouper()` :** l'étape 0 a montré qu'**une seule ligne peut déclencher plusieurs règles**. On fusionne donc les alertes qui tombent sur la même ligne du même fichier :

```
avant : ligne 18 → gitlab.bandit.B608
        ligne 18 → python.flask...tainted-sql-string
après : ligne 18 → [B608, tainted-sql-string]   (1 seule alerte, gravité = la plus haute)
```

**Pourquoi c'est important :** une alerte, c'est **une question au LLM**. Moins d'alertes, c'est moins de requêtes, ce qui compte avec les quotas gratuits.

### ⑤ Demander au LLM d'expliquer chaque alerte

**Fichier :** `agents/code_agent.py`, fonctions `construire_question()` et `demander_au_llm()`.

**a) Ce qu'on envoie au LLM**

Deux messages :

- **Le message système** (`PROMPT_SYSTEME`) fixe le rôle et le format. Il dit en substance : « Tu es un expert en sécurité. Réponds uniquement avec ce JSON : type_faille, gravite, explication. »
- **La question** contient l'alerte et **le code autour, avec les numéros de ligne**. Les lignes de l'alerte sont marquées `»` :

```
Fichier : app.py, ligne 18
Sévérité donnée par l'outil : ERROR
Règles déclenchées :
- gitlab.bandit.B608 : SQL Injection is a critical vulnerability…
Code (les lignes marquées » sont celles de l'alerte) :
    15 | def user():
    16 |     name = request.args.get("name")
    17 |     cur = sqlite3.connect("app.db").cursor()
»   18 |     cur.execute("SELECT * FROM users WHERE name = '" + name + "'")
    19 |     return str(cur.fetchall())
```

**Pourquoi le code autour ?** L'étape 0 l'a montré : on reconnaît une fausse alerte en lisant 2 ou 3 lignes autour. On envoie 6 lignes avant et 6 après.

**Pourquoi couper les messages de semgrep ?** Certains font plus de 2 000 caractères (voir la section 7). On les réduit à 400 caractères pour économiser les tokens.

**b) Les réglages de l'appel** (`agents/llm.py`)

| Réglage | Valeur | Pourquoi |
|---|---|---|
| `response_format` | `{"type": "json_object"}` | Le serveur force le LLM à répondre en JSON. |
| `temperature` | `0` | Réponses les plus stables et reproductibles possible. |
| Nouvel essai en cas d'erreur 429 | attente de 2 s, 4 s puis 8 s | Les offres gratuites limitent le débit : on attend avant de réessayer. |

**c) Vérifier la réponse**

```
réponse du LLM ──▶ Pydantic : valide ? ──oui──▶ on l'utilise
                           │
                          non
                           ▼
          on renvoie la question + « ta réponse était invalide, voici l'erreur »
                           │
                    valide ? ──non──▶ on garde l'alerte brute de semgrep
```

**On ne perd jamais une alerte** : si le LLM échoue deux fois, on garde l'alerte de semgrep telle quelle. Une faille ratée (faux négatif) est plus grave qu'une explication moins jolie.

### ⑥ Assembler le rapport

Chaque `Constat` final combine deux sources :

| Champ | Vient de | Pourquoi |
|---|---|---|
| `fichier`, `ligne`, `regles` | **l'outil** (semgrep) | Le LLM **ne peut pas inventer** un emplacement. C'est le garde-fou « sources obligatoires » du README. |
| `type_faille`, `gravite`, `explication` | **le LLM** | C'est là qu'il apporte quelque chose : comprendre et expliquer. |

```python
Constat(
    fichier=alerte.fichier,   # vient de l'outil
    ligne=alerte.ligne,       # vient de l'outil
    regles=alerte.regles,     # vient de l'outil
    **reponse.model_dump(),   # vient du LLM
)
```

Le `Rapport` final contient le hash du commit, la liste des fichiers analysés et les constats.

---

## 6. Les tests

**Fichier :** `tests/test_etape1.py`. On les lance avec :

```bash
.venv/bin/python -m pytest -v
```

### 6.1 Le dépôt de test

Chaque test crée automatiquement un petit dépôt git avec **deux commits** :

| Ligne | Code | Dans quel commit | L'agent doit… |
|---|---|---|---|
| 11 | `os.system("rm -rf " + dossier)` | commit 1 (ancien) | **ignorer** : faille déjà présente avant |
| 18 | SQL concaténé avec une entrée utilisateur | commit 2 | **signaler** |
| 26 | SQL paramétré (`?`) | commit 2 | **ignorer** : c'est un piège |
| 32 | `pickle.loads(request.data)` | commit 2 | **signaler** |

### 6.2 Le faux LLM

Pour tester sans clé API et sans réseau, on remplace le vrai LLM par un **faux LLM** (`FauxLLM`). Il renvoie des réponses écrites à l'avance et note les questions reçues.

Ça marche parce que l'agent n'exige qu'**une chose** du LLM : avoir une méthode `demander_json(systeme, utilisateur)`. Ce principe s'appelle un **Protocol** en Python.

### 6.3 La liste des tests

| Test | Ce qu'il vérifie |
|---|---|
| `test_analyser_diff_lit_les_entetes_de_bloc` | Lecture correcte de `@@ +2,3 @@`, `@@ +14 @@` et `@@ +17,0 @@` |
| `test_fichiers_modifies_sur_un_vrai_commit` | Seul `app.py` est listé (README inchangé) ; la ligne 11 n'est pas comptée comme ajoutée |
| `test_premier_commit_du_depot` | Le premier commit (sans parent) fonctionne |
| `test_filtrer_puis_regrouper` | Ancienne ligne retirée ; deux règles sur la même ligne fusionnées ; gravité la plus haute conservée |
| `test_reponse_invalide_puis_corrigee` | Si le LLM répond mal, on réessaie en lui montrant l'erreur |
| `test_gravite_hors_liste_refusee` | Une gravité « énorme » est refusée |
| `test_extrait_numerote_marque_les_lignes_de_l_alerte` | Le code envoyé est bien numéroté et marqué `»` |
| `test_messages_longs_coupes_dans_la_question` | Les messages trop longs sont coupés |
| `test_bout_en_bout_sans_llm` ⭐ | **Avec le vrai semgrep** : lignes 18 et 32 trouvées, 11 et 26 ignorées, pas de doublon |
| `test_bout_en_bout_le_llm_ne_choisit_pas_l_emplacement` ⭐ | Fichier, ligne et règles viennent toujours de l'outil, quoi que dise le LLM |

**Résultat : 10 tests sur 10 réussis.**

---

## 7. Les problèmes rencontrés

### 7.1 Conflit entre semgrep et la bibliothèque du LLM

**Symptôme :** après `pip install mistralai`, pip a affiché :

```
semgrep 1.182.1 requires opentelemetry-api~=1.37.0, but you have opentelemetry-api 1.45.3
```

**Cause :** semgrep et la bibliothèque du LLM exigent des versions **différentes** de la même dépendance (`opentelemetry`). On ne peut pas satisfaire les deux dans le même environnement.

**Solution :** **deux environnements séparés.**

- `.venv/` contient le code de SafePR (openai, pydantic, pytest…).
- `.tools/` contient semgrep et gitleaks.

Ça fonctionne parce que le code ne fait pas `import semgrep` : il **lance le programme** semgrep, comme on le ferait dans un terminal. La fonction `trouver_semgrep()` le cherche dans cet ordre : variable `SEMGREP_BIN`, puis `.tools/bin/semgrep`, puis le `PATH`.

Le `.venv` a ensuite été **recréé à neuf** à partir de `requirements.txt`, pour retirer les restes de la première installation. `pip check` affiche maintenant : *No broken requirements found.*

### 7.2 La bibliothèque `mistralai` a changé

La version 3 de `mistralai` ne permet plus `from mistralai import Mistral`. C'est une raison de plus pour passer par la bibliothèque `openai` (voir 3.3), plus stable et commune à Mistral et Groq.

### 7.3 Les messages de semgrep sont énormes

Sans LLM, l'« explication » de l'alerte SQL fait **plus de 2 000 caractères**, en anglais, avec un exemple de code générique. Deux conséquences :

1. **C'est illisible pour un développeur.** C'est la meilleure démonstration de l'intérêt du LLM : produire 3 phrases claires et adaptées au code réel.
2. **Ça coûte des tokens.** Le message est donc coupé à 400 caractères avant l'envoi au LLM.

### 7.4 Pas de clé API au départ

Au moment d'écrire le code, aucune clé n'était configurée. La chaîne a donc d'abord été vérifiée avec un faux LLM (les tests). Le vrai test avec Groq a eu lieu ensuite, une fois la clé ajoutée : voir la section 8.2.

### 7.5 Premier lancement : « No module named 'openai' »

**Symptôme :**

```
(base) $ python cli.py --repo ../french-gec --commit HEAD
ModuleNotFoundError: No module named 'openai'
```

**Cause :** le `(base)` devant l'invite indique que c'est le Python d'**Anaconda** qui s'exécute, et non celui du projet (`.venv`). Or `openai` n'est installé que dans `.venv` (voir 2.5 de l'étape 0 : chaque projet a son environnement).

**Solution :** activer l'environnement du projet avant de lancer quoi que ce soit :

```bash
source .venv/bin/activate      # l'invite affiche alors (.venv)
python cli.py --repo ../french-gec --commit HEAD
```

**Amélioration du code :** au lieu d'une trace Python illisible, `cli.py` affiche maintenant :

```
[safepr] Module manquant : openai
[safepr] Active d'abord l'environnement du projet :  source .venv/bin/activate
```

### 7.6 Erreur 402 : « You need a subscription to access this API »

**Symptôme :** avec le bon environnement, Mistral refuse la requête.

**Diagnostic, fait avec des requêtes minimales qui n'envoient aucun code :**

| Test | Résultat | Conclusion |
|---|---|---|
| Lister les modèles (`models.list()`) | ✅ 51 modèles | La **clé est valide** |
| Appeler `mistral-medium-latest` | ❌ 402 | — |
| Appeler `mistral-small-latest`, `open-mistral-nemo`, `codestral-latest` | ❌ 402 | Ça ne dépend pas du modèle |

**Cause :** le compte Mistral n'a **aucune offre activée**. Créer une clé ne suffit pas : l'offre gratuite doit être **choisie dans la console**.

**Solution :** dans https://console.mistral.ai, ouvrir la partie **Abonnement / Billing** et activer l'offre **gratuite** (« Free » ou « Experiment »). Une vérification par numéro de téléphone peut être demandée. Ou passer à Groq (`LLM_FOURNISSEUR=groq`).

**Amélioration du code :** les erreurs HTTP de l'API sont traduites en conseils :

| Code | Message affiché |
|---|---|
| 401 | clé API invalide : vérifie la clé dans .env |
| 402 | le compte n'a pas d'offre active : active l'offre gratuite dans la console du fournisseur |
| 404 | modèle inconnu : vérifie LLM_MODELE dans .env |
| 429 | limite de débit atteinte : réessaie plus tard ou change de fournisseur |

---

## 8. Résultat obtenu

### 8.1 Sans LLM

Sortie de `python cli.py --repo <dépôt de test> --commit HEAD --sans-llm` (explications raccourcies) :

```json
{
  "commit": "e3de20125232ca34071ba669231846f115aa5c86",
  "fichiers_analyses": ["app.py"],
  "constats": [
    {
      "fichier": "app.py",
      "ligne": 18,
      "type_faille": "B608",
      "gravite": "haute",
      "explication": "SQL Injection is a critical vulnerability that can lead to… (2 000 caractères)",
      "regles": ["gitlab.bandit.B608",
                 "python.flask.security.injection.tainted-sql-string.tainted-sql-string"]
    },
    {
      "fichier": "app.py",
      "ligne": 32,
      "type_faille": "B301-1",
      "gravite": "moyenne",
      "explication": "The application was found using `pickle`… (2 000 caractères)",
      "regles": ["gitlab.bandit.B301-1",
                 "python.lang.security.deserialization.pickle.avoid-pickle"]
    }
  ]
}
```

✅ Les deux nouvelles failles sont trouvées. ✅ L'ancienne faille et le piège sont ignorés. ✅ Une entrée par ligne.

### 8.2 Premier test réel avec le LLM (Groq, `gpt-oss-120b`)

Après l'ajout de la clé Groq dans `.env` (`LLM_FOURNISSEUR=groq`), l'agent a été lancé sur deux dépôts.

#### a) Sur le dépôt de démonstration (vraies failles)

```bash
python cli.py --repo <dépôt de démonstration> --commit HEAD
```

| Ligne | Sans LLM | Avec le LLM |
|---|---|---|
| 18 | `B608`, gravité **haute**, 2 000 caractères en anglais | **Injection SQL**, gravité **critique** |
| 32 | `B301-1`, gravité **moyenne**, 2 000 caractères en anglais | **Désérialisation non sûre**, gravité **critique** |

Explication produite pour la ligne 18 :

> « Le code concatène directement la valeur fournie par l'utilisateur (`request.args.get("name")`) dans la requête SQL, ce qui permet une injection SQL. Un attaquant peut fournir une chaîne contenant des caractères SQL (ex. `' OR 1=1 --`) pour récupérer ou modifier les données de la table users. Il faut remplacer la concaténation par une requête paramétrée, par exemple `cur.execute("SELECT * FROM users WHERE name = ?", (name,))`. »

**Ce que le LLM apporte :**

1. **Un nom de faille compréhensible** au lieu d'un code (`B608` devient « Injection SQL »).
2. **Une gravité corrigée** : `pickle` passe de « moyenne » à « critique », ce qui est juste puisque les données viennent de l'utilisateur. C'était le constat n° 4 de l'étape 0.
3. **Une explication adaptée au code réel**, en français : il cite la vraie variable et donne la correction exacte pour cette ligne.

**⚠️ Un conseil discutable :** pour pickle, le LLM propose comme alternative « jsonpickle avec restrictions ». Or `jsonpickle` peut lui aussi exécuter du code lors du chargement. Le reste de la réponse (passer à JSON) est bon, mais **une explication de LLM n'est pas parole d'évangile**. C'est une raison de plus pour l'agent Vérificateur (étape 3) et pour garder l'humain dans la boucle.

#### b) Sur `french-gec` (vrai projet, sans vraie faille)

```bash
python cli.py --repo ../french-gec --commit HEAD
```

semgrep remonte deux alertes `B101` (« assert utilisé »), toutes deux dans des **fichiers de tests**. L'étape 0 avait établi que ce sont des **faux positifs**.

| Fichier | Réponse du LLM |
|---|---|
| `test/test_corrector.py:7` | `type_faille: "Aucun"`. « L'assertion se trouve dans un fichier de tests, ce qui est un usage légitime […]. Aucun correctif n'est nécessaire. » ✅ |
| `test/test_data.py:10` | `type_faille: "Utilisation d'assert"`. Il explique le risque, puis note « dans le code fourni il s'agit d'un test », mais conseille quand même de corriger. ⚠️ |

**Constat important :** pour **deux alertes identiques**, le LLM rend **deux verdicts différents**. Il reconnaît bien le faux positif la première fois, mais n'a **aucun champ pour le dire clairement**. Le format actuel (`type_faille`, `gravite`, `explication`) suppose que chaque alerte est une vraie faille. Il a donc dû écrire « Aucun » dans `type_faille`, ce qui détourne le champ.

**Conséquence pour l'étape 3 :** l'agent Vérificateur devra produire un **verdict explicite**, par exemple `"vraie_faille" | "faux_positif" | "a_verifier"`, avec sa justification. Le rapport final pourra alors retirer les faux positifs au lieu de les expliquer.

---

## 9. Utiliser l'agent soi-même

### 9.1 Installation (une seule fois)

```bash
cd safepr

# Environnement du code
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Environnement des outils (séparé, voir 7.1)
python3 -m venv .tools
.tools/bin/pip install "semgrep<1.183"     # dernière version pour Mac Intel (voir étape 0)
# gitleaks : voir docs/etape0.md, section 4.2 b)
```

### 9.2 Créer une clé API gratuite

1. Va sur **https://console.mistral.ai**, crée un compte, puis ouvre **API Keys** et clique sur **Create new key**.
   (Pour Groq : **https://console.groq.com**, puis **API Keys**.)
   ⚠️ **Mistral : active aussi l'offre gratuite** dans la partie Abonnement / Billing de la console, sinon toutes les requêtes renvoient l'erreur 402 (voir 7.6).
2. Copie le modèle de configuration :

   ```bash
   cp .env.example .env
   ```

3. Ouvre `.env` et colle la clé :

   ```bash
   MISTRAL_API_KEY=ta_clé_ici
   ```

### 9.3 Lancer

> ⚠️ **Toujours activer `.venv` d'abord** : l'invite du terminal doit afficher `(.venv)`, pas `(base)`. Voir 7.5.

```bash
source .venv/bin/activate

python cli.py --repo ../un-projet --commit HEAD              # dernier commit, avec LLM
python cli.py --repo ../un-projet --commit a1b2c3d           # un commit précis
python cli.py --repo ../un-projet --commit HEAD --sans-llm   # sans LLM (alertes brutes)
python cli.py --repo ../un-projet --fournisseur groq         # forcer Groq
python cli.py --repo ../un-projet --sortie rapport.json      # écrire dans un fichier

python -m pytest -v                                          # lancer les tests
```

### 9.4 Exercice

1. Crée un dépôt git, commite un fichier propre, puis un commit qui ajoute `subprocess.run(cmd, shell=True)` avec une entrée utilisateur.
2. Lance `python cli.py --repo <ton dépôt> --sans-llm`, puis sans `--sans-llm`.
3. Compare : l'explication du LLM est-elle plus claire ? La gravité est-elle mieux jugée ?

---

## 10. Limites actuelles et suite

| Limite | Pourquoi ce n'est pas grave maintenant | Quand on la traitera |
|---|---|---|
| Seulement les fichiers `.py` | Les règles semgrep choisies sont pour Python | Plus tard si besoin |
| L'agent ne **rejette** pas encore les faux positifs : il explique tout | C'est le rôle de l'agent Vérificateur | Étape 3 |
| Une requête au LLM par alerte | Simple et fiable ; un commit a rarement beaucoup d'alertes | À optimiser si les quotas posent problème |
| Les commits de fusion (*merge*) ne sont pas gérés | Une PR s'analyse commit par commit | Étape 5 (API) |
| Pas de champ « verdict » : le LLM ne peut pas dire clairement « faux positif » (voir 8.2 b) | L'agent Code explique, il ne juge pas encore | Étape 3 (Vérificateur) |
| Mistral non testé (offre gratuite non activée, erreur 402) | Groq fonctionne | Quand l'offre gratuite Mistral sera activée |

**Étape suivante → Étape 2 :** ajouter l'agent **Secrets** (gitleaks), l'agent **Dépendances** (pip-audit) et l'**Orchestrateur** qui choisit quels experts appeler selon les fichiers modifiés, avec LangGraph.
