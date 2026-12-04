"""Point d'entrée en ligne de commande.

Exemples :
    python cli.py --repo ../mon-projet --commit HEAD
    python cli.py --repo ../mon-projet --commit a1b2c3d --sans-llm
    python cli.py --repo ../mon-projet --commit HEAD --sortie rapport.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    from agents.code_agent import analyser_commit, rapport_en_json
except ModuleNotFoundError as erreur:
    sys.exit(
        f"[safepr] Module manquant : {erreur.name}\n"
        "[safepr] Active d'abord l'environnement du projet :  source .venv/bin/activate"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="SafePR : analyse de sécurité d'un commit")
    parser.add_argument("--repo", type=Path, default=Path("."), help="chemin du dépôt git (défaut : .)")
    parser.add_argument("--commit", default="HEAD", help="commit à analyser (défaut : HEAD)")
    parser.add_argument("--sans-llm", action="store_true", help="ne pas appeler le LLM (alertes brutes)")
    parser.add_argument("--fournisseur", help="mistral ou groq (sinon : LLM_FOURNISSEUR dans .env)")
    parser.add_argument("--sortie", type=Path, help="écrire le rapport JSON dans ce fichier")
    args = parser.parse_args()

    llm = None
    if not args.sans_llm:
        from agents.llm import ClientLLM

        try:
            llm = ClientLLM(fournisseur=args.fournisseur)
        except ModuleNotFoundError as erreur:
            print(f"[safepr] Module manquant : {erreur.name}\n"
                  "[safepr] Active d'abord l'environnement du projet :  source .venv/bin/activate", file=sys.stderr)
            return 2
        except (RuntimeError, ValueError) as erreur:
            print(f"[safepr] {erreur}\n[safepr] (ou lance avec --sans-llm)", file=sys.stderr)
            return 2
        print(f"[safepr] LLM : {llm.fournisseur} / {llm.modele}", file=sys.stderr)

    try:
        rapport = analyser_commit(args.repo, args.commit, llm)
    except Exception as erreur:
        code = getattr(erreur, "status_code", None)  # erreurs HTTP renvoyées par l'API du LLM
        if code is None:
            raise
        conseils = {
            401: "clé API invalide : vérifie la clé dans .env",
            402: "le compte n'a pas d'offre active : active l'offre gratuite dans la console du fournisseur",
            404: "modèle inconnu : vérifie LLM_MODELE dans .env",
            429: "limite de débit atteinte : réessaie plus tard ou change de fournisseur",
        }
        print(f"[safepr] Erreur {code} de l'API du LLM : {conseils.get(code, erreur)}", file=sys.stderr)
        return 3
    texte = rapport_en_json(rapport)
    if args.sortie:
        args.sortie.write_text(texte + "\n", encoding="utf-8")
        print(f"[safepr] {len(rapport.constats)} constat(s) écrit(s) dans {args.sortie}", file=sys.stderr)
    else:
        print(texte)
    return 0


if __name__ == "__main__":
    sys.exit(main())
