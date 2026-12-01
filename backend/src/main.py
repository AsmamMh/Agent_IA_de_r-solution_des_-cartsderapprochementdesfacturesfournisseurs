from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.core.config import settings
from src.api import (
    workspaces,
    documents,
    entities,
    reconciliations,
    decisions,
    reports,
    audit,
    evaluation,
)

app = FastAPI(
    title="InvoiceFlow API",
    description=(
        "Rapprochement a trois voies (bon de commande / bon de livraison / facture) "
        "assiste par un agent IA - Agent IA de resolution des ecarts de rapprochement "
        "des factures fournisseurs (PFE Wimbee)"
    ),
    version="0.2.0",
    redirect_slashes=False,
)

# ---------------------------------------------------------------------------
# CORS middleware
# ---------------------------------------------------------------------------
cors_origins_value = settings.CORS_ORIGINS.strip()

# Remove brackets if present (e.g., '["http://localhost:3100"]' -> '"http://localhost:3100"')
if cors_origins_value.startswith("[") and cors_origins_value.endswith("]"):
    cors_origins_value = cors_origins_value[1:-1].strip()

# Remove quotes if present
if cors_origins_value.startswith('"') and cors_origins_value.endswith('"'):
    cors_origins_value = cors_origins_value[1:-1].strip()
elif cors_origins_value.startswith("'") and cors_origins_value.endswith("'"):
    cors_origins_value = cors_origins_value[1:-1].strip()

if cors_origins_value == "*":
    cors_origins = ["*"]
    allow_credentials = False  # Can't use credentials with "*"
else:
    cors_origins = [origin.strip().strip('"').strip("'") for origin in cors_origins_value.split(",")]
    allow_credentials = True

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=allow_credentials,
    allow_methods=["*"],  # FastAPI recommends "*" - includes OPTIONS automatically
    allow_headers=["*"],
    expose_headers=["*"],
    max_age=3600,  # Cache preflight requests for 1 hour
)


@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "llm_configured": settings.llm_ready,
        "langfuse_enabled": settings.LANGFUSE_ENABLED,
    }


@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "message": "InvoiceFlow API",
        "version": "0.2.0",
        "objectives": {
            "O1": "rapprochement ligne a ligne avec tolerances (moteur de regles)",
            "O2": "agent IA : explication de l'ecart + decision proposee, validee par un humain",
            "O3": "jeu de donnees annote de cas d'exceptions",
            "O4": "evaluation regles seules vs regles + agent",
            "O5": "piste d'audit complete",
        },
    }


# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------
app.include_router(workspaces.router, prefix="/api/workspaces", tags=["workspaces"])
app.include_router(documents.router, prefix="/api/documents", tags=["documents"])
app.include_router(
    entities.purchase_orders_router, prefix="/api/purchase-orders", tags=["purchase-orders"]
)
app.include_router(
    entities.delivery_notes_router, prefix="/api/delivery-notes", tags=["delivery-notes"]
)
app.include_router(entities.invoices_router, prefix="/api/invoices", tags=["invoices"])
app.include_router(
    reconciliations.router, prefix="/api/reconciliations", tags=["reconciliations"]
)
app.include_router(decisions.router, prefix="/api/decisions", tags=["decisions"])
app.include_router(audit.router, prefix="/api/audit-logs", tags=["audit"])
app.include_router(reports.router, prefix="/api/reports", tags=["reports"])
app.include_router(evaluation.router, prefix="/api/evaluation", tags=["evaluation"])
