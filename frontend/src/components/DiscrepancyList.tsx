import { Badge } from "@/components/ui/badge"
import {
  DISCREPANCY_TYPE_LABELS,
  SEVERITY_LABELS,
  label,
} from "@/lib/labels"
import type { Discrepancy } from "@/lib/api"

export interface DiscrepancyListProps {
  discrepancies: Discrepancy[]
}

/**
 * List of the écarts detected on a reconciliation: type, severity and message.
 */
export function DiscrepancyList({ discrepancies }: DiscrepancyListProps) {
  if (!discrepancies || discrepancies.length === 0) {
    return (
      <p className="rounded-md border border-[#E5E5E5] bg-white p-6 text-center text-sm text-[#404040]">
        Aucun écart détecté sur ce rapprochement.
      </p>
    )
  }

  return (
    <ul className="divide-y divide-[#E5E5E5] rounded-md border border-[#E5E5E5] bg-white">
      {discrepancies.map((discrepancy, index) => (
        <li
          key={discrepancy.id ?? `${discrepancy.type}-${index}`}
          className="flex flex-col gap-2 p-4 md:flex-row md:items-start md:justify-between"
        >
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium text-black">
                {label(DISCREPANCY_TYPE_LABELS, discrepancy.type)}
              </span>
              <span className="text-xs uppercase text-[#404040]">
                {discrepancy.type}
              </span>
              {discrepancy.item_number && (
                <span className="text-xs text-[#404040]">
                  Article {discrepancy.item_number}
                </span>
              )}
            </div>
            {discrepancy.message && (
              <p className="mt-1 text-sm text-[#404040]">
                {discrepancy.message}
              </p>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <span className="text-xs text-[#404040]">Sévérité</span>
            <Badge
              variant={
                discrepancy.severity === "critical" ||
                discrepancy.severity === "high"
                  ? "destructive"
                  : discrepancy.severity === "medium"
                    ? "warning"
                    : "secondary"
              }
              className="text-xs"
            >
              {label(SEVERITY_LABELS, discrepancy.severity)}
            </Badge>
          </div>
        </li>
      ))}
    </ul>
  )
}
