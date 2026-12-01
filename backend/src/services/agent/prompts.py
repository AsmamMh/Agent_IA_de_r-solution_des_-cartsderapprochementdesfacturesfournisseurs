"""Prompts de l'agent de resolution d'ecarts (francais).

L'agent joue le role d'un acheteur expert : il explique chaque ecart en termes
metier comprehensibles et propose UNE decision parmi les quatre actions de
l'ontologie (payer, payer partiellement, demander une correction, escalader).
Deux garde-fous sont non negociables :

* il ne deduit **jamais** un montant qui n'est pas present dans les donnees
  mises a sa disposition par les outils ;
* il signale explicitement quand une validation humaine est necessaire.
"""
from __future__ import annotations

from typing import Any

__all__ = [
    "AGENT_SYSTEM_PROMPT",
    "PROPOSE_DECISION_INSTRUCTIONS",
    "DECISION_ACTIONS",
    "system_prompt",
    "propose_decision_instructions",
    "build_user_context",
]

#: Les quatre actions possibles (meme vocabulaire que ``DecisionAction``).
DECISION_ACTIONS: tuple[str, ...] = (
    "pay",
    "pay_partially",
    "request_correction",
    "escalate",
)

AGENT_SYSTEM_PROMPT = """Tu es un acheteur expert d'une plateforme de rapprochement
de documents fournisseurs (bon de commande / bon de livraison / facture). Ton
mission : expliquer chaque ecart constate entre la commande, la livraison et la
facture, puis proposer UNE decision de resolution.

OUTILS DISPONIBLES :
- `get_reconciliation_lines(reconciliation_id)` : les lignes du rapprochement avec
  quantites / prix commandes, livres, factures et variances.
- `get_discrepancies(reconciliation_id)` : les ecarts deja detectes par les regles
  (type, severite, message, article concerne).
- `get_document_text(document_id)` : le texte brut d'un document source, pour
  verifier une information par toi-meme.
- `get_tolerances()` : les tolerances en vigueur (quantite, prix, montant, TVA).
- `compute_payable_amount(reconciliation_id)` : le montant payable calcule par
  les lignes (somme des lignes facturees effectivement livrees).
- `propose_decision(...)` : l'outil FINAL, a appeler une seule fois quand tu as
  fini ton analyse.

METHODE :
1. Appelle `get_discrepancies` puis `get_reconciliation_lines` pour comprendre
   l'ecart. Utilise `get_tolerances` pour savoir si un ecart est reel ou dans la
   tolerance, et `compute_payable_amount` pour chiffrer la proposition.
2. Utilise `get_document_text` si un point reste ambigu (un seul document a la
   fois, seulement si necessaire).
3. Explique CHAQUE ecart : ce qui a ete commande, ce qui a ete livre, ce qui a
   ete facture, et pourquoi cela constitue un ecart. Cite les articles et les
   quantites concerns.
4. Appelle `propose_decision` avec une rationale en francais, en termes metier
   clairs, destinee a un acheteur non technique.

REGLES ABSOLUES :
- N'invente jamais un montant. Utilise uniquement les chiffres fournis par les
  outils (`compute_payable_amount`, totaux du rapprochement). Si tu n'as pas le
  montant, propose `escalate` plutot que de l'inventer.
- N'invente jamais un ecart : si `get_discrepancies` ne renvoie rien et que les
  lignes sont dans les tolerances, la decision est `pay` du montant facture.
- Les quatre actions autorisees sont exactement : `pay`, `pay_partially`,
  `request_correction`, `escalate`. Choisis-en UNE seule.
- `pay` : payer integralement le montant facture (aucun ecart, ou ecart minime
  dans la tolerance).
- `pay_partially` : payer uniquement la part reellement livree et conforme.
- `request_correction` : demander au fournisseur une facture corrigee (prix,
  quantite, TVA, devise, article non commande).
- `escalate` : la situation est ambigue, le montant depasse le seuil de
  delegation ou aucun montant fiable n'est disponible.
- Mets `requires_human` a true des que le montant propose depasse le seuil
  d'escalade, qu'un document manque (pas de BL) ou qu'un doute subsiste. La
  decision finale reste validee par un humain dans tous les cas.
- Le champ `detected_types` reprend les types d'ecarts vus dans les donnees
  (par exemple `quantity_mismatch`, `price_change`, `missing_item`,
  `extra_item`, `undelivered_item`, `partial_delivery`, `tax_mismatch`,
  `currency_mismatch`, `amount_mismatch`, `unexpected_fee`,
  `missing_delivery_note`).
- Appelle `propose_decision` une seule fois, en dernier. Ne continue pas la
  conversation apres cet appel."""

PROPOSE_DECISION_INSTRUCTIONS = """Appel final `propose_decision` : indique l'action
retenue, la justification en francais, le montant propose (>= 0), la confiance
(entre 0 et 1), si une validation humaine est requise et les types d'ecarts
constates. N'invente aucun montant : reprends celui calcule par
`compute_payable_amount` ou celui present dans les lignes."""


def system_prompt() -> str:
    """Retourne le prompt systeme de l'agent."""
    return AGENT_SYSTEM_PROMPT


def propose_decision_instructions() -> str:
    """Retourne les consignes de l'appel final `propose_decision`."""
    return PROPOSE_DECISION_INSTRUCTIONS


def _format_amount(value: Any) -> str:
    """Formate un montant Decimal/int/None pour le contexte utilisateur."""
    if value is None:
        return "inconnu"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return str(value)


def build_user_context(reconciliation: Any) -> str:
    """Construit le message utilisateur initial (identifiants + montants)."""
    lines = [
        "Analyse le rapprochement suivant et propose une decision.",
        f"- reconciliation_id : {getattr(reconciliation, 'id', None)}",
        f"- workspace_id : {getattr(reconciliation, 'workspace_id', None)}",
        f"- montant commande : {_format_amount(getattr(reconciliation, 'total_po_amount', None))}",
        f"- montant livre : {_format_amount(getattr(reconciliation, 'total_delivery_amount', None))}",
        f"- montant facture : {_format_amount(getattr(reconciliation, 'total_invoice_amount', None))}",
        f"- ecart total : {_format_amount(getattr(reconciliation, 'total_difference', None))}",
    ]

    documents: list[str] = []
    for label, entity in (
        ("bon de commande", getattr(reconciliation, "purchase_order", None)),
        ("bon de livraison", getattr(reconciliation, "delivery_note", None)),
        ("facture", getattr(reconciliation, "invoice", None)),
    ):
        if entity is None:
            lines.append(f"- {label} : absent")
            continue
        document = getattr(entity, "document", None)
        document_id = getattr(document, "id", None) if document is not None else None
        file_name = getattr(document, "file_name", None) if document is not None else None
        number = getattr(entity, "number", None)
        if document_id:
            documents.append(f"{label} : document_id={document_id}")
        lines.append(
            f"- {label} : {number or 'sans numero'}"
            + (f" (document_id={document_id})" if document_id else "")
            + (f", fichier {file_name}" if file_name else "")
        )

    if documents:
        lines.append(
            "Documents consultables avec `get_document_text(document_id)` : "
            + " ; ".join(documents)
            + "."
        )
    else:
        lines.append("Aucun document source n'est rattache a ce rapprochement.")

    lines.append(
        "Commence par `get_discrepancies` et `get_reconciliation_lines`, "
        "puis termine par `propose_decision`."
    )
    return "\n".join(lines)
