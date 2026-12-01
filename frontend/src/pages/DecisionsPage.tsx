import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { CheckCircle2 } from "lucide-react"
import { DecisionCard } from "@/components/DecisionCard"
import { ErrorMessage } from "@/components/ErrorMessage"
import { LoadingState } from "@/components/LoadingState"
import { WorkspaceSelector } from "@/components/WorkspaceSelector"
import { useWorkspaces } from "@/hooks/useWorkspaces"
import {
  decisionsApi,
  type Decision,
  type DecisionValidationPayload,
} from "@/lib/api"

export function DecisionsPage() {
  const {
    workspaces,
    selectedId,
    loading: workspacesLoading,
    error: workspacesError,
    select,
  } = useWorkspaces()

  const [decisions, setDecisions] = useState<Decision[]>([])
  const [loading, setLoading] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    if (!selectedId) {
      setDecisions([])
      return
    }
    setLoading(true)
    setError(null)
    try {
      const response = await decisionsApi.list({ workspace_id: selectedId })
      setDecisions(response.data ?? [])
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Impossible de charger la file de validation."
      )
    } finally {
      setLoading(false)
    }
  }, [selectedId])

  useEffect(() => {
    void load()
  }, [load])

  const validate = async (
    decision: Decision,
    payload: DecisionValidationPayload
  ) => {
    setBusyId(decision.id)
    setError(null)
    setNotice(null)
    try {
      await decisionsApi.validate(decision.id, payload)
      setNotice(
        `Décision ${decision.id.slice(0, 8)} validée par ${payload.validator}.`
      )
      await load()
    } catch (validationError) {
      setError(
        validationError instanceof Error
          ? validationError.message
          : "La validation a échoué."
      )
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-black">
            File de validation humaine
          </h1>
          <p className="text-sm text-[#404040]">
            Chaque décision proposée par l&apos;agent doit être approuvée,
            rejetée ou modifiée par un humain.
          </p>
        </div>
        <WorkspaceSelector
          workspaces={workspaces}
          selectedId={selectedId}
          onChange={select}
          disabled={workspacesLoading}
        />
      </div>

      {workspacesError && <ErrorMessage message={workspacesError} />}
      {error && <ErrorMessage message={error} onRetry={() => void load()} />}
      {notice && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-md border border-[#E5E5E5] bg-white p-3 text-sm text-black"
        >
          <CheckCircle2 className="h-4 w-4 text-[#16A34A]" aria-hidden="true" />
          {notice}
        </div>
      )}

      {loading ? (
        <LoadingState label="Chargement des décisions…" />
      ) : decisions.length === 0 ? (
        <p className="rounded-md border border-[#E5E5E5] bg-white p-6 text-center text-sm text-[#404040]">
          Aucune décision à valider pour ce workspace.
        </p>
      ) : (
        <div className="space-y-4">
          {decisions.map((decision) => (
            <div key={decision.id} className="space-y-2">
              <DecisionCard
                decision={decision}
                busy={busyId === decision.id}
                onValidate={(payload) => void validate(decision, payload)}
              />
              <Link
                to={`/reconciliations/${decision.reconciliation_id}`}
                className="inline-block text-xs text-[#404040] underline-offset-4 hover:underline"
              >
                Voir le rapprochement {decision.reconciliation_id.slice(0, 8)}
              </Link>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
