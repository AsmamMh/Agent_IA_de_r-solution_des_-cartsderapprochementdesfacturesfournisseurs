import { Fragment, useState } from "react"
import { ChevronDown, ChevronUp, Download, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { StatusBadge } from "@/components/StatusBadge"
import { DOCUMENT_TYPE_LABELS, label } from "@/lib/labels"
import type { Document } from "@/lib/api"

export interface DocumentTableProps {
  documents: Document[]
  /** Rendered under the row when it is expanded. */
  renderExpanded?: (document: Document) => React.ReactNode
  onDelete?: (document: Document) => void
  onDownload?: (document: Document) => void
  /** Id of the document whose download is in flight. */
  downloadingId?: string | null
}

/**
 * Table of the documents of a workspace: type, file name, processing status
 * (upper case) and actions. Rows can be expanded to reveal the extracted data.
 */
export function DocumentTable({
  documents,
  renderExpanded,
  onDelete,
  onDownload,
  downloadingId,
}: DocumentTableProps) {
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set())

  const toggleRow = (documentId: string) => {
    setExpandedIds((previous) => {
      const next = new Set(previous)
      if (next.has(documentId)) {
        next.delete(documentId)
      } else {
        next.add(documentId)
      }
      return next
    })
  }

  if (documents.length === 0) {
    return (
      <div className="rounded-md border border-[#E5E5E5] bg-white">
        <div className="p-12 text-center text-[#404040]">
          Aucun document téléversé. Importez des documents pour commencer.
        </div>
      </div>
    )
  }

  return (
    <div className="overflow-hidden rounded-md border border-[#E5E5E5] bg-white">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse">
          <thead>
            <tr className="border-b border-[#E5E5E5] bg-[#FAFAFA]">
              <th className="w-8 p-2 text-left text-xs font-medium text-[#404040]" />
              <th className="p-2 text-left text-xs font-medium text-[#404040]">
                Type
              </th>
              <th className="p-2 text-left text-xs font-medium text-[#404040]">
                Fichier
              </th>
              <th className="p-2 text-center text-xs font-medium text-[#404040]">
                Statut
              </th>
              <th className="p-2 text-center text-xs font-medium text-[#404040]">
                Pages
              </th>
              <th className="p-2 text-right text-xs font-medium text-[#404040]">
                Actions
              </th>
            </tr>
          </thead>
          <tbody>
            {documents.map((document) => {
              const isExpanded = expandedIds.has(document.id)
              return (
                <Fragment key={document.id}>
                  <tr className="border-b border-[#E5E5E5] transition-colors hover:bg-[#FAFAFA]">
                    <td className="p-2">
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-6 w-6"
                        onClick={() => toggleRow(document.id)}
                        aria-label={
                          isExpanded
                            ? `Replier ${document.file_name}`
                            : `Déplier ${document.file_name}`
                        }
                        aria-expanded={isExpanded}
                      >
                        {isExpanded ? (
                          <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                        ) : (
                          <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                      </Button>
                    </td>
                    <td className="p-2">
                      <span className="text-xs text-black">
                        {label(DOCUMENT_TYPE_LABELS, document.document_type)}
                      </span>
                    </td>
                    <td className="p-2">
                      <span className="block max-w-xs truncate text-xs text-black">
                        {document.file_name}
                      </span>
                    </td>
                    <td className="p-2 text-center">
                      <StatusBadge status={document.status} className="text-xs" />
                    </td>
                    <td className="p-2 text-center">
                      <span className="text-xs text-black">
                        {document.page_count ?? "—"}
                      </span>
                    </td>
                    <td className="p-2">
                      <div className="flex items-center justify-end gap-0.5">
                        {onDownload && (
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-6 w-6"
                            onClick={() => onDownload(document)}
                            disabled={downloadingId === document.id}
                            aria-label={`Télécharger ${document.file_name}`}
                          >
                            <Download className="h-3.5 w-3.5" aria-hidden="true" />
                          </Button>
                        )}
                        {onDelete && (
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-6 w-6 text-[#404040] hover:text-destructive"
                            onClick={() => onDelete(document)}
                            aria-label={`Supprimer ${document.file_name}`}
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                  {isExpanded && (
                    <tr>
                      <td colSpan={6} className="bg-[#FAFAFA] p-0">
                        <div className="p-3">
                          {renderExpanded ? (
                            renderExpanded(document)
                          ) : (
                            <p className="text-xs text-[#404040]">
                              Aucune donnée extraite.
                            </p>
                          )}
                        </div>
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
  )
}
