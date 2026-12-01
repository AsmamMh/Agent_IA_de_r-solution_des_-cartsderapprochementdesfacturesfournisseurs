import { useCallback, useEffect, useState } from "react"
import { workspacesApi, type Workspace } from "@/lib/api"

const STORAGE_KEY = "invoiceflow.selectedWorkspace"

/**
 * Loads the workspaces and keeps the selected one in localStorage so every
 * view of the application works on the same workspace.
 */
export function useWorkspaces() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(() => {
    try {
      return window.localStorage.getItem(STORAGE_KEY)
    } catch {
      return null
    }
  })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const response = await workspacesApi.list()
      setWorkspaces(response.data ?? [])
      setSelectedId((current) => {
        if (current && response.data.some((w) => w.id === current)) return current
        return response.data?.[0]?.id ?? null
      })
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Impossible de charger les workspaces."
      )
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const select = useCallback((workspaceId: string) => {
    setSelectedId(workspaceId)
    try {
      window.localStorage.setItem(STORAGE_KEY, workspaceId)
    } catch {
      // localStorage may be unavailable (private mode): selection stays local.
    }
  }, [])

  const selectedWorkspace =
    workspaces.find((workspace) => workspace.id === selectedId) ?? null

  return {
    workspaces,
    selectedId,
    selectedWorkspace,
    loading,
    error,
    reload: load,
    select,
  }
}
