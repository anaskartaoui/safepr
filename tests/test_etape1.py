"""Tests de l'étape 1.

Un faux dépôt git est créé pour chaque test, avec deux commits :
- commit 1 : contient déjà une faille (os.system) -> ne doit PAS être signalée (ancienne) ;
- commit 2 : ajoute une injection SQL, un pickle.loads, et une requête SQL sûre (piège).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from agents.code_agent import analyser_commit, demander_au_llm, extrait_numerote
from tools.git_diff import analyser_diff, fichiers_modifies
from tools.semgrep_runner import Alerte, analyser_sortie_semgrep, garder_lignes_ajoutees, regrouper, trouver_semgrep

VERSION_1 = '''import os


def nettoyer(dossier):
    os.system("rm -rf " + dossier)
'''

VERSION_2 = '''import os
import pickle
import sqlite3

from flask import Flask, request

app = Flask(__name__)


def nettoyer(dossier):
    os.system("rm -rf " + dossier)


@app.route("/user")
def user():
    name = request.args.get("name")
    cur = sqlite3.connect("app.db").cursor()
    cur.execute("SELECT * FROM users WHERE name = '" + name + "'")
    return str(cur.fetchall())


@app.route("/user_safe")
def user_safe():
    name = request.args.get("name")
    cur = sqlite3.connect("app.db").cursor()
    cur.execute("SELECT * FROM users WHERE name = ?", (name,))
    return str(cur.fetchall())


@app.route("/load", methods=["POST"])
def load():
    return str(pickle.loads(request.data))
'''
LIGNE_OS_SYSTEM = 11   # ancienne faille (déjà dans le commit 1)
LIGNE_SQL = 18         # nouvelle faille
LIGNE_SQL_SURE = 26    # piège
LIGNE_PICKLE = 32      # nouvelle faille


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


@pytest.fixture
def depot(tmp_path: Path) -> Path:
    repo = tmp_path / "depot"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "app.py").write_text(VERSION_1)
    (repo / "README.md").write_text("doc\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "v1")
    (repo / "app.py").write_text(VERSION_2)
    _git(repo, "commit", "-qam", "v2")
    return repo


# ---------- git_diff ----------

def test_analyser_diff_lit_les_entetes_de_bloc():
    diff = (
        "+++ b/a.py\n"
        "@@ -1,0 +2,3 @@\n"      # 3 lignes ajoutées à partir de 2
        "@@ -10 +14 @@\n"        # 1 ligne (le nombre est omis quand il vaut 1)
        "@@ -20,2 +17,0 @@\n"    # 0 ligne ajoutée (suppression pure)
        "+++ b/dossier/b.py\n"
        "@@ -0,0 +1,2 @@\n"
    )
    fichiers = analyser_diff(diff)
    assert [f.chemin for f in fichiers] == ["a.py", "dossier/b.py"]
    assert fichiers[0].lignes_ajoutees == {2, 3, 4, 14}
    assert fichiers[1].lignes_ajoutees == {1, 2}


def test_fichiers_modifies_sur_un_vrai_commit(depot):
    (f,) = fichiers_modifies(depot, "HEAD")   # README.md n'a pas changé dans le commit 2
    assert f.chemin == "app.py"
    assert LIGNE_SQL in f.lignes_ajoutees and LIGNE_PICKLE in f.lignes_ajoutees
    assert LIGNE_OS_SYSTEM not in f.lignes_ajoutees   # ligne inchangée


def test_premier_commit_du_depot(depot):
    """Le tout premier commit n'a pas de parent : tout son contenu compte comme ajouté."""
    fichiers = {f.chemin: f for f in fichiers_modifies(depot, "HEAD~1")}
    assert fichiers["app.py"].lignes_ajoutees == set(range(1, 6))


# ---------- semgrep_runner (sans lancer semgrep) ----------

def _resultat(ligne, regle, severite="ERROR"):
    return {"path": "app.py", "start": {"line": ligne}, "end": {"line": ligne},
            "check_id": regle, "extra": {"message": f"msg {regle}", "severity": severite}}


def test_filtrer_puis_regrouper():
    alertes = analyser_sortie_semgrep({"results": [
        _resultat(11, "r.os-system"),                 # ligne ancienne -> retirée
        _resultat(18, "r.sql-a", "WARNING"),
        _resultat(18, "r.sql-b", "ERROR"),            # même ligne -> fusionnée
        _resultat(32, "r.pickle"),
    ]})
    gardees = regrouper(garder_lignes_ajoutees(alertes, {"app.py": {18, 32}}))
    assert [(a.ligne, a.regles, a.severite) for a in gardees] == [
        (18, ["r.sql-a", "r.sql-b"], "ERROR"),
        (32, ["r.pickle"], "ERROR"),
    ]


# ---------- dialogue avec le LLM (faux LLM) ----------

class FauxLLM:
    """Remplace le vrai LLM : renvoie des réponses écrites à l'avance et note les questions."""

    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.questions = []

    def demander_json(self, systeme, utilisateur):
        self.questions.append(utilisateur)
        return self.reponses.pop(0)


BONNE_REPONSE = json.dumps({"type_faille": "Injection SQL", "gravite": "haute", "explication": "..."})


def test_reponse_invalide_puis_corrigee():
    llm = FauxLLM(["pas du json", BONNE_REPONSE])
    reponse = demander_au_llm(llm, "question")
    assert reponse.type_faille == "Injection SQL"
    assert "invalide" in llm.questions[1]      # la 2e question montre l'erreur au LLM


def test_gravite_hors_liste_refusee():
    mauvaise = json.dumps({"type_faille": "x", "gravite": "énorme", "explication": "y"})
    assert demander_au_llm(FauxLLM([mauvaise, mauvaise]), "q") is None


def test_extrait_numerote_marque_les_lignes_de_l_alerte():
    texte = extrait_numerote("a\nb\nc\nd\ne", 3, 3, marge=1)
    assert texte.splitlines() == ["    2 | b", "»   3 | c", "    4 | d"]


# ---------- de bout en bout, avec le vrai semgrep ----------

def _semgrep_disponible() -> bool:
    try:
        trouver_semgrep()
        return True
    except FileNotFoundError:
        return False


@pytest.mark.semgrep
@pytest.mark.skipif(not _semgrep_disponible(), reason="semgrep non installé")
def test_bout_en_bout_sans_llm(depot):
    rapport = analyser_commit(depot, "HEAD")
    lignes = {c.ligne for c in rapport.constats}
    assert rapport.fichiers_analyses == ["app.py"]
    assert LIGNE_SQL in lignes                  # nouvelle faille trouvée
    assert LIGNE_PICKLE in lignes               # nouvelle faille trouvée
    assert LIGNE_OS_SYSTEM not in lignes        # ancienne faille ignorée
    assert LIGNE_SQL_SURE not in lignes         # piège non signalé
    assert len(lignes) == len(rapport.constats) # une seule entrée par ligne


@pytest.mark.semgrep
@pytest.mark.skipif(not _semgrep_disponible(), reason="semgrep non installé")
def test_bout_en_bout_le_llm_ne_choisit_pas_l_emplacement(depot):
    """Même si le LLM écrit n'importe quoi, fichier/ligne/règles viennent de l'outil."""
    rapport_brut = analyser_commit(depot, "HEAD")
    n = len(rapport_brut.constats)
    llm = FauxLLM([BONNE_REPONSE] * n)
    rapport = analyser_commit(depot, "HEAD", llm)
    assert [(c.fichier, c.ligne, c.regles) for c in rapport.constats] == \
           [(c.fichier, c.ligne, c.regles) for c in rapport_brut.constats]
    assert all(c.type_faille == "Injection SQL" for c in rapport.constats)
    assert all("»" in q for q in llm.questions)   # le LLM a bien reçu le code


def test_messages_longs_coupes_dans_la_question():
    from agents.code_agent import construire_question
    alerte = Alerte("app.py", 1, 1, regles=["r"], messages=["x " * 2000], severite="ERROR")
    assert len(construire_question(alerte, "code")) < 800
