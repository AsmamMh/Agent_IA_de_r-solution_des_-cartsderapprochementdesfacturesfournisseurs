"""Reconciliation report endpoints (PDF / JSON / CSV)."""
import io
import json
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from src.core.database import get_db
from src.models.reconciliation import Reconciliation
from src.services.report_generator import ReportGenerator

logger = logging.getLogger(__name__)

router = APIRouter()


def _get_reconciliation(db: Session, result_id: str) -> Reconciliation:
    reconciliation = db.query(Reconciliation).filter(Reconciliation.id == result_id).first()
    if not reconciliation:
        raise HTTPException(status_code=404, detail="Reconciliation not found")
    return reconciliation


@router.get("/reconciliation/{result_id}/pdf")
async def download_pdf_report(result_id: str, db: Session = Depends(get_db)):
    """Generate and download the PDF reconciliation report."""
    _get_reconciliation(db, result_id)
    try:
        generator = ReportGenerator(db)
        pdf_content = generator.generate_pdf_report(result_id)
        return StreamingResponse(
            io.BytesIO(pdf_content),
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="reconciliation-report-{result_id[:8]}.pdf"'
            },
        )
    except Exception as e:
        logger.error("Failed to generate PDF report: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed to generate PDF report: {str(e)}")


@router.get("/reconciliation/{result_id}/json")
async def download_json_report(result_id: str, db: Session = Depends(get_db)):
    """Generate and download the JSON reconciliation report."""
    _get_reconciliation(db, result_id)
    try:
        generator = ReportGenerator(db)
        json_data = generator.generate_json_report(result_id)
        return Response(
            content=json.dumps(json_data, indent=2, default=str),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="reconciliation-report-{result_id[:8]}.json"'
            },
        )
    except Exception as e:
        logger.error("Failed to generate JSON report: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed to generate JSON report: {str(e)}")


@router.get("/reconciliation/{result_id}/csv")
async def download_csv_report(result_id: str, db: Session = Depends(get_db)):
    """Generate and download the CSV reconciliation report."""
    _get_reconciliation(db, result_id)
    try:
        generator = ReportGenerator(db)
        csv_content = generator.generate_csv_report(result_id)
        return Response(
            content=csv_content,
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="reconciliation-report-{result_id[:8]}.csv"'
            },
        )
    except Exception as e:
        logger.error("Failed to generate CSV report: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed to generate CSV report: {str(e)}")


@router.get("/workspace/{workspace_id}/export")
async def export_workspace_reports(
    workspace_id: str,
    format: Literal["json", "csv"] = Query(default="json"),
    db: Session = Depends(get_db),
):
    """Export every reconciliation report of a workspace."""
    results = (
        db.query(Reconciliation).filter(Reconciliation.workspace_id == workspace_id).all()
    )
    if not results:
        raise HTTPException(status_code=404, detail="No reconciliations found for this workspace")

    try:
        generator = ReportGenerator(db)

        if format == "json":
            all_reports = [generator.generate_json_report(r.id) for r in results]
            return Response(
                content=json.dumps(all_reports, indent=2, default=str),
                media_type="application/json",
                headers={
                    "Content-Disposition": f'attachment; filename="workspace-reports-{workspace_id[:8]}.json"'
                },
            )

        output = io.StringIO()
        for index, result in enumerate(results):
            if index > 0:
                output.write("\n\n")
                output.write(f"=== Rapprochement {index + 1} ===\n")
            output.write(generator.generate_csv_report(result.id))
        output.seek(0)
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="workspace-reports-{workspace_id[:8]}.csv"'
            },
        )
    except Exception as e:
        logger.error("Failed to export reports: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed to export reports: {str(e)}")
