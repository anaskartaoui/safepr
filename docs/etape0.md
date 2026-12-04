# Étape 0 : découvrir les outils

Date : 3 décembre 2026

## Installation (Mac Intel, macOS 13)

Tout est installé dans l'environnement virtuel du projet, sans toucher au Python système :

```bash
python3 -m venv .venv
.venv/bin/pip install "semgrep<1.183" bandit pip-audit
# gitleaks : binaire officiel (checksum vérifié) copié dans .venv/bin/
source .venv/bin/activate
```

| Outil | Version | Remarque |
|---|---|---|
| semgrep | 1.182.1 | Depuis la 1.183, semgrep ne fournit plus de binaire pour Mac Intel. Il faut donc rester sur 1.182 ou utiliser Docker. |
| gitleaks | 8.30.1 | `brew install` compile OCaml/Go depuis les sources sur macOS 13 : trop long. |
| bandit | dernière | |
| pip-audit | dernière | |

## Jeu de test : `exemples/vuln-sample/`

Un petit fichier Flask contenant **5 vraies failles** et **4 pièges**, c'est-à-dire du code qui ressemble à une faille sans en être une. Comme on connaît la réponse, on peut compter exactement les vrais et les faux positifs.

| Ligne | Code | Vérité |
|---|---|---|
| 12 | clé Stripe `sk_live_…` en dur | **Vraie** faille |
| 15 | `PASSWORD_ENV_VAR = "DB_PASSWORD"` | Piège (nom de variable, pas un secret) |
| 27 | SQL concaténé avec une entrée utilisateur | **Vraie** faille |
| 36 | SQL paramétré (`?`) | Piège |
| 44 | `subprocess(..., shell=True)` avec une entrée utilisateur | **Vraie** faille |
| 49 | `shell=True` avec la commande constante `df -h` | Piège |
| 55 | `pickle.loads(request.data)` | **Vraie** faille |
| 60 | `md5` utilisé comme clé de cache | Piège |
| 65 | `app.run(debug=True, host="0.0.0.0")` | **Vraie** faille |

`requirements.txt` épingle aussi d'anciennes versions (`flask==0.12`, `pyyaml==5.3`).

## Résultats

| Ligne | Vérité | semgrep `p/python`+`p/secrets` | bandit | gitleaks |
|---|---|---|---|---|
| 12 secret | vraie | ✅ | ❌ **raté** | ✅ |
| 15 `DB_PASSWORD` | piège | — | ⚠️ FP (B105) | — |
| 27 SQL | vraie | ✅ | ✅ | |
| 36 SQL paramétré | piège | — | — | |
| 44 cmd injection | vraie | ✅ (×3 doublons) | ✅ | |
| 49 `df -h` | piège | — | ⚠️ FP (B602, B607) | |
| 55 pickle | vraie | ❌ **raté** | ✅ | |
| 60 md5 cache | piège | ⚠️ FP | ⚠️ FP (B324, HIGH) | |
| 65 debug | vraie | ✅ | ✅ | |

Bandit signale aussi `import pickle` et `import subprocess` (B403, B404). Ce ne sont que des remarques sur les imports : du bruit, sans faille réelle.

**Bilan sur l'exemple :**

- **semgrep** : 4 failles sur 5 et 1 faux positif. Il produit aussi 3 alertes pour la seule ligne 44. Il ne trouve `pickle` qu'avec `--config p/bandit` ou `p/flask`, donc **le choix des jeux de règles change les résultats**.
- **bandit** : 4 failles sur 5 et **6 alertes inutiles** (4 faux positifs et 2 remarques sur des imports). Il rate le secret, et sa gravité « HIGH » sur md5 est trompeuse.
- **gitleaks** : 1 secret sur 1, aucun faux positif. Il est très ciblé.
- **pip-audit** : 18 vulnérabilités connues dans les 3 dépendances. Elles sont réelles, mais il faudrait vérifier si le code utilise vraiment la partie vulnérable.

## Sur un vrai dépôt : `french-gec`

- gitleaks (tout l'historique git) : aucune fuite.
- semgrep : aucune alerte.
- bandit : 5 alertes.
  - `B101` × 3 : des `assert` dans des tests. **Faux positif classique** : les asserts sont normaux dans les tests.
  - `B615` × 2 : `from_pretrained("moussaKam/barthez")` sans `revision=` fixée. **Vrai risque**, mais faible : si le modèle Hugging Face est modifié en amont, le code charge la nouvelle version sans contrôle.

## Ce que ça apprend pour SafePR

1. **Aucun outil seul ne suffit.** semgrep rate pickle et bandit rate le secret. Les combiner est justifié.
2. **Les faux positifs viennent du manque de contexte.** Tous les pièges (`df -h` constant, md5 pour un cache, nom de variable, asserts dans des tests) se reconnaissent **en lisant 2 ou 3 lignes autour**. C'est exactement le rôle prévu pour l'agent Vérificateur.
3. **Il faut dédoublonner.** Une même ligne peut produire 3 à 5 alertes entre outils et règles. Il faudra regrouper par (fichier, ligne, type de faille) avant d'envoyer au LLM.
4. **La gravité donnée par les outils est peu fiable** (md5 de cache classé HIGH). Le LLM doit la réévaluer.
5. **pip-audit est bruyant par nature.** Il liste toutes les CVE d'une version. L'agent Dépendances devra résumer et vérifier l'usage réel.

## Commandes utilisées

```bash
semgrep scan --config p/python --config p/secrets --json --metrics=off -q .
gitleaks dir .  --report-format json --report-path out.json   # fichiers
gitleaks git .  --redact                                      # historique git
bandit -r . -f json
pip-audit -r requirements.txt
```
