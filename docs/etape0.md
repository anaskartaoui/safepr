# Étape 0 : découvrir les outils de sécurité

> **Objectif de l'étape :** avant d'écrire du code, comprendre ce que font les outils de sécurité sur lesquels SafePR va s'appuyer. On veut savoir **ce qu'ils trouvent, ce qu'ils ratent et où ils se trompent**.
>
> **Durée :** environ 1 heure. **Code écrit :** aucun (seulement un fichier d'exemple).

---

## Sommaire

1. [Pourquoi cette étape ?](#1-pourquoi-cette-étape-)
2. [Les notions à connaître](#2-les-notions-à-connaître)
3. [Les outils utilisés](#3-les-outils-utilisés)
4. [Ce qui a été fait, pas à pas](#4-ce-qui-a-été-fait-pas-à-pas)
5. [Les résultats](#5-les-résultats)
6. [Ce qu'on en retient pour SafePR](#6-ce-quon-en-retient-pour-safepr)
7. [Refaire l'étape soi-même](#7-refaire-létape-soi-même)

---

## 1. Pourquoi cette étape ?

SafePR repose sur une idée simple : **les outils détectent, les agents LLM vérifient**.

Avant de construire les agents, il faut donc connaître les outils. Sinon, on ne saura pas :

- quels outils combiner (si un outil rate certaines failles, il en faut un deuxième),
- quel genre d'erreurs le LLM devra corriger,
- à quoi ressemblent les données que le LLM recevra en entrée.

Cette étape sert à **observer avant de construire**.

---

## 2. Les notions à connaître

### 2.1 Analyse statique

Un outil d'**analyse statique** lit le code **sans l'exécuter**. Il cherche des motifs dangereux, par exemple « une entrée utilisateur passée à une requête SQL ».

- ✅ Avantage : c'est rapide et sans risque, puisque le code n'est jamais lancé.
- ❌ Inconvénient : l'outil ne comprend pas toujours le contexte, donc il se trompe parfois.

C'est aussi ce que fera SafePR : il ne lance jamais le code de la PR (voir « Garde-fous » dans le README).

### 2.2 Vrai positif, faux positif, faux négatif

Quand un outil lève une alerte, quatre cas sont possibles :

| | L'outil signale | L'outil ne signale pas |
|---|---|---|
| **Il y a une vraie faille** | ✅ **Vrai positif** : bonne alerte | ❌ **Faux négatif** : faille ratée, c'est grave |
| **Il n'y a pas de faille** | ⚠️ **Faux positif** : fausse alerte, c'est du bruit | ✅ Vrai négatif : silence justifié |

- Trop de **faux positifs** et les développeurs finissent par ignorer toutes les alertes.
- Trop de **faux négatifs** et des failles passent en production.

SafePR veut **garder les vrais positifs** et **éliminer les faux positifs**.

### 2.3 Les familles de failles cherchées

| Famille | Exemple | Pourquoi c'est dangereux |
|---|---|---|
| **Secret exposé** | `API_KEY = "sk_live_..."` dans le code | N'importe qui ayant accès au dépôt peut utiliser la clé. |
| **Injection SQL** | `"SELECT ... WHERE name='" + name + "'"` | L'utilisateur peut écrire du SQL et lire ou effacer la base. |
| **Injection de commande** | `subprocess(..., shell=True)` avec une entrée utilisateur | L'utilisateur peut exécuter des commandes sur le serveur. |
| **Désérialisation risquée** | `pickle.loads(données_reçues)` | Un fichier pickle piégé exécute du code en se chargeant. |
| **Configuration dangereuse** | `app.run(debug=True)` | La console de debug Flask permet d'exécuter du code à distance. |
| **Dépendance vulnérable** | `flask==0.12` | Cette vieille version a des failles connues et publiées (CVE). |

### 2.4 CVE

Une **CVE** (*Common Vulnerabilities and Exposures*) est l'identifiant public d'une faille connue, par exemple `CVE-2018-1000656`. Les outils de dépendances comparent les versions installées à ces listes.

### 2.5 Environnement virtuel Python (`.venv`)

Un **environnement virtuel** est un dossier qui contient un Python et des bibliothèques **propres au projet**.

On en utilise un pour **ne pas casser les autres projets** : installer une bibliothèque dans le Python principal peut changer la version d'une autre bibliothèque dont un autre projet a besoin. C'est d'ailleurs arrivé pendant cette étape (voir 4.2).

---

## 3. Les outils utilisés

| Outil | Ce qu'il cherche | Comment il marche |
|---|---|---|
| **semgrep** | Failles dans le code (injections, configs dangereuses…) | Il compare le code à des **règles** (des motifs). Les règles sont regroupées en **jeux** (`p/python`, `p/secrets`, `p/flask`, `p/bandit`…). |
| **bandit** | Failles dans le code **Python** | Il parcourt l'arbre syntaxique du code et applique une liste de tests (B101, B602…). |
| **gitleaks** | **Secrets** (clés API, tokens, mots de passe) | Il cherche des formes de secrets connues (expressions régulières) dans les fichiers **et dans tout l'historique git**. |
| **pip-audit** | **Dépendances** vulnérables | Il lit `requirements.txt` et compare chaque version à une base de CVE. |

> Le README ne demandait que semgrep et gitleaks pour l'étape 0. bandit et pip-audit ont été ajoutés parce qu'ils servent aux étapes suivantes et qu'ils sont utiles pour comparer.

---

## 4. Ce qui a été fait, pas à pas

### 4.1 Vérifier ce qui est déjà installé

**Quoi :** regarder si Python, Homebrew, semgrep et gitleaks existent déjà sur la machine.

```bash
which brew python3 semgrep gitleaks
python3 --version
```

**Résultat :** Python 3.11 et Homebrew sont présents. semgrep et gitleaks ne sont pas installés.

### 4.2 Installer les outils (et les problèmes rencontrés)

#### Essai 1 : Homebrew ❌

```bash
brew install semgrep gitleaks
```

**Problème :** au bout de 10 minutes, Homebrew compilait encore **OCaml depuis le code source**. Sur macOS 13, Homebrew ne fournit plus de paquets déjà compilés, donc il reconstruit tout, ce qui peut prendre des heures. → Installation abandonnée.

#### Essai 2 : pip (dernière version de semgrep) ❌

```bash
pip install semgrep
```

**Problème :** semgrep affiche ce message :

> *Semgrep does not provide Intel macOS binaries as of version 1.183.0.*

Le Mac a un processeur **Intel** (`uname -m` affiche `x86_64`). Depuis la version 1.183, semgrep n'est plus distribué pour ces machines.

#### Essai 3 : pip (version 1.182) ✅, mais dans le mauvais environnement ⚠️

```bash
pip install "semgrep<1.183"
```

semgrep 1.182.1 fonctionne. **Mais** il a été installé dans l'Anaconda principal et a changé des versions de bibliothèques (`rich`, `opentelemetry-sdk`…) dont d'autres programmes comme streamlit avaient besoin.

→ **Leçon :** toujours installer les outils d'un projet dans un environnement virtuel (voir 2.5).

#### Solution finale ✅

**a) Créer un environnement virtuel dans le projet et y installer semgrep, bandit et pip-audit :**

```bash
cd safepr
python3 -m venv .venv                        # crée le dossier .venv
.venv/bin/pip install "semgrep<1.183" bandit pip-audit
```

**b) Installer gitleaks à partir du binaire officiel.** gitleaks est écrit en Go, ce n'est pas un paquet Python : on télécharge le programme déjà compilé depuis GitHub.

```bash
curl -LO https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_darwin_x64.tar.gz
curl -LO https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_checksums.txt
grep darwin_x64 gitleaks_8.30.1_checksums.txt | shasum -a 256 -c   # doit afficher OK
tar xzf gitleaks_8.30.1_darwin_x64.tar.gz gitleaks
mv gitleaks .venv/bin/
```

> **Pourquoi vérifier le checksum ?** Le fichier `checksums.txt` contient l'empreinte SHA-256 officielle du binaire. Si l'empreinte du fichier téléchargé est la même, il n'a pas été modifié en route. C'est une bonne habitude de sécurité, et c'est justement le thème du projet.

**c) Annuler les modifications de l'Anaconda principal :** désinstaller semgrep et remettre les anciennes versions des bibliothèques.

> 🔁 **Mise à jour (étape 1) :** semgrep et gitleaks ont ensuite été déplacés dans un environnement séparé, `.tools/`, à cause d'un conflit avec la bibliothèque du LLM. Voir [etape1.md, section 7.1](etape1.md#71-conflit-entre-semgrep-et-la-bibliothèque-du-llm).

**Versions finales :**

| Outil | Version |
|---|---|
| semgrep | 1.182.1 |
| gitleaks | 8.30.1 |
| bandit | dernière |
| pip-audit | dernière |

Pour utiliser les outils ensuite :

```bash
source .venv/bin/activate   # active l'environnement : les outils deviennent disponibles
```

### 4.3 Créer un dépôt de test dont on connaît la réponse

**Problème :** sur un vrai projet, on ne sait pas d'avance où sont les failles. On ne peut donc pas dire si une alerte est vraie ou fausse sans tout analyser à la main.

**Solution :** écrire un petit fichier Flask (`exemples/vuln-sample/app.py`) dans lequel on place exprès :

- **5 vraies failles**,
- **4 pièges** : du code qui **ressemble** à une faille mais n'en est **pas** une.

Comme on connaît la réponse, on peut compter exactement les vrais et faux positifs.

| Ligne | Code | Vérité | Explication |
|---|---|---|---|
| 12 | `STRIPE_KEY = "sk_live_..."` | 🔴 **Vraie** | Une vraie clé de paiement écrite dans le code. |
| 15 | `PASSWORD_ENV_VAR = "DB_PASSWORD"` | 🟢 Piège | C'est le **nom** d'une variable d'environnement, pas un mot de passe. |
| 27 | `"... WHERE name = '" + name + "'"` | 🔴 **Vraie** | L'entrée utilisateur est collée dans le SQL : injection SQL. |
| 36 | `"... WHERE name = ?", (name,)` | 🟢 Piège | Requête **paramétrée** : la base traite `name` comme une donnée, jamais comme du SQL. |
| 44 | `check_output("ping -c 1 " + host, shell=True)` | 🔴 **Vraie** | L'utilisateur peut envoyer `host=x; rm -rf /` : injection de commande. |
| 49 | `check_output("df -h", shell=True)` | 🟢 Piège | `shell=True`, mais la commande est **fixe** : l'utilisateur ne contrôle rien. |
| 55 | `pickle.loads(request.data)` | 🔴 **Vraie** | Charger un pickle envoyé par l'utilisateur peut exécuter son code. |
| 60 | `hashlib.md5(s).hexdigest()` pour un cache | 🟢 Piège | md5 est cassé **pour la sécurité**, mais ici il sert seulement à fabriquer une clé de cache. |
| 65 | `app.run(debug=True, host="0.0.0.0")` | 🔴 **Vraie** | La console de debug est exposée sur le réseau : exécution de code à distance. |

On ajoute aussi un `requirements.txt` avec de vieilles versions (`flask==0.12`, `pyyaml==5.3`) pour tester pip-audit.

> ⚠️ **Ce dossier n'est pas dans git** (il est listé dans `.gitignore`). La fausse clé `sk_live_...` a la forme d'une vraie clé Stripe : la protection de push de GitHub bloquerait l'envoi. Le dossier reste uniquement sur la machine.

### 4.4 Lancer chaque outil sur le dépôt de test

```bash
cd exemples/vuln-sample

# semgrep : --config choisit les jeux de règles, --json donne une sortie lisible par un programme
semgrep scan --config p/python --config p/secrets --json --metrics=off .

# bandit : -r = récursif (tous les fichiers du dossier)
bandit -r .

# gitleaks : "dir" analyse les fichiers du dossier
gitleaks dir .

# pip-audit : vérifie les versions listées dans requirements.txt
pip-audit -r requirements.txt
```

> `--metrics=off` empêche semgrep d'envoyer des statistiques d'usage à ses serveurs.

### 4.5 Comparer chaque alerte à la vérité

Pour chaque alerte, on regarde la ligne indiquée et on la compare au tableau de 4.3 : vraie faille ou piège ?

### 4.6 Essayer sur un vrai projet : `french-gec`

On lance les mêmes outils sur un vrai dépôt pour voir ce qui se passe hors d'un exemple fabriqué.

```bash
cd ../french-gec
gitleaks git . --redact     # "git" analyse TOUT l'historique, --redact masque les secrets trouvés
semgrep scan --config p/python --config p/secrets .
bandit -r .
```

---

## 5. Les résultats

### 5.1 Sur le dépôt de test

| Ligne | Vérité | semgrep | bandit | gitleaks |
|---|---|---|---|---|
| 12 secret | 🔴 vraie | ✅ trouvé | ❌ **raté** | ✅ trouvé |
| 15 `DB_PASSWORD` | 🟢 piège | — | ⚠️ fausse alerte | — |
| 27 SQL | 🔴 vraie | ✅ | ✅ | |
| 36 SQL paramétré | 🟢 piège | — | — | |
| 44 injection cmd | 🔴 vraie | ✅ (3 alertes pour la même ligne) | ✅ | |
| 49 `df -h` | 🟢 piège | — | ⚠️ fausse alerte (×2) | |
| 55 pickle | 🔴 vraie | ❌ **raté** | ✅ | |
| 60 md5 cache | 🟢 piège | ⚠️ fausse alerte | ⚠️ fausse alerte classée **HIGH** | |
| 65 debug | 🔴 vraie | ✅ | ✅ | |

**Score par outil :**

| Outil | Failles trouvées | Fausses alertes | Remarque |
|---|---|---|---|
| **semgrep** | 4 / 5 | 1 | Rate `pickle` avec `p/python`, mais le trouve avec `p/bandit` ou `p/flask`. **Le choix des règles change le résultat.** |
| **bandit** | 4 / 5 | 4, plus 2 remarques inutiles sur `import pickle` et `import subprocess` | Rate le secret. Très bruyant. |
| **gitleaks** | 1 / 1 | 0 | Très précis, mais il ne cherche que les secrets. |
| **pip-audit** | — | — | 18 CVE dans les 3 dépendances. Elles sont réelles, mais le code n'utilise peut-être pas la partie vulnérable. |

### 5.2 Sur `french-gec`

| Outil | Résultat | Analyse |
|---|---|---|
| gitleaks | Aucun secret dans l'historique | ✅ |
| semgrep | Aucune alerte | ✅ |
| bandit | 3 × `B101` : `assert` dans les tests | ⚠️ **Fausse alerte classique** : bandit déconseille `assert` parce que Python les supprime avec l'option `-O`, mais dans des tests c'est normal. |
| bandit | 2 × `B615` : `from_pretrained("moussaKam/barthez")` sans version fixée | 🟡 **Vrai risque, faible** : si quelqu'un modifie le modèle sur Hugging Face, le code charge la nouvelle version sans contrôle. Correction : ajouter `revision="<hash du commit>"`. |

---

## 6. Ce qu'on en retient pour SafePR

| # | Constat | Conséquence pour le projet |
|---|---|---|
| 1 | **Aucun outil seul ne suffit** : semgrep rate pickle, bandit rate le secret. | Combiner plusieurs outils, comme prévu dans l'architecture. |
| 2 | **Tous les pièges se reconnaissent en lisant 2 ou 3 lignes autour.** (`df -h` est constant, md5 sert à un cache, `DB_PASSWORD` est un nom, les `assert` sont dans des tests.) | C'est exactement le rôle de l'**agent Vérificateur** : relire l'alerte **avec le contexte**. |
| 3 | **Une même ligne produit plusieurs alertes** (jusqu'à 5 pour la ligne 44, tous outils confondus). | Il faudra **dédoublonner** par (fichier, ligne, type de faille) avant d'envoyer au LLM, ce qui réduit aussi le coût. |
| 4 | **La gravité donnée par les outils est peu fiable** (md5 de cache classé HIGH). | Le LLM devra **réévaluer** la gravité. |
| 5 | **pip-audit liste toutes les CVE d'une version**, même celles qui ne touchent pas notre code. | L'**agent Dépendances** devra résumer et vérifier l'usage réel. |
| 6 | **Les jeux de règles semgrep comptent.** | Pour l'étape 1, utiliser au moins `p/python` + `p/bandit` (ou `p/flask`). |

---

## 7. Refaire l'étape soi-même

```bash
cd safepr
source .venv/bin/activate

# 1. Vérifier que les outils marchent
semgrep --version     # 1.182.1
gitleaks version      # 8.30.1
bandit --version
pip-audit --version

# 2. Lancer sur l'exemple
cd exemples/vuln-sample
semgrep scan --config p/python --config p/secrets --config p/bandit .
bandit -r .
gitleaks dir .
pip-audit -r requirements.txt

# 3. Exercice : pour chaque alerte, ouvrir app.py à la ligne indiquée
#    et décider vous-même : vraie faille ou piège ? Comparer ensuite au tableau 4.3.
```

**Pour aller plus loin :**

- Lancer `semgrep --config p/python` **sans** `p/bandit` et constater que l'alerte pickle disparaît.
- Essayer `gitleaks git .` sur un autre de tes dépôts pour vérifier qu'aucun secret n'a jamais été commité.

---

**Étape suivante → Étape 1 :** écrire un script Python qui récupère le diff d'un commit, puis un premier agent qui lance semgrep sur les fichiers modifiés et explique chaque alerte en JSON.
