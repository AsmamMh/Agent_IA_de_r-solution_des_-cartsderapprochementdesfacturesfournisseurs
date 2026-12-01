import { useCallback, useEffect, useState } from "react"
import { Link, useParams } from "react-router-dom"
import { ArrowLeft, Bot, FileDown } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { DecisionCard } from "@/components/DecisionCard"
import { DiscrepancyList } from "@/components/DiscrepancyList"
import { ReconciliationLinesTable } from "@/components/ReconciliationLinesTable"
import { ErrorMessage } from "@/components/ErrorMessage"
import { LoadingState } from "@/components/LoadingState"
import { StatusBadge } from "@/components/StatusBadge"
import { formatAmount } from "@/lib/format"
import { RECONCILIATION_STATUS_LABELS, label } from "@/lib/labels"
import {
  deliveryNotesApi,
  invoicesApi,
  purchaseOrdersApi,
  reconciliationsApi,
  reportsApi,
  type Decision,
  type DeliveryNote,
  type Invoice,
  type PurchaseOrder,
  type Reconciliation,
} from "@/lib/api"

export function ReconciliationDetailPage() {
  const { id } = useParams<{ id: string }>()
  const reconciliationId = id ?? ""

  const [reconciliation, setReconciliation] = useState<Reconciliation | null>(null)
  const [purchaseOrder, setPurchaseOrder] = useState<PurchaseOrder | null>(null)
  const [deliveryNote, setDeliveryNote] = useState<DeliveryNote | null>(null)
  const [invoice, setInvoice] = useState<Invoice | null>(null)
  const [agentDecision, setAgentDecision] = useState<Decision | null>(null)
  const [loading, setLoading] = useState(true)
  const [runningAgent, setRunningAgent] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    if (!reconciliationId) return
    setLoading(true)
    setError(null)
    try {
      const response = await reconciliationsApi.get(reconciliationId)
      const data = response.data
      setReconciliation(data)
      setAgentDecision(null)

      const [po, bl, inv] = await Promise.all([
        data.purchase_order_id
          ? purchaseOrdersApi.get(data.purchase_order_id).catch(() => null)
          : Promise.resolve(null),
        data.delivery_note_id
          ? deliveryNotesApi.get(data.delivery_note_id).catch(() => null)
          : Promise.resolve(null),
        data.invoice_id
          ? invoicesApi.get(data.invoice_id).catch(() => null)
          : Promise.resolve(null),
      ])
      setPurchaseOrder(po?.data ?? null)
      setDeliveryNote(bl?.data ?? null)
      setInvoice(inv?.data ?? null)
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Impossible de charger le rapprochement."
      )
    } finally {
      setLoading(false)
    }
  }, [reconciliationId])

  useEffect(() => {
    void load()
  }, [load])

  const runAgent = async () => {
    setRunningAgent(true)
    setError(null)
    try {
      const response = await reconciliationsApi.runAgent(reconciliationId)
      setAgentDecision(response.data)
    } catch (agentError) {
      setError(
        agentError instanceof Error
          ? agentError.message
          : "L'agent n'a pas pu être lancé."
      )
    } finally {
      setRunningAgent(false)
    }
  }

  const downloadReport = async (format: "pdf" | "json" | "csv") => {
    try {
      const response =
        format === "pdf"
          ? await reportsApi.downloadPDF(reconciliationId)
          : format === "json"
            ? await reportsApi.downloadJSON(reconciliationId)
            : await reportsApi.downloadCSV(reconciliationId)
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = window.document.createElement("a")
      link.href = url
      link.setAttribute("download", `rapprochement-${reconciliationId.slice(0, 8)}.${format}`)
      window.document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
    } catch (downloadError) {
      setError(
        downloadError instanceof Error
          ? downloadError.message
          : "Le téléchargement du rapport a échoué."
      )
    }
  }

  if (loading) {
    return <LoadingState label="Chargement du rapprochement…" />
  }

  if (!reconciliation) {
    return (
      <div className="space-y-4">
        {error && <ErrorMessage message={error} onRetry={() => void load()} />}
        <Link
          to="/"
          className="inline-flex items-center gap-2 text-sm text-black underline-offset-4 hover:underline"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Retour au dashboard
        </Link>
      </div>
    )
  }

  const currency = invoice?.currency_code ?? null

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link
            to="/"
            className="inline-flex items-center gap-2 text-xs text-[#404040] underline-offset-4 hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Dashboard
          </Link>
          <h1 className="text-xl font-semibold text-black">
            Rapprochement {reconciliation.id.slice(0, 8)}
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => void downloadReport("pdf")}>
            <FileDown className="mr-2 h-3.5 w-3.5" aria-hidden="true" />
            Rapport PDF
          </Button>
          <Button variant="outline" size="sm" onClick={() => void downloadReport("csv")}>
            CSV
          </Button>
          <Button onClick={() => void runAgent()} disabled={runningAgent}>
            <Bot className="mr-2 h-4 w-4" aria-hidden="true" />
            {runningAgent ? "Agent en cours…" : "Lancer l'agent IA"}
          </Button>
        </div>
      </div>

      {error && <ErrorMessage message={error} />}

      <Card className="border border-[#E5E5E5] bg-white">
        <div className="grid grid-cols-1 gap-4 p-6 md:grid-cols-4">
          <div>
            <div className="text-xs text-[#404040]">Bon de commande</div>
            <div className="text-sm font-medium text-black">
              {purchaseOrder?.number ?? "—"}
            </div>
            <div className="text-xs text-[#404040]">
              {formatAmount(reconciliation.total_po_amount, currency)}
            </div>
          </div>
          <div>
            <div className="text-xs text-[#404040]">Bon de livraison</div>
            <div className="text-sm font-medium text-black">
              {deliveryNote?.number ?? "—"}
            </div>
            <div className="text-xs text-[#404040]">
              {formatAmount(reconciliation.total_delivery_amount, currency)}
            </div>
          </div>
          <div>
            <div className="text-xs text-[#404040]">Facture</div>
            <div className="text-sm font-medium text-black">
              {invoice?.number ?? "—"}
            </div>
            <div className="text-xs text-[#404040]">
              {formatAmount(reconciliation.total_invoice_amount, currency)}
            </div>
          </div>
          <div>
            <div className="text-xs text-[#404040]">Écart total</div>
            <div className="text-sm font-medium text-black">
              {formatAmount(reconciliation.total_difference, currency)}
            </div>
            <div className="mt-1 flex items-center gap-2">
              <StatusBadge status={reconciliation.status} className="text-xs" />
              <span className="text-xs text-[#404040]">
                {label(RECONCILIATION_STATUS_LABELS, reconciliation.status)}
              </span>
            </div>
          </div>
        </div>
      </Card>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-black">Lignes de rapprochement</h2>
        <ReconciliationLinesTable
          lines={reconciliation.lines ?? []}
          currency={currency}
        />
      </section>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-black">Écarts détectés</h2>
        <DiscrepancyList discrepancies={reconciliation.discrepancies ?? []} />
      </section>

      {agentDecision && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold text-black">
            Décision proposée par l&apos;agent
          </h2>
          <DecisionCard decision={agentDecision} />
        </section>
      )}

      {(reconciliation.decisions ?? []).length > 0 && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold text-black">Décisions enregistrées</h2>
          <div className="space-y-3">
            {(reconciliation.decisions ?? []).map((decision) => (
              <DecisionCard key={decision.id} decision={decision} />
            ))}
          </div>
        </section>
      )}
    </div>
  )
}
