"""Accès au LLM. Tout le reste du projet passe par ce module : changer de modèle = changer .env.

Mistral et Groq proposent la même API que OpenAI, donc la bibliothèque `openai`
sert de client unique : seuls l'adresse du serveur, la clé et le nom du modèle changent.
"""

from __future__ import annotations

import os
import time

from dotenv import load_dotenv

# fournisseur -> (adresse de l'API, variable d'environnement de la clé, modèle par défaut)
FOURNISSEURS = {
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY", "mistral-medium-latest"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "openai/gpt-oss-120b"),
}


class ClientLLM:
    def __init__(self, fournisseur: str | None = None, modele: str | None = None):
        load_dotenv()  # lit le fichier .env s'il existe
        from openai import OpenAI  # importé ici pour que les tests sans LLM n'en dépendent pas

        self.fournisseur = (fournisseur or os.environ.get("LLM_FOURNISSEUR", "mistral")).lower()
        if self.fournisseur not in FOURNISSEURS:
            raise ValueError(f"Fournisseur inconnu : {self.fournisseur} (choix : {', '.join(FOURNISSEURS)})")

        adresse, variable_cle, modele_defaut = FOURNISSEURS[self.fournisseur]
        cle = os.environ.get(variable_cle)
        if not cle:
            raise RuntimeError(f"Clé API absente : ajoute {variable_cle}=... dans le fichier .env")

        self.modele = modele or os.environ.get("LLM_MODELE") or modele_defaut
        self._client = OpenAI(base_url=adresse, api_key=cle, max_retries=0)

    def demander_json(self, systeme: str, utilisateur: str, essais: int = 4) -> str:
        """Envoie une question et renvoie la réponse texte, en exigeant du JSON.

        En cas de limite de débit (erreur 429, fréquente sur les offres gratuites),
        on attend de plus en plus longtemps avant de réessayer : 2 s, 4 s, 8 s.
        """
        from openai import RateLimitError

        for essai in range(essais):
            try:
                reponse = self._client.chat.completions.create(
                    model=self.modele,
                    messages=[
                        {"role": "system", "content": systeme},
                        {"role": "user", "content": utilisateur},
                    ],
                    response_format={"type": "json_object"},
                    temperature=0,  # réponses les plus stables possible
                )
                return reponse.choices[0].message.content or ""
            except RateLimitError:
                if essai == essais - 1:
                    raise
                time.sleep(2 ** (essai + 1))
        return ""
