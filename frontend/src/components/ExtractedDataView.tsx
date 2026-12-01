import { useEffect, useState } from "react"
import { Badge } from "@/components/ui/badge"
import { documentsApi, type ExtractedData } from "@/lib/api"
import { formatAmount, formatQuantity } from "@/lib/format"

export interface ExtractedDataViewProps {
  documentId: string
}

/** Extracted header, lines and confidence scores of a processed document. */
export function ExtractedDataView({ documentId }: ExtractedDataViewProps) {
  const [data, setData] = useState<ExtractedData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false

    const load = async () => {
      try {
        setLoading(true)
        setError(null)
        const response = await documentsApi.getExtracted(documentId)
        if (!cancelled) setData(response.data)
      } catch (loadError) {
        if (!cancelled) {
          setError(
            loadError instanceof Error
              ? loadError.message
              : "Impossible de charger les données extraites."
          )
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    void load()
    return () => {
      cancelled = true
    }
  }, [documentId])

  if (loading) {
    return (
      <div className="rounded border border-[#E5E5E5] bg-white p-4 text-center text-xs text-[#404040]">
        Chargement des données extraites…
      </div>
    )
  }

  if (error) {
    return (
      <div
        role="alert"
        className="rounded border border-[#E5E5E5] bg-white p-4 text-center text-xs text-destructive"
      >
        {error}
      </div>
    )
  }

  if (!data) {
    return (
      <div className="rounded border border-[#E5E5E5] bg-white p-4 text-center text-xs text-[#404040]">
        Aucune donnée extraite.
      </div>
    )
  }

  const currency = data.currency_code

  return (
    <div className="space-y-4">
      <div className="rounded border border-[#E5E5E5] bg-white p-3">
        <h3 className="mb-3 text-sm font-semibold text-black">
          Informations extraites
        </h3>
        <dl className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
          {data.po_number && (
            <div>
              <dt className="mb-0.5 text-xs text-[#404040]">N° BC</dt>
              <dd className="text-sm font-medium text-black">{data.po_number}</dd>
            </div>
          )}
          {data.invoice_number && (
            <div>
              <dt className="mb-0.5 text-xs text-[#404040]">N° facture</dt>
              <dd className="text-sm font-medium text-black">
                {data.invoice_number}
              </dd>
            </div>
          )}
          {data.delivery_note_number && (
            <div>
              <dt className="mb-0.5 text-xs text-[#404040]">N° BL</dt>
              <dd className="text-sm font-medium text-black">
                {data.delivery_note_number}
              </dd>
            </div>
          )}
          {data.vendor_name && (
            <div>
              <dt className="mb-0.5 text-xs text-[#404040]">Fournisseur</dt>
              <dd className="text-sm font-medium text-black">{data.vendor_name}</dd>
            </div>
          )}
          {data.total_amount !== null && (
            <div>
              <dt className="mb-0.5 text-xs text-[#404040]">Montant total</dt>
              <dd className="text-sm font-medium text-black">
                {formatAmount(data.total_amount, currency)}
              </dd>
            </div>
          )}
          {data.tax_amount !== null && (
            <div>
              <dt className="mb-0.5 text-xs text-[#404040]">TVA</dt>
              <dd className="text-sm font-medium text-black">
                {formatAmount(data.tax_amount, currency)}
              </dd>
            </div>
          )}
        </dl>

        <div className="mt-3 flex items-center justify-between border-t border-[#E5E5E5] pt-3 text-xs">
          <span className="text-[#404040]">Modèle d'extraction</span>
          <span className="font-medium text-black">{data.extraction_model}</span>
        </div>
      </div>

      {data.line_items && data.line_items.length > 0 && (
        <div className="rounded border border-[#E5E5E5] bg-white p-3">
          <h3 className="mb-3 text-sm font-semibold text-black">Lignes</h3>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#E5E5E5] bg-[#FAFAFA]">
                  <th className="p-2 text-left font-medium text-[#404040]">Article</th>
                  <th className="p-2 text-left font-medium text-[#404040]">
                    Description
                  </th>
                  <th className="p-2 text-right font-medium text-[#404040]">Qté</th>
                  <th className="p-2 text-right font-medium text-[#404040]">
                    Prix unitaire
                  </th>
                  <th className="p-2 text-right font-medium text-[#404040]">
                    Total
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.line_items.map((item, index) => (
                  <tr key={index} className="border-b border-[#E5E5E5]">
                    <td className="p-2 text-black">{item.item_number ?? "—"}</td>
                    <td className="p-2 text-black">{item.description ?? "—"}</td>
                    <td className="p-2 text-right text-black">
                      {formatQuantity(item.quantity)}
                    </td>
                    <td className="p-2 text-right text-black">
                      {formatAmount(item.unit_price, currency)}
                    </td>
                    <td className="p-2 text-right font-medium text-black">
                      {formatAmount(item.line_total, currency)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {data.confidence_scores &&
        Object.keys(data.confidence_scores).length > 0 && (
          <div className="rounded border border-[#E5E5E5] bg-white p-3">
            <h3 className="mb-3 text-sm font-semibold text-black">
              Confiance d'extraction
            </h3>
            <div className="space-y-1.5">
              {Object.entries(data.confidence_scores).map(([field, score]) => (
                <div
                  key={field}
                  className="flex items-center justify-between gap-2"
                >
                  <span className="text-sm capitalize text-[#404040]">
                    {field.replace(/_/g, " ")}
                  </span>
                  <Badge variant="outline" className="w-14 justify-center text-xs">
                    {Math.round(score * 100)} %
                  </Badge>
                </div>
              ))}
            </div>
          </div>
        )}
    </div>
  )
}
