import { StatusBadge } from "@/components/StatusBadge"
import { formatAmount, formatQuantity, formatVariance } from "@/lib/format"
import type { ReconciliationLine } from "@/lib/api"

export interface ReconciliationLinesTableProps {
  lines: ReconciliationLine[]
  /** Fallback currency when a line does not carry one. */
  currency?: string | null
}

/**
 * Line-by-line reconciliation table (core artifact of O1): for each business
 * line, the ordered / delivered / invoiced quantities and prices side by side
 * with the computed variances.
 */
export function ReconciliationLinesTable({
  lines,
  currency,
}: ReconciliationLinesTableProps) {
  if (!lines || lines.length === 0) {
    return (
      <p className="rounded-md border border-[#E5E5E5] bg-white p-6 text-center text-sm text-[#404040]">
        Aucune ligne de rapprochement.
      </p>
    )
  }

  return (
    <div className="overflow-hidden rounded-md border border-[#E5E5E5] bg-white">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-[#E5E5E5] bg-[#FAFAFA]">
              <th className="p-2 text-left font-medium text-[#404040]">N°</th>
              <th className="p-2 text-left font-medium text-[#404040]">Article</th>
              <th className="p-2 text-left font-medium text-[#404040]">
                Description
              </th>
              <th className="p-2 text-right font-medium text-[#404040]">
                Qté cmd.
              </th>
              <th className="p-2 text-right font-medium text-[#404040]">
                Qté livrée
              </th>
              <th className="p-2 text-right font-medium text-[#404040]">
                Qté facturée
              </th>
              <th className="p-2 text-right font-medium text-[#404040]">
                Prix BC
              </th>
              <th className="p-2 text-right font-medium text-[#404040]">
                Prix facture
              </th>
              <th className="p-2 text-right font-medium text-[#404040]">
                Var. qté
              </th>
              <th className="p-2 text-right font-medium text-[#404040]">
                Var. prix
              </th>
              <th className="p-2 text-right font-medium text-[#404040]">
                Var. montant
              </th>
              <th className="p-2 text-center font-medium text-[#404040]">
                Statut
              </th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => {
              const lineCurrency = line.currency_code ?? currency ?? null
              return (
                <tr
                  key={line.id}
                  className="border-b border-[#E5E5E5] transition-colors hover:bg-[#FAFAFA]"
                >
                  <td className="p-2 text-black">{line.line_number}</td>
                  <td className="p-2 text-black">
                    {line.item_number ?? "—"}
                  </td>
                  <td className="max-w-xs truncate p-2 text-black">
                    {line.description ?? "—"}
                  </td>
                  <td className="p-2 text-right text-black">
                    {formatQuantity(line.po_quantity)}
                  </td>
                  <td className="p-2 text-right text-black">
                    {formatQuantity(line.delivered_quantity)}
                  </td>
                  <td className="p-2 text-right text-black">
                    {formatQuantity(line.invoiced_quantity)}
                  </td>
                  <td className="p-2 text-right text-black">
                    {formatAmount(line.po_unit_price, lineCurrency)}
                  </td>
                  <td className="p-2 text-right text-black">
                    {formatAmount(line.invoice_unit_price, lineCurrency)}
                  </td>
                  <td className="p-2 text-right text-black">
                    {formatVariance(line.quantity_variance)}
                  </td>
                  <td className="p-2 text-right text-black">
                    {formatVariance(line.price_variance)}
                  </td>
                  <td className="p-2 text-right font-medium text-black">
                    {formatVariance(line.amount_variance)}
                  </td>
                  <td className="p-2 text-center">
                    <StatusBadge status={line.status} className="text-xs" />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
