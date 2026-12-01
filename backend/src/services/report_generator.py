"""Reconciliation report generation (PDF / JSON / CSV).

The report is the audit artifact required by objective O5: it links the source
documents, every reconciliation line, every detected écart and the decision
that was taken (with its human validation).
"""
from __future__ import annotations

import csv
import io
import logging
from decimal import Decimal
from typing import Any, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from src.models.decision import Decision, Validation
from src.models.reconciliation import Reconciliation

logger = logging.getLogger(__name__)

SEVERITY_COLORS = {
    "LOW": colors.HexColor("#6B7280"),
    "MEDIUM": colors.HexColor("#D97706"),
    "HIGH": colors.HexColor("#DC2626"),
    "CRITICAL": colors.HexColor("#991B1B"),
}


def _money(value: Optional[Decimal]) -> str:
    if value is None:
        return "-"
    return f"{Decimal(value):,.2f}"


def _qty(value: Optional[Decimal]) -> str:
    if value is None:
        return "-"
    normalised = Decimal(value).normalize()
    return f"{normalised:f}"


class ReportGenerator:
    """Builds the reconciliation reports from the persisted reconciliation."""

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    def _get(self, reconciliation_id: str) -> Reconciliation:
        reconciliation = (
            self.db.query(Reconciliation).filter(Reconciliation.id == reconciliation_id).first()
        )
        if not reconciliation:
            raise ValueError("Reconciliation not found")
        return reconciliation

    def _decision(self, reconciliation: Reconciliation) -> Optional[Decision]:
        return (
            self.db.query(Decision)
            .filter(Decision.reconciliation_id == reconciliation.id)
            .order_by(Decision.created_at.desc())
            .first()
        )

    # ------------------------------------------------------------------
    # JSON
    # ------------------------------------------------------------------
    def generate_json_report(self, reconciliation_id: str) -> dict:
        reconciliation = self._get(reconciliation_id)
        decision = self._decision(reconciliation)

        return {
            "reconciliation": {
                "id": reconciliation.id,
                "workspace_id": reconciliation.workspace_id,
                "status": reconciliation.status.name,
                "matched_by": reconciliation.matched_by.name,
                "match_confidence": reconciliation.match_confidence,
                "totals": {
                    "purchase_order": _money(reconciliation.total_po_amount),
                    "delivery_note": _money(reconciliation.total_delivery_amount),
                    "invoice": _money(reconciliation.total_invoice_amount),
                    "difference": _money(reconciliation.total_difference),
                },
                "created_at": reconciliation.created_at.isoformat() if reconciliation.created_at else None,
            },
            "documents": {
                "purchase_order": _document_ref(reconciliation.purchase_order),
                "delivery_note": _document_ref(reconciliation.delivery_note),
                "invoice": _document_ref(reconciliation.invoice),
            },
            "lines": [
                {
                    "line_number": line.line_number,
                    "item_number": line.item_number,
                    "description": line.description,
                    "ordered": {
                        "quantity": _qty(line.po_quantity),
                        "unit_price": _money(line.po_unit_price),
                        "total": _money(line.po_line_total),
                    },
                    "delivered": {
                        "quantity": _qty(line.delivered_quantity),
                        "total": _money(line.delivered_line_total),
                    },
                    "invoiced": {
                        "quantity": _qty(line.invoiced_quantity),
                        "unit_price": _money(line.invoice_unit_price),
                        "total": _money(line.invoice_line_total),
                    },
                    "variances": {
                        "quantity": _qty(line.quantity_variance),
                        "price": _money(line.price_variance),
                        "amount": _money(line.amount_variance),
                    },
                    "status": line.status,
                }
                for line in reconciliation.lines
            ],
            "discrepancies": [
                {
                    "type": d.type.name,
                    "severity": d.severity.name,
                    "item_number": d.item_number,
                    "description": d.description,
                    "message": d.message,
                    "detected_by": d.detected_by,
                }
                for d in reconciliation.discrepancies
            ],
            "decision": (
                {
                    "id": decision.id,
                    "action": decision.action.name,
                    "rationale": decision.rationale,
                    "proposed_amount": _money(decision.proposed_amount),
                    "confidence": str(decision.confidence) if decision.confidence is not None else None,
                    "status": decision.status.name,
                    "model": decision.model,
                    "cost_usd": str(decision.cost_usd) if decision.cost_usd is not None else None,
                    "latency_ms": decision.latency_ms,
                    "created_at": decision.created_at.isoformat() if decision.created_at else None,
                }
                if decision
                else None
            ),
            "validations": [
                {
                    "action": v.action.name,
                    "final_action": v.final_action.name if v.final_action else None,
                    "final_amount": _money(v.final_amount),
                    "comment": v.comment,
                    "validator": v.validator,
                    "validator_role": v.validator_role,
                    "created_at": v.created_at.isoformat() if v.created_at else None,
                }
                for v in (
                    self.db.query(Validation)
                    .join(Decision, Validation.decision_id == Decision.id)
                    .filter(Decision.reconciliation_id == reconciliation.id)
                    .all()
                )
            ],
        }

    # ------------------------------------------------------------------
    # CSV
    # ------------------------------------------------------------------
    def generate_csv_report(self, reconciliation_id: str) -> str:
        reconciliation = self._get(reconciliation_id)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";")

        writer.writerow(["Rapport de rapprochement", reconciliation.id])
        writer.writerow(["BC", _document_ref(reconciliation.purchase_order)])
        writer.writerow(["BL", _document_ref(reconciliation.delivery_note)])
        writer.writerow(["Facture", _document_ref(reconciliation.invoice)])
        writer.writerow(["Statut", reconciliation.status.name])
        writer.writerow(["Total BC", _money(reconciliation.total_po_amount)])
        writer.writerow(["Total BL", _money(reconciliation.total_delivery_amount)])
        writer.writerow(["Total facture", _money(reconciliation.total_invoice_amount)])
        writer.writerow(["Ecart", _money(reconciliation.total_difference)])
        writer.writerow([])

        writer.writerow([
            "Ligne", "Article", "Description",
            "Qte commandee", "Qte livree", "Qte facturee",
            "PU BC", "PU facture",
            "Total BC", "Total BL", "Total facture",
            "Ecart qte", "Ecart prix", "Ecart montant", "Statut ligne",
        ])
        for line in reconciliation.lines:
            writer.writerow([
                line.line_number, line.item_number or "", line.description or "",
                _qty(line.po_quantity), _qty(line.delivered_quantity), _qty(line.invoiced_quantity),
                _money(line.po_unit_price), _money(line.invoice_unit_price),
                _money(line.po_line_total), _money(line.delivered_line_total), _money(line.invoice_line_total),
                _qty(line.quantity_variance), _money(line.price_variance), _money(line.amount_variance),
                line.status or "",
            ])

        writer.writerow([])
        writer.writerow(["Type", "Severite", "Article", "Message", "Detecte par"])
        for d in reconciliation.discrepancies:
            writer.writerow([
                d.type.name, d.severity.name, d.item_number or "", d.message or "", d.detected_by or "",
            ])

        decision = self._decision(reconciliation)
        if decision:
            writer.writerow([])
            writer.writerow(["Decision proposee", decision.action.name])
            writer.writerow(["Justification", decision.rationale or ""])
            writer.writerow(["Montant propose", _money(decision.proposed_amount)])
            writer.writerow(["Statut decision", decision.status.name])

        return output.getvalue()

    # ------------------------------------------------------------------
    # PDF
    # ------------------------------------------------------------------
    def generate_pdf_report(self, reconciliation_id: str) -> bytes:
        reconciliation = self._get(reconciliation_id)
        decision = self._decision(reconciliation)

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            leftMargin=15 * mm,
            rightMargin=15 * mm,
            topMargin=15 * mm,
            bottomMargin=15 * mm,
            title=f"Rapprochement {reconciliation.id[:8]}",
        )

        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "TitleX", parent=styles["Title"], fontSize=16, spaceAfter=4, alignment=TA_LEFT
        )
        small = ParagraphStyle("SmallX", parent=styles["Normal"], fontSize=8, leading=10)

        story: list[Any] = []
        story.append(Paragraph("Rapport de rapprochement a trois voies", title_style))
        story.append(
            Paragraph(
                f"BC : {_document_ref(reconciliation.purchase_order)} &nbsp;|&nbsp; "
                f"BL : {_document_ref(reconciliation.delivery_note)} &nbsp;|&nbsp; "
                f"Facture : {_document_ref(reconciliation.invoice)}",
                small,
            )
        )
        story.append(
            Paragraph(
                f"Statut : <b>{reconciliation.status.name}</b> &nbsp; "
                f"Apparies par : <b>{reconciliation.matched_by.name}</b> &nbsp; "
                f"Ecart total : <b>{_money(reconciliation.total_difference)}</b>",
                small,
            )
        )
        story.append(Spacer(1, 6 * mm))

        # --- Totals ---
        totals = Table(
            [
                ["Total BC", "Total BL", "Total facture", "Ecart"],
                [
                    _money(reconciliation.total_po_amount),
                    _money(reconciliation.total_delivery_amount),
                    _money(reconciliation.total_invoice_amount),
                    _money(reconciliation.total_difference),
                ],
            ],
            colWidths=[45 * mm] * 4,
        )
        totals.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111111")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E5E5E5")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        story.append(totals)
        story.append(Spacer(1, 5 * mm))

        # --- Reconciliation lines ---
        story.append(Paragraph("Lignes de rapprochement", styles["Heading3"]))
        lines_data = [
            ["Ligne", "Article", "Qte cmd", "Qte liv", "Qte fac", "PU BC", "PU fac", "Ecart", "Statut"]
        ]
        for line in reconciliation.lines:
            lines_data.append([
                line.line_number,
                (line.item_number or "-")[:14],
                _qty(line.po_quantity),
                _qty(line.delivered_quantity),
                _qty(line.invoiced_quantity),
                _money(line.po_unit_price),
                _money(line.invoice_unit_price),
                _money(line.amount_variance),
                line.status or "",
            ])

        lines_table = Table(
            lines_data,
            repeatRows=1,
            colWidths=[10 * mm, 24 * mm, 18 * mm, 18 * mm, 18 * mm, 20 * mm, 20 * mm, 22 * mm, 25 * mm],
        )
        lines_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F5F5")),
                    ("FONTSIZE", (0, 0), (-1, -1), 7),
                    ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#E5E5E5")),
                ]
            )
        )
        story.append(lines_table)
        story.append(Spacer(1, 5 * mm))

        # --- Discrepancies ---
        if reconciliation.discrepancies:
            story.append(Paragraph("Ecarts detectes", styles["Heading3"]))
            disc_data = [["Type", "Severite", "Article", "Message"]]
            for d in reconciliation.discrepancies:
                disc_data.append([
                    d.type.name,
                    d.severity.name,
                    (d.item_number or "-")[:14],
                    Paragraph((d.message or "")[:180], small),
                ])
            disc_table = Table(disc_data, repeatRows=1, colWidths=[32 * mm, 20 * mm, 24 * mm, 99 * mm])
            style = [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F5F5")),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#E5E5E5")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
            for index, d in enumerate(reconciliation.discrepancies, start=1):
                style.append(
                    ("TEXTCOLOR", (1, index), (1, index), SEVERITY_COLORS.get(d.severity.name, colors.black))
                )
            disc_table.setStyle(TableStyle(style))
            story.append(disc_table)
            story.append(Spacer(1, 5 * mm))

        # --- Decision ---
        if decision:
            story.append(Paragraph("Decision proposee par l'agent", styles["Heading3"]))
            story.append(
                Paragraph(
                    f"Action : <b>{decision.action.name}</b> &nbsp; "
                    f"Montant : <b>{_money(decision.proposed_amount)}</b> &nbsp; "
                    f"Confiance : <b>{decision.confidence}</b> &nbsp; "
                    f"Statut : <b>{decision.status.name}</b>",
                    small,
                )
            )
            story.append(Spacer(1, 2 * mm))
            story.append(Paragraph(decision.rationale or "", styles["BodyText"]))
            story.append(
                Paragraph(
                    f"Modele : {decision.model or '-'} &nbsp;|&nbsp; "
                    f"Cout : {decision.cost_usd} USD &nbsp;|&nbsp; "
                    f"Temps : {decision.latency_ms} ms",
                    small,
                )
            )

        doc.build(story)
        return buffer.getvalue()


def _document_ref(entity: Any) -> str:
    if entity is None:
        return "-"
    number = getattr(entity, "number", None) or entity.id[:8]
    vendor = getattr(entity, "vendor_name", None)
    return f"{number} ({vendor})" if vendor else str(number)
