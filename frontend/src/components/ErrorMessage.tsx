import { AlertCircle } from "lucide-react"
import { Button } from "@/components/ui/button"

/** Inline error banner: never leave the user with a blank page. */
export function ErrorMessage({
  message,
  onRetry,
}: {
  message: string
  onRetry?: () => void
}) {
  return (
    <div
      role="alert"
      className="flex items-start gap-3 rounded-md border border-[#E5E5E5] bg-white p-4 text-sm text-[#DC2626]"
    >
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <div className="flex-1">
        <p>{message}</p>
        {onRetry && (
          <Button
            variant="outline"
            size="sm"
            className="mt-3 h-8"
            onClick={onRetry}
          >
            Réessayer
          </Button>
        )}
      </div>
    </div>
  )
}
