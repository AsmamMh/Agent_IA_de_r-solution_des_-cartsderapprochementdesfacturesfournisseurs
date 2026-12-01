import { ChevronDown } from "lucide-react"
import type { Workspace } from "@/lib/api"

export interface WorkspaceSelectorProps {
  workspaces: Workspace[]
  selectedId: string | null
  onChange: (workspaceId: string) => void
  disabled?: boolean
}

/** Workspace picker used by every data-driven view. */
export function WorkspaceSelector({
  workspaces,
  selectedId,
  onChange,
  disabled = false,
}: WorkspaceSelectorProps) {
  return (
    <div className="relative">
      <select
        aria-label="Sélectionner un workspace"
        value={selectedId ?? ""}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
        className="h-9 min-w-[200px] appearance-none rounded-md border border-[#E5E5E5] bg-white pl-3 pr-8 text-sm text-black focus:border-black focus:outline-none focus:ring-2 focus:ring-black disabled:opacity-50"
      >
        <option value="">Sélectionner un workspace</option>
        {workspaces.map((workspace) => (
          <option key={workspace.id} value={workspace.id}>
            {workspace.name}
          </option>
        ))}
      </select>
      <ChevronDown
        className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#404040]"
        aria-hidden="true"
      />
    </div>
  )
}
