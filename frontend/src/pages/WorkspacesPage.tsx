import { useCallback, useEffect, useState } from "react"
import { Plus, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { ErrorMessage } from "@/components/ErrorMessage"
import { LoadingState } from "@/components/LoadingState"
import { formatDateTime } from "@/lib/format"
import { workspacesApi, type Workspace } from "@/lib/api"

export function WorkspacesPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [name, setName] = useState("")
  const [isTemporary, setIsTemporary] = useState(true)
  const [creating, setCreating] = useState(false)

  const load = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const response = await workspacesApi.list()
      setWorkspaces(response.data ?? [])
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

  const create = async () => {
    const trimmed = name.trim()
    if (trimmed === "") return
    setCreating(true)
    setError(null)
    try {
      await workspacesApi.create(trimmed, isTemporary)
      setName("")
      await load()
    } catch (createError) {
      setError(
        createError instanceof Error
          ? createError.message
          : "La création du workspace a échoué."
      )
    } finally {
      setCreating(false)
    }
  }

  const remove = async (workspace: Workspace) => {
    if (!window.confirm(`Supprimer le workspace « ${workspace.name} » ?`)) return
    setError(null)
    try {
      await workspacesApi.delete(workspace.id)
      await load()
    } catch (deleteError) {
      setError(
        deleteError instanceof Error
          ? deleteError.message
          : "La suppression du workspace a échoué."
      )
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-black">Workspaces</h1>
        <p className="text-sm text-[#404040]">
          Chaque workspace regroupe les documents d'un dossier de rapprochement.
        </p>
      </div>

      {error && <ErrorMessage message={error} onRetry={() => void load()} />}

      <Card className="border border-[#E5E5E5] bg-white">
        <div className="p-6">
          <h2 className="mb-3 text-sm font-semibold text-black">
            Nouveau workspace
          </h2>
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex min-w-[220px] flex-1 flex-col gap-1">
              <label
                htmlFor="workspace-name"
                className="text-xs font-medium text-[#404040]"
              >
                Nom du workspace
              </label>
              <input
                id="workspace-name"
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="ex. Dossier Acme - Janvier 2026"
                className="rounded-md border border-[#E5E5E5] bg-white px-3 py-2 text-sm text-black focus:border-black focus:outline-none focus:ring-2 focus:ring-black"
              />
            </div>
            <label className="flex items-center gap-2 pb-2 text-sm text-black">
              <input
                type="checkbox"
                checked={isTemporary}
                onChange={(event) => setIsTemporary(event.target.checked)}
              />
              Temporaire
            </label>
            <Button onClick={() => void create()} disabled={creating || name.trim() === ""}>
              <Plus className="mr-2 h-4 w-4" aria-hidden="true" />
              {creating ? "Création…" : "Créer"}
            </Button>
          </div>
        </div>
      </Card>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-black">
          Workspaces existants ({workspaces.length})
        </h2>
        {loading ? (
          <LoadingState label="Chargement des workspaces…" />
        ) : workspaces.length === 0 ? (
          <p className="rounded-md border border-[#E5E5E5] bg-white p-6 text-center text-sm text-[#404040]">
            Aucun workspace. Créez-en un pour commencer.
          </p>
        ) : (
          <div className="overflow-hidden rounded-md border border-[#E5E5E5] bg-white">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#E5E5E5] bg-[#FAFAFA]">
                  <th className="p-2 text-left font-medium text-[#404040]">Nom</th>
                  <th className="p-2 text-left font-medium text-[#404040]">Type</th>
                  <th className="p-2 text-left font-medium text-[#404040]">
                    Créé le
                  </th>
                  <th className="p-2 text-right font-medium text-[#404040]">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody>
                {workspaces.map((workspace) => (
                  <tr
                    key={workspace.id}
                    className="border-b border-[#E5E5E5] hover:bg-[#FAFAFA]"
                  >
                    <td className="p-2 font-medium text-black">{workspace.name}</td>
                    <td className="p-2 text-[#404040]">
                      {workspace.is_temporary ? "Temporaire" : "Enregistré"}
                    </td>
                    <td className="p-2 text-[#404040]">
                      {formatDateTime(workspace.created_at)}
                    </td>
                    <td className="p-2 text-right">
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 text-[#404040] hover:text-destructive"
                        onClick={() => void remove(workspace)}
                        aria-label={`Supprimer ${workspace.name}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </Button>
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
