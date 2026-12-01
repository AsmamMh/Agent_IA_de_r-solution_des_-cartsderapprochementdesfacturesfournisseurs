import { useState } from "react"
import { File, Upload, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { documentsApi, type DocumentType } from "@/lib/api"

export interface DocumentUploadProps {
  workspaceId: string
  onUploadComplete: () => void
}

const DOCUMENT_TYPE_LABELS: Record<DocumentType, string> = {
  purchase_order: "Bon de commande",
  delivery_note: "Bon de livraison",
  invoice: "Facture",
}

/** Guess the document type from the file name (PO / BL / invoice). */
export function detectDocumentType(fileName: string): DocumentType {
  const lower = fileName.toLowerCase()
  if (
    lower.includes("po-") ||
    lower.includes("_po") ||
    lower.includes("po_") ||
    lower.includes("purchase-order") ||
    lower.includes("purchase_order") ||
    lower.includes("purchase order")
  ) {
    return "purchase_order"
  }
  if (
    lower.includes("delivery-note") ||
    lower.includes("delivery_note") ||
    lower.includes("delivery note") ||
    lower.includes("dn-") ||
    lower.includes("_dn") ||
    lower.includes("dn_")
  ) {
    return "delivery_note"
  }
  if (
    lower.includes("invoice") ||
    lower.includes("_inv") ||
    lower.includes("inv-") ||
    lower.includes("inv_") ||
    lower.includes("facture")
  ) {
    return "invoice"
  }
  return "invoice"
}

export function DocumentUpload({
  workspaceId,
  onUploadComplete,
}: DocumentUploadProps) {
  const [selectedFiles, setSelectedFiles] = useState<File[]>([])
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleUpload = async () => {
    if (selectedFiles.length === 0) return

    setUploading(true)
    setError(null)
    try {
      for (const file of selectedFiles) {
        await documentsApi.upload(workspaceId, detectDocumentType(file.name), file)
      }
      setSelectedFiles([])
      onUploadComplete()
    } catch (uploadError) {
      const message =
        uploadError instanceof Error
          ? uploadError.message
          : "Le téléversement a échoué. Veuillez réessayer."
      setError(message)
    } finally {
      setUploading(false)
    }
  }

  return (
    <Card className="border border-[#E5E5E5] bg-white">
      <div className="p-6">
        <label
          htmlFor="document-upload"
          className="mb-2 block text-sm font-medium text-black"
        >
          Importer des documents
        </label>
        <p className="mb-3 text-xs text-[#404040]">
          PDF uniquement. Le type est déduit du nom du fichier (BC, BL, facture).
        </p>
        <input
          id="document-upload"
          type="file"
          multiple
          accept=".pdf"
          onChange={(event) =>
            setSelectedFiles(Array.from(event.target.files ?? []))
          }
          className="block w-full text-sm text-[#404040] file:mr-3 file:rounded-md file:border file:border-[#E5E5E5] file:bg-white file:px-3 file:py-2 file:text-sm file:font-medium file:text-black hover:file:bg-[#F5F5F5]"
        />

        {selectedFiles.length > 0 && (
          <ul className="mt-4 space-y-2">
            {selectedFiles.map((file, index) => (
              <li
                key={`${file.name}-${index}`}
                className="flex items-center justify-between rounded-md border border-[#E5E5E5] bg-white p-3"
              >
                <div className="flex items-center gap-2.5">
                  <File className="h-4 w-4 text-[#404040]" aria-hidden="true" />
                  <div className="flex flex-col">
                    <span className="text-sm text-black">{file.name}</span>
                    <span className="text-xs text-[#404040]">
                      Type détecté :{" "}
                      {DOCUMENT_TYPE_LABELS[detectDocumentType(file.name)]} •{" "}
                      {(file.size / 1024 / 1024).toFixed(2)} Mo
                    </span>
                  </div>
                </div>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7"
                  onClick={() =>
                    setSelectedFiles((files) => files.filter((_, i) => i !== index))
                  }
                  aria-label={`Retirer ${file.name}`}
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </Button>
              </li>
            ))}
          </ul>
        )}

        {error && (
          <p role="alert" className="mt-3 text-sm text-destructive">
            {error}
          </p>
        )}

        <Button
          onClick={handleUpload}
          disabled={uploading || selectedFiles.length === 0}
          className="mt-4 h-9"
        >
          <Upload className="mr-2 h-3.5 w-3.5" aria-hidden="true" />
          {uploading
            ? "Téléversement…"
            : `Téléverser ${selectedFiles.length} fichier(s)`}
        </Button>
      </div>
    </Card>
  )
}
