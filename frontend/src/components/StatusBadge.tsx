import { Badge, badgeVariants } from "@/components/ui/badge"
import type { VariantProps } from "class-variance-authority"

type BadgeVariant = NonNullable<
  VariantProps<typeof badgeVariants>["variant"]
>

const STATUS_VARIANTS: Record<string, BadgeVariant> = {
  PROCESSED: "success",
  MATCHED: "success",
  OK: "success",
  VALIDATED: "success",
  APPROVED: "success",
  COMPLETED: "success",
  PROCESSING: "warning",
  PENDING: "warning",
  PROCESSING_DOCUMENT: "warning",
  FAILED: "destructive",
  REJECTED: "destructive",
  CRITICAL: "destructive",
  UPLOADED: "secondary",
  PROPOSED: "secondary",
}

/**
 * Status pill. The raw backend status is always displayed in upper case so the
 * value stays greppable in the UI and in the tests.
 */
export function StatusBadge({
  status,
  className,
}: {
  status: string
  className?: string
}) {
  const variant = STATUS_VARIANTS[status?.toUpperCase()] ?? "outline"
  return (
    <Badge variant={variant} className={className}>
      {status?.toUpperCase() ?? "—"}
    </Badge>
  )
}
