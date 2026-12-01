import { Fragment, useCallback, useEffect, useState } from "react"
import { ChevronDown, ChevronUp } from "lucide-react"
import { Button } from "@/components/ui/button"
import { ErrorMessage } from "@/components/ErrorMessage"
import { LoadingState } from "@/components/LoadingState"
import { WorkspaceSelector } from "@/components/WorkspaceSelector"
import { useWorkspaces } from "@/hooks/useWorkspaces"
import { formatDateTime } from "@/lib/format"
import { ENTITY_TYPE_LABELS, label } from "@/lib/labels"
import { auditApi, type AuditLog } from "@/lib/api"

export function AuditPage() {
  const {
    workspaces,
    selectedId,
    loading: workspacesLoading,
    error: workspacesError,
    select,
  } = useWorkspaces()

  const [logs, setLogs] = useState<AuditLog[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set())

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const response = await auditApi.list(selectedId ?? undefined)
      setLogs(response.data ?? [])
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Impossible de charger la piste d'audit."
      )
    } finally {
      setLoading(false)
    }
  }, [selectedId])

  useEffect(() => {
    void load()
  }, [load])

  const toggle = (logId: string) => {
    setExpandedIds((previous) => {
      const next = new Set(previous)
      if (next.has(logId)) {
        next.delete(logId)
      } else {
        next.add(logId)
      }
      return next
    })
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-black">Piste d&apos;audit</h1>
          <p className="text-sm text-[#404040]">
            Journal inaltérable des actions réalisées sur les documents,
            rapprochements, décisions et validations.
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

      {loading ? (
        <LoadingState label="Chargement de la piste d'audit…" />
      ) : logs.length === 0 ? (
        <p className="rounded-md border border-[#E5E5E5] bg-white p-6 text-center text-sm text-[#404040]">
          Aucun événement enregistré.
        </p>
      ) : (
        <div className="overflow-hidden rounded-md border border-[#E5E5E5] bg-white">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#E5E5E5] bg-[#FAFAFA]">
                  <th className="w-8 p-2" />
                  <th className="p-2 text-left font-medium text-[#404040]">
                    Entité
                  </th>
                  <th className="p-2 text-left font-medium text-[#404040]">Action</th>
                  <th className="p-2 text-left font-medium text-[#404040]">Acteur</th>
                  <th className="p-2 text-left font-medium text-[#404040]">
                    Horodatage
                  </th>
                  <th className="p-2 text-left font-medium text-[#404040]">Détail</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((log) => {
                  const isExpanded = expandedIds.has(log.id)
                  return (
                    <Fragment key={log.id}>
                      <tr className="border-b border-[#E5E5E5] hover:bg-[#FAFAFA]">
                        <td className="p-2">
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-6 w-6"
                            onClick={() => toggle(log.id)}
                            aria-expanded={isExpanded}
                            aria-label={
                              isExpanded
                                ? `Replier le détail de ${log.action}`
                                : `Déplier le détail de ${log.action}`
                            }
                          >
                            {isExpanded ? (
                              <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                            ) : (
                              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                          </Button>
                        </td>
                        <td className="p-2">
                          <div className="font-medium text-black">
                            {label(ENTITY_TYPE_LABELS, log.entity_type)}
                          </div>
                          <div className="text-[#404040]">{log.entity_id}</div>
                        </td>
                        <td className="p-2 text-black">{log.action}</td>
                        <td className="p-2 text-black">
                          {log.actor}
                          {log.actor_role && (
                            <span className="text-[#404040]"> ({log.actor_role})</span>
                          )}
                        </td>
                        <td className="p-2 text-[#404040]">
                          {formatDateTime(log.created_at)}
                        </td>
                        <td className="p-2 text-[#404040]">
                          {log.payload ? "Voir le détail" : "—"}
                        </td>
                      </tr>
                      {isExpanded && (
                        <tr>
                          <td colSpan={6} className="bg-[#FAFAFA] p-0">
                            <pre className="overflow-x-auto p-3 text-[11px] text-black">
                              {JSON.stringify(log.payload, null, 2)}
                            </pre>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
