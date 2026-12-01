import { useCallback, useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { PlayCircle, RefreshCw } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { DocumentTable } from "@/components/DocumentTable"
import { DocumentUpload } from "@/components/DocumentUpload"
import { ExtractedDataView } from "@/components/ExtractedDataView"
import { ErrorMessage } from "@/components/ErrorMessage"
import { LoadingState } from "@/components/LoadingState"
import { StatusBadge } from "@/components/StatusBadge"
import { WorkspaceSelector } from "@/components/WorkspaceSelector"
import { useWorkspaces } from "@/hooks/useWorkspaces"
import { formatAmount, formatDateTime } from "@/lib/format"
import { RECONCILIATION_STATUS_LABELS, label } from "@/lib/labels"
import {
  documentsApi,
  reconciliationsApi,
  type Document,
  type Reconciliation,
} from "@/lib/api"

export function DashboardPage() {
  const {
    workspaces,
    selectedId,
    selectedWorkspace,
    loading: workspacesLoading,
    error: workspacesError,
    reload: reloadWorkspaces,
    select,
  } = useWorkspaces()

  const [documents, setDocuments] = useState<Document[]>([])
  const [reconciliations, setReconciliations] = useState<Reconciliation[]>([])
  const [loading, setLoading] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const loadWorkspaceData = useCallback(async () => {
    if (!selectedId) {
      setDocuments([])
      setReconciliations([])
      return
    }
    setLoading(true)
    setError(null)
    try {
      const [documentsResponse, reconciliationsResponse] = await Promise.all([
        documentsApi.list(selectedId),
        reconciliationsApi.list(selectedId).catch(() => ({ data: [] })),
      ])
      setDocuments(documentsResponse.data ?? [])
      setReconciliations(reconciliationsResponse.data ?? [])
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Impossible de charger les données du workspace."
      )
    } finally {
      setLoading(false)
    }
  }, [selectedId])

  useEffect(() => {
    void loadWorkspaceData()
  }, [loadWorkspaceData])

  const stats = useMemo(() => {
    const totalDiscrepancies = reconciliations.reduce(
      (sum, reconciliation) =>
        sum +
        (reconciliation.discrepancies?.length ??
          (reconciliation.status === "discrepancy" ? 1 : 0)),
      0
    )
    const critical = reconciliations.reduce(
      (sum, reconciliation) =>
        sum +
        (reconciliation.discrepancies ?? []).filter(
          (discrepancy) =>
            discrepancy.severity === "critical" || discrepancy.severity === "high"
        ).length,
      0
    )
    const status =
      reconciliations.length === 0
        ? "Non lancé"
        : reconciliations.every((reconciliation) => reconciliation.status === "matched")
          ? "Conforme"
          : "Écarts détectés"
    return {
      groups: reconciliations.length,
      discrepancies: totalDiscrepancies,
      critical,
      status,
    }
  }, [reconciliations])

  const runReconciliation = async () => {
    if (!selectedId) return
    setRunning(true)
    setError(null)
    try {
      await reconciliationsApi.run(selectedId)
      await loadWorkspaceData()
    } catch (runError) {
      setError(
        runError instanceof Error
          ? runError.message
          : "Le rapprochement a échoué. Veuillez réessayer."
      )
    } finally {
      setRunning(false)
    }
  }

  const handleDownload = async (document: Document) => {
    try {
      const response = await documentsApi.download(document.id)
      const url = window.URL.createObjectURL(
        new Blob([response.data], { type: "application/pdf" })
      )
      const link = window.document.createElement("a")
      link.href = url
      link.setAttribute("download", document.file_name)
      window.document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
    } catch (downloadError) {
      setError(
        downloadError instanceof Error
          ? downloadError.message
          : "Le téléchargement a échoué."
      )
    }
  }

  const handleDelete = async (document: Document) => {
    if (!window.confirm(`Supprimer ${document.file_name} ?`)) return
    try {
      await documentsApi.delete(document.id)
      await loadWorkspaceData()
    } catch (deleteError) {
      setError(
        deleteError instanceof Error
          ? deleteError.message
          : "La suppression a échoué."
      )
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-black">Dashboard</h1>
          <p className="text-sm text-[#404040]">
            Rapprochement à 3 voies : bon de commande, bon de livraison, facture.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <WorkspaceSelector
            workspaces={workspaces}
            selectedId={selectedId}
            onChange={select}
            disabled={workspacesLoading}
          />
          <Button
            variant="outline"
            size="icon"
            className="h-9 w-9"
            onClick={() => void reloadWorkspaces()}
            aria-label="Recharger les workspaces"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
          </Button>
        </div>
      </div>

      {workspacesError && <ErrorMessage message={workspacesError} />}
      {error && <ErrorMessage message={error} onRetry={() => void loadWorkspaceData()} />}

      <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
        <Card className="border border-[#E5E5E5] bg-white">
          <div className="p-5">
            <div className="text-2xl font-semibold text-black">{stats.groups}</div>
            <div className="mt-1.5 text-xs text-[#404040]">Groupes rapprochés</div>
          </div>
        </Card>
        <Card className="border border-[#E5E5E5] bg-white">
          <div className="p-5">
            <div className="text-2xl font-semibold text-black">
              {stats.discrepancies}
            </div>
            <div className="mt-1.5 text-xs text-[#404040]">Écarts</div>
          </div>
        </Card>
        <Card className="border border-[#E5E5E5] bg-white">
          <div className="p-5">
            <div className="text-2xl font-semibold text-black">{stats.critical}</div>
            <div className="mt-1.5 text-xs text-[#404040]">Écarts critiques</div>
          </div>
        </Card>
        <Card className="border border-[#E5E5E5] bg-white">
          <div className="p-5">
            <div className="text-2xl font-semibold text-black">{stats.status}</div>
            <div className="mt-1.5 text-xs text-[#404040]">Statut</div>
          </div>
        </Card>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => void runReconciliation()} disabled={!selectedId || running}>
          <PlayCircle className="mr-2 h-4 w-4" aria-hidden="true" />
          {running ? "Rapprochement en cours…" : "Lancer le rapprochement"}
        </Button>
        {selectedWorkspace && (
          <span className="text-xs text-[#404040]">
            Workspace : {selectedWorkspace.name}
          </span>
        )}
      </div>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-black">Documents</h2>
        {loading ? (
          <LoadingState label="Chargement des documents…" />
        ) : (
          <DocumentTable
            documents={documents}
            onDownload={handleDownload}
            onDelete={handleDelete}
            renderExpanded={(document) => (
              <ExtractedDataView documentId={document.id} />
            )}
          />
        )}
      </section>

      {selectedId && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold text-black">Importer des documents</h2>
          <DocumentUpload
            workspaceId={selectedId}
            onUploadComplete={() => void loadWorkspaceData()}
          />
        </section>
      )}

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-black">Rapprochements récents</h2>
        {reconciliations.length === 0 ? (
          <p className="rounded-md border border-[#E5E5E5] bg-white p-6 text-center text-sm text-[#404040]">
            Aucun rapprochement pour ce workspace. Lancez le rapprochement pour en
            créer un.
          </p>
        ) : (
          <div className="overflow-hidden rounded-md border border-[#E5E5E5] bg-white">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#E5E5E5] bg-[#FAFAFA]">
                  <th className="p-2 text-left font-medium text-[#404040]">
                    Rapprochement
                  </th>
                  <th className="p-2 text-left font-medium text-[#404040]">Statut</th>
                  <th className="p-2 text-right font-medium text-[#404040]">
                    Montant BC
                  </th>
                  <th className="p-2 text-right font-medium text-[#404040]">
                    Montant facturé
                  </th>
                  <th className="p-2 text-right font-medium text-[#404040]">
                    Écart
                  </th>
                  <th className="p-2 text-left font-medium text-[#404040]">Créé le</th>
                </tr>
              </thead>
              <tbody>
                {reconciliations.map((reconciliation) => (
                  <tr
                    key={reconciliation.id}
                    className="border-b border-[#E5E5E5] hover:bg-[#FAFAFA]"
                  >
                    <td className="p-2">
                      <Link
                        to={`/reconciliations/${reconciliation.id}`}
                        className="font-medium text-black underline-offset-4 hover:underline"
                      >
                        {reconciliation.id.slice(0, 8)}
                      </Link>
                    </td>
                    <td className="p-2">
                      <div className="flex items-center gap-2">
                        <StatusBadge status={reconciliation.status} className="text-xs" />
                        <span className="text-[#404040]">
                          {label(
                            RECONCILIATION_STATUS_LABELS,
                            reconciliation.status
                          )}
                        </span>
                      </div>
                    </td>
                    <td className="p-2 text-right text-black">
                      {formatAmount(reconciliation.total_po_amount)}
                    </td>
                    <td className="p-2 text-right text-black">
                      {formatAmount(reconciliation.total_invoice_amount)}
                    </td>
                    <td className="p-2 text-right font-medium text-black">
                      {formatAmount(reconciliation.total_difference)}
                    </td>
                    <td className="p-2 text-[#404040]">
                      {formatDateTime(reconciliation.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
