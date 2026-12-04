"""Lancement de semgrep et transformation de sa sortie en alertes simples."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

RACINE_PROJET = Path(__file__).resolve().parent.parent

# Jeux de règles utilisés. L'étape 0 a montré que p/python seul rate pickle :
# p/bandit et p/flask complètent la couverture.
JEUX_DE_REGLES = ["p/python", "p/bandit", "p/flask"]

_ORDRE_SEVERITE = {"INFO": 0, "WARNING": 1, "ERROR": 2}


@dataclass
class Alerte:
    """Une alerte semgrep, ou plusieurs alertes regroupées sur la même ligne."""

    fichier: str
    ligne: int
    ligne_fin: int
    regles: list[str] = field(default_factory=list)    # identifiants des règles déclenchées
    messages: list[str] = field(default_factory=list)  # message de chaque règle
    severite: str = "INFO"                             # la plus haute : ERROR > WARNING > INFO


def trouver_semgrep() -> str:
    """Trouve le programme semgrep : variable SEMGREP_BIN, puis .tools/bin/semgrep, puis le PATH."""
    candidats = [os.environ.get("SEMGREP_BIN"), str(RACINE_PROJET / ".tools" / "bin" / "semgrep")]
    for candidat in candidats:
        if candidat and Path(candidat).is_file():
            return candidat
    trouve = shutil.which("semgrep")
    if trouve:
        return trouve
    raise FileNotFoundError("semgrep introuvable (voir docs/etape1.md, section installation)")


def lancer_semgrep(dossier: Path, fichiers: list[str]) -> list[Alerte]:
    """Lance semgrep sur des fichiers d'un dossier et renvoie les alertes brutes."""
    if not fichiers:
        return []
    commande = [trouver_semgrep(), "scan", "--json", "--metrics=off", "--quiet"]
    for jeu in JEUX_DE_REGLES:
        commande += ["--config", jeu]
    commande += fichiers

    resultat = subprocess.run(commande, cwd=dossier, capture_output=True, text=True)
    # Code 0 = rien trouvé, 1 = alertes trouvées. Au-delà, c'est une vraie erreur.
    if resultat.returncode not in (0, 1):
        raise RuntimeError(f"semgrep a échoué (code {resultat.returncode}) : {resultat.stderr[-500:]}")
    return analyser_sortie_semgrep(json.loads(resultat.stdout))


def analyser_sortie_semgrep(sortie: dict) -> list[Alerte]:
    """Transforme le JSON de semgrep en liste d'Alerte (une par résultat)."""
    alertes = []
    for r in sortie.get("results", []):
        alertes.append(
            Alerte(
                fichier=r["path"],
                ligne=r["start"]["line"],
                ligne_fin=r["end"]["line"],
                regles=[r["check_id"]],
                messages=[r["extra"].get("message", "").strip()],
                severite=r["extra"].get("severity", "INFO"),
            )
        )
    return alertes


def garder_lignes_ajoutees(alertes: list[Alerte], lignes_par_fichier: dict[str, set[int]]) -> list[Alerte]:
    """Ne garde que les alertes qui touchent au moins une ligne ajoutée par le commit.

    Une faille déjà présente avant le commit n'est pas la responsabilité de cette PR.
    """
    gardees = []
    for a in alertes:
        lignes = lignes_par_fichier.get(a.fichier, set())
        if any(n in lignes for n in range(a.ligne, a.ligne_fin + 1)):
            gardees.append(a)
    return gardees


def regrouper(alertes: list[Alerte]) -> list[Alerte]:
    """Fusionne les alertes qui tombent sur la même ligne du même fichier.

    L'étape 0 a montré qu'une seule ligne peut déclencher 3 règles ou plus :
    on n'envoie qu'une seule question au LLM par ligne.
    """
    groupes: dict[tuple[str, int], Alerte] = {}
    for a in alertes:
        cle = (a.fichier, a.ligne)
        if cle not in groupes:
            groupes[cle] = Alerte(a.fichier, a.ligne, a.ligne_fin, severite=a.severite)
        g = groupes[cle]
        g.ligne_fin = max(g.ligne_fin, a.ligne_fin)
        for regle, message in zip(a.regles, a.messages):
            if regle not in g.regles:
                g.regles.append(regle)
                g.messages.append(message)
        if _ORDRE_SEVERITE.get(a.severite, 0) > _ORDRE_SEVERITE.get(g.severite, 0):
            g.severite = a.severite
    return sorted(groupes.values(), key=lambda g: (g.fichier, g.ligne))
