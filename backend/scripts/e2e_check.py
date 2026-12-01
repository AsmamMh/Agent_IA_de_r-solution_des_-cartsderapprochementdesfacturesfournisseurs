"""Parcours de bout en bout de l'API InvoiceFlow (verification de livraison).

Scenario : livraison partielle (8 livres sur 10, 10 facturees).

    workspace -> BC / BL / Facture (donnees structurees)
             -> rapprochement (moteur de regles)
             -> agent (LLM simule, hors ligne)
             -> decision proposee
             -> validation humaine
             -> piste d'audit
             -> rapport PDF / JSON / CSV

Usage :  python backend/scripts/e2e_check.py [base_url]
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8100").rstrip("/")

FAILURES: list[str] = []


def call(method: str, path: str, payload: dict | None = None) -> tuple[int, object]:
    url = f"{BASE}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read()
            content_type = response.headers.get("Content-Type", "")
            if "json" in content_type:
                return response.status, json.loads(body)
            return response.status, body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(body)
        except ValueError:
            return exc.code, body


def check(label: str, condition: bool, detail: str = "") -> None:
    status = "OK  " if condition else "ECHEC"
    print(f"[{status}] {label}" + (f" — {detail}" if detail else ""))
    if not condition:
        FAILURES.append(label)


def main() -> int:
    print("=" * 78)
    print("InvoiceFlow — verification de bout en bout")
    print(f"API : {BASE}")
    print("=" * 78)

    # 1. Sante -----------------------------------------------------------
    status, health = call("GET", "/health")
    check("GET /health", status == 200, str(health))

    # 2. Workspace --------------------------------------------------------
    status, workspace = call(
        "POST", "/api/workspaces", {"name": "Demo E2E", "description": "parcours de bout en bout"}
    )
    check("POST /api/workspaces", status in (200, 201), f"status={status}")
    workspace_id = workspace["id"]

    # 3. Pieces structurees (BC / BL / Facture) ---------------------------
    status, po = call(
        "POST",
        "/api/purchase-orders",
        {
            "workspace_id": workspace_id,
            "number": "BC-2026-1001",
            "vendor_name": "Fournitures Industrielles SAS",
            "date": "2026-04-02",
            "currency_code": "EUR",
            "tax_rate": 10,
            "subtotal": 1000,
            "tax_amount": 100,
            "total_amount": 1100,
            "lines": [
                {
                    "item_number": "A-310",
                    "description": "Ecrou M12 galvanise",
                    "quantity": 10,
                    "unit_price": 100,
                }
            ],
        },
    )
    check("POST /api/purchase-orders", status in (200, 201), f"statut={status} id={po.get('id')}")

    status, bl = call(
        "POST",
        "/api/delivery-notes",
        {
            "workspace_id": workspace_id,
            "number": "BL-2026-1001",
            "vendor_name": "Fournitures Industrielles SAS",
            "date": "2026-04-09",
            "po_reference": "BC-2026-1001",
            "total_amount": 800,
            "lines": [
                {
                    "item_number": "A-310",
                    "description": "Ecrou M12 galvanise",
                    "quantity": 8,
                    "unit_price": 100,
                }
            ],
        },
    )
    check("POST /api/delivery-notes", status in (200, 201), f"statut={status} id={bl.get('id')}")

    status, invoice = call(
        "POST",
        "/api/invoices",
        {
            "workspace_id": workspace_id,
            "number": "FA-2026-1001",
            "vendor_name": "Fournitures Industrielles SAS",
            "date": "2026-04-11",
            "due_date": "2026-05-11",
            "currency_code": "EUR",
            "tax_rate": 10,
            "subtotal": 1000,
            "tax_amount": 100,
            "total_amount": 1100,
            "po_reference": "BC-2026-1001",
            "lines": [
                {
                    "item_number": "A-310",
                    "description": "Ecrou M12 galvanise",
                    "quantity": 10,
                    "unit_price": 100,
                }
            ],
        },
    )
    check("POST /api/invoices", status in (200, 201), f"statut={status} id={invoice.get('id')}")

    # 4. Rapprochement a trois voies --------------------------------------
    status, reconciliation = call(
        "POST", f"/api/reconciliations/workspace/{workspace_id}", {}
    )
    check(
        "POST /api/reconciliations/workspace/{id}",
        status in (200, 201),
        f"statut={status}",
    )
    # L'endpoint renvoie la liste des rapprochements du workspace.
    if isinstance(reconciliation, list):
        check("un rapprochement produit", len(reconciliation) == 1, f"nombre={len(reconciliation)}")
        reconciliation = reconciliation[0] if reconciliation else {}
    reconciliation_id = reconciliation["id"]

    status, detail = call("GET", f"/api/reconciliations/{reconciliation_id}")
    lines = detail.get("lines") or []
    discrepancies = detail.get("discrepancies") or []
    check(
        "rapprochement : 1 ligne, ecart partial_delivery",
        len(lines) == 1 and any(d.get("type") == "partial_delivery" for d in discrepancies),
        f"lignes={len(lines)} ecarts={[d.get('type') for d in discrepancies]}",
    )

    def quantity(value: object) -> float:
        try:
            return float(str(value))
        except (TypeError, ValueError):
            return -1.0

    check(
        "rapprochement : quantites 10 / 8 / 10",
        bool(lines)
        and quantity(lines[0].get("po_quantity")) == 10
        and quantity(lines[0].get("delivered_quantity")) == 8
        and quantity(lines[0].get("invoiced_quantity")) == 10,
        str(lines[0]) if lines else "aucune ligne",
    )

    # 5. Agent IA --------------------------------------------------------
    status, decision = call("POST", f"/api/reconciliations/{reconciliation_id}/agent")
    check("POST /api/reconciliations/{id}/agent", status == 200, f"statut={status}")
    check(
        "agent : action proposee = pay_partially",
        decision.get("action") == "pay_partially",
        f"action={decision.get('action')} rationale={str(decision.get('rationale'))[:120]}",
    )
    check(
        "agent : montant propose = 800.00 (partie recue)",
        str(decision.get("proposed_amount")) == "800.00",
        f"montant={decision.get('proposed_amount')}",
    )
    check(
        "agent : justification non vide",
        bool(decision.get("rationale")),
        str(decision.get("rationale"))[:120],
    )
    decision_id = decision.get("id")

    # 6. Validation humaine ----------------------------------------------
    status, validation = call(
        "POST",
        f"/api/decisions/{decision_id}/validate",
        {
            "action": "approved",
            "comment": "Livraison partielle acceptee, solde bloque.",
            "validator": "M. Perrin",
            "validator_role": "acheteur",
        },
    )
    check("POST /api/decisions/{id}/validate", status in (200, 201), f"statut={status}")

    status, decisions = call("GET", f"/api/decisions?workspace_id={workspace_id}")
    check(
        "decisions : statut valide",
        decisions and decisions[0].get("status") in ("validated", "approved"),
        f"statut={decisions[0].get('status') if decisions else 'aucune'}",
    )

    # 7. Piste d'audit ----------------------------------------------------
    status, audit = call("GET", f"/api/audit-logs?workspace_id={workspace_id}")
    actions = [entry.get("action") for entry in audit] if isinstance(audit, list) else []
    check(
        "audit : decisions tracees",
        isinstance(audit, list) and len(audit) >= 2,
        f"actions={actions}",
    )

    # 8. Rapports ---------------------------------------------------------
    status, pdf = call("GET", f"/api/reports/reconciliation/{reconciliation_id}/pdf")
    check(
        "rapport PDF",
        status == 200 and isinstance(pdf, (bytes, bytearray)) and pdf[:4] == b"%PDF",
        f"statut={status} taille={len(pdf) if isinstance(pdf, (bytes, bytearray)) else '?'}",
    )
    status, as_json = call("GET", f"/api/reports/reconciliation/{reconciliation_id}/json")
    check("rapport JSON", status == 200, f"statut={status}")
    status, as_csv = call("GET", f"/api/reports/reconciliation/{reconciliation_id}/csv")
    check("rapport CSV", status == 200, f"statut={status}")

    # 9. Nettoyage --------------------------------------------------------
    status, _ = call("DELETE", f"/api/workspaces/{workspace_id}")
    check("DELETE /api/workspaces/{id}", status in (200, 204), f"statut={status}")

    # La piste d'audit doit survivre a la suppression du workspace (O5).
    status, audit_after = call("GET", f"/api/audit-logs?workspace_id={workspace_id}")
    check(
        "audit : la piste survit a la suppression du workspace",
        status == 200 and isinstance(audit_after, list) and len(audit_after) >= 2,
        f"statut={status} entrees={len(audit_after) if isinstance(audit_after, list) else '?'}",
    )

    print("=" * 78)
    if FAILURES:
        print(f"ECHEC : {len(FAILURES)} verification(s) en erreur :")
        for failure in FAILURES:
            print(f"  - {failure}")
        return 1
    print("SUCCES : toutes les verifications passent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
