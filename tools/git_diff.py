"""Lecture d'un commit git : quels fichiers ont changé, et quelles lignes ont été ajoutées.

Tout passe par des commandes git en lecture seule. Le code du commit n'est jamais exécuté.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# Un en-tête de bloc dans un diff ressemble à : @@ -12,3 +14,5 @@
# "+14,5" veut dire : dans la nouvelle version, 5 lignes à partir de la ligne 14.
_ENTETE_BLOC = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


@dataclass
class FichierModifie:
    chemin: str                                      # chemin relatif dans le dépôt
    lignes_ajoutees: set[int] = field(default_factory=set)


def _git(repo: Path, *args: str) -> str:
    """Lance une commande git dans le dépôt et renvoie sa sortie texte."""
    resultat = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return resultat.stdout


def resoudre_commit(repo: Path, commit: str) -> str:
    """Transforme 'HEAD', une branche ou un hash court en hash complet (et vérifie qu'il existe)."""
    return _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").strip()


def fichiers_modifies(repo: Path, commit: str) -> list[FichierModifie]:
    """Liste les fichiers ajoutés ou modifiés par le commit, avec les numéros des lignes ajoutées.

    --unified=0 : aucune ligne de contexte, on ne voit que les lignes changées.
    --diff-filter=AM : seulement les fichiers Ajoutés ou Modifiés (pas les supprimés).
    """
    diff = _git(
        repo, "show", "--format=", "--unified=0", "--no-color", "--diff-filter=AM", commit
    )
    return analyser_diff(diff)


def analyser_diff(diff: str) -> list[FichierModifie]:
    """Lit un diff unifié et en extrait, pour chaque fichier, les lignes ajoutées."""
    fichiers: list[FichierModifie] = []
    courant: FichierModifie | None = None

    for ligne in diff.splitlines():
        if ligne.startswith("+++ "):
            # "+++ b/chemin/fichier.py" : début d'un nouveau fichier
            cible = ligne[4:]
            if cible == "/dev/null":
                courant = None
                continue
            courant = FichierModifie(chemin=cible[2:] if cible.startswith("b/") else cible)
            fichiers.append(courant)
        elif courant is not None:
            m = _ENTETE_BLOC.match(ligne)
            if m:
                debut = int(m.group(1))
                nombre = int(m.group(2)) if m.group(2) is not None else 1
                courant.lignes_ajoutees.update(range(debut, debut + nombre))

    return fichiers


def contenu_au_commit(repo: Path, commit: str, chemin: str) -> str:
    """Contenu d'un fichier tel qu'il est dans le commit (pas dans le dossier de travail)."""
    return _git(repo, "show", f"{commit}:{chemin}")


def extraire_fichiers(repo: Path, commit: str, chemins: list[str], destination: Path) -> None:
    """Copie les fichiers du commit dans un dossier, pour pouvoir les analyser sans toucher au dépôt."""
    destination = destination.resolve()
    for chemin in chemins:
        cible = (destination / chemin).resolve()
        # Garde-fou : un chemin du type "../../x" ne doit jamais sortir du dossier de destination.
        if not cible.is_relative_to(destination):
            raise ValueError(f"Chemin suspect refusé : {chemin}")
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_text(contenu_au_commit(repo, commit, chemin), encoding="utf-8")
