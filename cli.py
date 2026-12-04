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

from agents.code_agent import analyser_commit, rapport_en_json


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
        except (RuntimeError, ValueError) as erreur:
            print(f"[safepr] {erreur}\n[safepr] (ou lance avec --sans-llm)", file=sys.stderr)
            return 2
        print(f"[safepr] LLM : {llm.fournisseur} / {llm.modele}", file=sys.stderr)

    rapport = analyser_commit(args.repo, args.commit, llm)
    texte = rapport_en_json(rapport)
    if args.sortie:
        args.sortie.write_text(texte + "\n", encoding="utf-8")
        print(f"[safepr] {len(rapport.constats)} constat(s) écrit(s) dans {args.sortie}", file=sys.stderr)
    else:
        print(texte)
    return 0


if __name__ == "__main__":
    sys.exit(main())
