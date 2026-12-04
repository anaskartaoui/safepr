"""Agent Code : lance semgrep sur les fichiers modifiés par un commit et explique chaque alerte.

Répartition des rôles (garde-fou « sources obligatoires ») :
- l'OUTIL fournit le fichier, la ligne et les règles : le LLM ne peut pas inventer un emplacement ;
- le LLM fournit le type de faille, la gravité et l'explication.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from tools.git_diff import contenu_au_commit, extraire_fichiers, fichiers_modifies, resoudre_commit
from tools.semgrep_runner import Alerte, garder_lignes_ajoutees, lancer_semgrep, regrouper

Gravite = Literal["critique", "haute", "moyenne", "basse"]

EXTENSIONS_ANALYSEES = {".py"}
LIGNES_DE_CONTEXTE = 6
LONGUEUR_MAX_MESSAGE = 400  # les messages semgrep dépassent souvent 2 000 caractères : on économise les tokens


# ---------- Format de sortie (JSON strict) ----------

class Constat(BaseModel):
    fichier: str
    ligne: int
    type_faille: str
    gravite: Gravite
    explication: str
    regles: list[str] = Field(description="Règles semgrep à l'origine de l'alerte (la source)")


class Rapport(BaseModel):
    commit: str
    fichiers_analyses: list[str]
    constats: list[Constat]


class ReponseLLM(BaseModel):
    """Ce qu'on attend du LLM, et seulement ça."""

    type_faille: str
    gravite: Gravite
    explication: str


class LLM(Protocol):
    def demander_json(self, systeme: str, utilisateur: str) -> str: ...


# ---------- Dialogue avec le LLM ----------

PROMPT_SYSTEME = """Tu es un expert en sécurité applicative qui relit une pull request.
On te donne une alerte d'un outil d'analyse statique (semgrep) et le code autour.
Réponds UNIQUEMENT avec un objet JSON de la forme :
{"type_faille": "...", "gravite": "critique|haute|moyenne|basse", "explication": "..."}

- type_faille : nom court et standard (ex. "Injection SQL", "Injection de commande",
  "Désérialisation non sûre", "Mode debug activé").
- gravite : ton propre jugement d'après le code, pas seulement celui de l'outil.
- explication : 2 à 4 phrases en français, simples : ce qui est dangereux, comment un attaquant
  l'exploiterait, et comment corriger. Ne parle que de ce qui est visible dans le code fourni."""


def extrait_numerote(contenu: str, debut: int, fin: int, marge: int = LIGNES_DE_CONTEXTE) -> str:
    """Renvoie les lignes [debut-marge, fin+marge] numérotées ; les lignes de l'alerte sont marquées »."""
    lignes = contenu.splitlines()
    bas, haut = max(1, debut - marge), min(len(lignes), fin + marge)
    sortie = []
    for n in range(bas, haut + 1):
        marque = "»" if debut <= n <= fin else " "
        sortie.append(f"{marque}{n:4d} | {lignes[n - 1]}")
    return "\n".join(sortie)


def _couper(texte: str, n: int = LONGUEUR_MAX_MESSAGE) -> str:
    texte = " ".join(texte.split())  # retire retours à la ligne et espaces multiples
    return texte if len(texte) <= n else texte[:n] + "…"


def construire_question(alerte: Alerte, contenu: str) -> str:
    regles = "\n".join(f"- {r} : {_couper(m)}" for r, m in zip(alerte.regles, alerte.messages))
    return (
        f"Fichier : {alerte.fichier}, ligne {alerte.ligne}\n"
        f"Sévérité donnée par l'outil : {alerte.severite}\n"
        f"Règles déclenchées :\n{regles}\n\n"
        f"Code (les lignes marquées » sont celles de l'alerte) :\n{extrait_numerote(contenu, alerte.ligne, alerte.ligne_fin)}"
    )


def demander_au_llm(llm: LLM, question: str) -> ReponseLLM | None:
    """Pose la question ; si la réponse n'est pas du JSON valide, réessaie une fois en montrant l'erreur."""
    message = question
    for _ in range(2):
        brut = llm.demander_json(PROMPT_SYSTEME, message)
        try:
            return ReponseLLM.model_validate_json(brut)
        except ValidationError as erreur:
            message = (
                f"{question}\n\nTa réponse précédente était invalide :\n{brut[:500]}\n"
                f"Erreur : {erreur.errors()[0]['msg']}. Renvoie uniquement le JSON demandé."
            )
    return None


# ---------- Sans LLM : traduction directe de l'outil ----------

_GRAVITE_OUTIL: dict[str, Gravite] = {"ERROR": "haute", "WARNING": "moyenne", "INFO": "basse"}


def constat_sans_llm(alerte: Alerte) -> Constat:
    return Constat(
        fichier=alerte.fichier,
        ligne=alerte.ligne,
        type_faille=alerte.regles[0].split(".")[-1],
        gravite=_GRAVITE_OUTIL.get(alerte.severite, "basse"),
        explication=" | ".join(alerte.messages),
        regles=alerte.regles,
    )


# ---------- L'agent ----------

def analyser_commit(repo: Path, commit: str, llm: LLM | None = None) -> Rapport:
    """Analyse un commit. Sans LLM (llm=None), renvoie les alertes de l'outil telles quelles."""
    repo = Path(repo)
    commit = resoudre_commit(repo, commit)

    # 1. Quels fichiers Python ont changé, et quelles lignes ont été ajoutées ?
    modifies = [f for f in fichiers_modifies(repo, commit) if Path(f.chemin).suffix in EXTENSIONS_ANALYSEES]
    chemins = [f.chemin for f in modifies]
    lignes_par_fichier = {f.chemin: f.lignes_ajoutees for f in modifies}

    # 2. Copier ces fichiers (version du commit) dans un dossier temporaire et y lancer semgrep.
    with tempfile.TemporaryDirectory(prefix="safepr-") as tmp:
        extraire_fichiers(repo, commit, chemins, Path(tmp))
        alertes = lancer_semgrep(Path(tmp), chemins)

    # 3. Ne garder que les lignes ajoutées par le commit, puis une alerte par ligne.
    alertes = regrouper(garder_lignes_ajoutees(alertes, lignes_par_fichier))

    # 4. Pour chaque alerte, demander une explication au LLM.
    contenus = {c: contenu_au_commit(repo, commit, c) for c in {a.fichier for a in alertes}}
    constats = []
    for alerte in alertes:
        if llm is None:
            constats.append(constat_sans_llm(alerte))
            continue
        reponse = demander_au_llm(llm, construire_question(alerte, contenus[alerte.fichier]))
        if reponse is None:
            # Le LLM n'a pas su répondre correctement : on garde l'alerte de l'outil, on ne la perd pas.
            print(f"[safepr] réponse LLM invalide pour {alerte.fichier}:{alerte.ligne}, alerte brute gardée", file=sys.stderr)
            constats.append(constat_sans_llm(alerte))
            continue
        constats.append(
            Constat(
                fichier=alerte.fichier,   # vient de l'outil
                ligne=alerte.ligne,       # vient de l'outil
                regles=alerte.regles,     # vient de l'outil
                **reponse.model_dump(),   # vient du LLM
            )
        )

    return Rapport(commit=commit, fichiers_analyses=chemins, constats=constats)


def rapport_en_json(rapport: Rapport) -> str:
    return json.dumps(rapport.model_dump(), ensure_ascii=False, indent=2)
