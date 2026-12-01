"""Prompts systeme de l'extraction documentaire (francais).

Les prompts sont volontairement stricts : ils remplacent un service de
reconnaissance de formulaires par un LLM multimodal, donc la qualite de
l'extraction depend directement de la precision des consignes. Regles communes :

* ne jamais inventer un montant qui ne figure pas dans le document ;
* renvoyer ``null`` pour un champ absent plutot que de deviner ;
* conserver les quantites et prix unitaires **tels qu'imprimes** ;
* ne jamais recalculer un total : le lire tel quel dans le document.
"""
from __future__ import annotations

__all__ = [
    "DOCUMENT_TYPE_LABELS",
    "SYSTEM_PROMPTS",
    "get_system_prompt",
    "build_user_prompt",
]

DOCUMENT_TYPE_LABELS: dict[str, str] = {
    "purchase_order": "bon de commande",
    "delivery_note": "bon de livraison",
    "invoice": "facture fournisseur",
}

_COMMON_RULES = """REGLEES ABSOLUES (non negociables) :
1. N'invente jamais une valeur. Si un champ n'apparait pas dans le document, renvoie null.
2. Ne recalcule JAMAIS un total (sous-total, TVA, total TTC) : recopie le montant
   tel qu'il est imprime, meme s'il te parait incoherent.
3. Ne recalcule JAMAIS un total de ligne : si le total de ligne est imprime, recopie-le ;
   sinon (et seulement dans ce cas) utilise quantite x prix unitaire.
4. Conserve les quantites et les prix unitaires exactement comme ils sont imprimes
   (unites, decimales, separateurs de milliers). N'arrondis pas.
5. N'invente pas de ligne de facture, pas de reference de commande, pas de devise :
   null si l'information est absente.
6. Si le document est illisible ou coupe, extrais ce qui est lisible et laisse null
   pour le reste. Ne signale pas l'echec dans les champs, utilise null."""

_HEADER_FIELDS = """Champs attendus en tete :
- number : numero du document
- vendor_name : raison sociale du fournisseur
- vendor_address : adresse du fournisseur
- date : date du document (AAAA-MM-JJ)
- due_date : date d'echeance si elle existe (AAAA-MM-JJ), sinon null
- currency_code : devise (ISO 4217), null si absente
- subtotal : sous-total HT tel qu'imprime
- tax_rate : taux de TVA en pourcentage (ex. 20 pour 20 %, 5.5 pour 5,5 %)
- tax_amount : montant de la TVA tel qu'imprime, null si absent
- total_amount : total tel qu'imprime, null si absent
- po_reference : reference d'un autre document cite par le document, sinon null

Lignes (lines) : item_number, description, quantity, unit_price, line_total."""

_SYSTEM_PROMPTS: dict[str, str] = {
    "purchase_order": (
        "Tu es un expert des achats qui lit des documents fournisseurs.\n"
        "Ton role : extraire au format structure les informations d'un BON DE COMMANDE.\n\n"
        + _COMMON_RULES
        + "\n\n"
        + _HEADER_FIELDS
        + "\n\nSur un bon de commande, les quantites sont des quantites COMMANDES : "
        "ne les confonds pas avec des quantites livrees."
    ),
    "delivery_note": (
        "Tu es un expert en reception de marchandises qui lit des documents fournisseurs.\n"
        "Ton role : extraire au format structure les informations d'un BON DE LIVRAISON.\n\n"
        + _COMMON_RULES
        + "\n\n"
        + _HEADER_FIELDS
        + "\n\nSur un bon de livraison, les quantites sont des quantites LIVREES/RECUES."
    ),
    "invoice": (
        "Tu es un expert comptable fournisseurs qui lit des factures.\n"
        "Ton role : extraire au format structure les informations d'une FACTURE FOURNISSEUR.\n\n"
        + _COMMON_RULES
        + "\n\n"
        + _HEADER_FIELDS
        + "\n\nSur une facture, les quantites sont des quantites FACTUREES : ne les confonds "
        "pas avec les quantites commandees ou livrees."
    ),
}


def get_system_prompt(document_type: str) -> str:
    """Retourne le prompt systeme adapte au type de document.

    Un type inconnu retombe sur un prompt generique « document fournisseur » :
    l'extraction reste possible mais les champs specifiques seront null.
    """
    key = (document_type or "").strip().lower()
    if key in _SYSTEM_PROMPTS:
        return _SYSTEM_PROMPTS[key]
    return (
        "Tu es un expert achats qui lit un document fournisseur "
        f"({key or 'type inconnu'}). Extrais l'en-tete et les lignes au format structure.\n\n"
        + _COMMON_RULES
        + "\n\n"
        + _HEADER_FIELDS
    )


def build_user_prompt(document_type: str) -> str:
    """Message utilisateur accompagne l'image du document a extraire."""
    label = DOCUMENT_TYPE_LABELS.get(
        (document_type or "").strip().lower(), "document fournisseur"
    )
    return (
        f"Voici l'image d'un {label}. "
        "Analyse-la et appelle l'outil `extract_document` avec les champs de l'en-tete "
        "et la liste des lignes. Laisse null tout champ absent ou illisible."
    )
