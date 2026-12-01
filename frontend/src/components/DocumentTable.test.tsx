import { describe, expect, it, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { DocumentTable } from "@/components/DocumentTable"
import type { Document } from "@/lib/api"

const DOCUMENTS: Document[] = [
  {
    id: "doc-1",
    workspace_id: "ws-1",
    document_type: "purchase_order",
    status: "PROCESSED",
    file_name: "acme-po.pdf",
    file_size: 1024,
    page_count: 2,
    created_at: "2026-11-28T10:00:00Z",
    updated_at: "2026-11-28T10:00:00Z",
  },
  {
    id: "doc-2",
    workspace_id: "ws-1",
    document_type: "delivery_note",
    status: "PROCESSING",
    file_name: "acme-dn.pdf",
    file_size: 2048,
    page_count: null,
    created_at: "2026-11-28T10:00:00Z",
    updated_at: "2026-11-28T10:00:00Z",
  },
  {
    id: "doc-3",
    workspace_id: "ws-1",
    document_type: "invoice",
    status: "FAILED",
    file_name: "acme-invoice.pdf",
    file_size: 4096,
    page_count: 1,
    created_at: "2026-11-28T10:00:00Z",
    updated_at: "2026-11-28T10:00:00Z",
  },
  {
    id: "doc-4",
    workspace_id: "ws-1",
    document_type: "invoice",
    status: "UPLOADED",
    file_name: "acme-invoice-2.pdf",
    file_size: 4096,
    page_count: null,
    created_at: "2026-11-28T10:00:00Z",
    updated_at: "2026-11-28T10:00:00Z",
  },
]

describe("DocumentTable", () => {
  it("renders one row per document with its type and file name", () => {
    render(<DocumentTable documents={DOCUMENTS} />)

    expect(screen.getByText("acme-po.pdf")).toBeInTheDocument()
    expect(screen.getByText("acme-invoice.pdf")).toBeInTheDocument()
    expect(screen.getByText("Bon de commande")).toBeInTheDocument()
    expect(screen.getAllByRole("row")).toHaveLength(DOCUMENTS.length + 1)
  })

  it("displays the status badge in upper case", () => {
    render(<DocumentTable documents={DOCUMENTS} />)

    expect(screen.getByText("PROCESSED")).toBeInTheDocument()
    expect(screen.getByText("PROCESSING")).toBeInTheDocument()
    expect(screen.getByText("FAILED")).toBeInTheDocument()
    expect(screen.getByText("UPLOADED")).toBeInTheDocument()
  })

  it("expands a row to reveal the extracted content", async () => {
    const user = userEvent.setup()
    render(
      <DocumentTable
        documents={DOCUMENTS}
        renderExpanded={(document) => (
          <p>Contenu extrait de {document.file_name}</p>
        )}
      />
    )

    expect(
      screen.queryByText("Contenu extrait de acme-po.pdf")
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Déplier acme-po.pdf" }))

    expect(
      screen.getByText("Contenu extrait de acme-po.pdf")
    ).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Replier acme-po.pdf" }))

    expect(
      screen.queryByText("Contenu extrait de acme-po.pdf")
    ).not.toBeInTheDocument()
  })

  it("calls the delete and download callbacks", async () => {
    const user = userEvent.setup()
    const onDelete = vi.fn()
    const onDownload = vi.fn()

    render(
      <DocumentTable
        documents={DOCUMENTS}
        onDelete={onDelete}
        onDownload={onDownload}
      />
    )

    await user.click(
      screen.getByRole("button", { name: "Télécharger acme-po.pdf" })
    )
    expect(onDownload).toHaveBeenCalledWith(DOCUMENTS[0])

    await user.click(
      screen.getByRole("button", { name: "Supprimer acme-po.pdf" })
    )
    expect(onDelete).toHaveBeenCalledWith(DOCUMENTS[0])
  })

  it("shows an empty state when there is no document", () => {
    render(<DocumentTable documents={[]} />)
    expect(screen.getByText(/aucun document/i)).toBeInTheDocument()
  })
})
