import { Loader2 } from "lucide-react"

/** Loading placeholder shared by every data-driven view. */
export function LoadingState({ label = "Chargement…" }: { label?: string }) {
  return (
    <div
      role="status"
      className="flex items-center justify-center gap-2 py-12 text-sm text-[#404040]"
    >
      <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
      <span>{label}</span>
    </div>
  )
}
