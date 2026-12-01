import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"
import { ReconciliationLinesTable } from "@/components/ReconciliationLinesTable"
import type { ReconciliationLine } from "@/lib/api"

const norm = (value: string) => value.replace(/\s+/g, " ")

const LINES: ReconciliationLine[] = [
  {
    id: "line-1",
    reconciliation_id: "rec-1",
    line_number: 1,
    purchase_order_line_id: null,
    delivery_note_line_id: null,
    invoice_line_id: null,
    item_number: "A-100",
    description: "Clavier mécanique",
    po_quantity: 10,
    delivered_quantity: 8,
    invoiced_quantity: 10,
    po_unit_price: 125.5,
    invoice_unit_price: 125.5,
    po_line_total: 1255,
    delivered_line_total: 1004,
    invoice_line_total: 1255,
    quantity_variance: 0,
    price_variance: 0,
    amount_variance: 0,
    status: "ok",
    currency_code: "EUR",
  },
  {
    id: "line-2",
    reconciliation_id: "rec-1",
    line_number: 2,
    purchase_order_line_id: null,
    delivery_note_line_id: null,
    invoice_line_id: null,
    item_number: "B-200",
    description: "Souris sans fil",
    po_quantity: 5,
    delivered_quantity: 5,
    invoiced_quantity: 5,
    po_unit_price: 49.9,
    invoice_unit_price: 54.9,
    po_line_total: 249.5,
    delivered_line_total: 249.5,
    invoice_line_total: 274.5,
    quantity_variance: 0,
    price_variance: 5,
    amount_variance: 25,
    status: "discrepancy",
    currency_code: "EUR",
  },
]

describe("ReconciliationLinesTable", () => {
  it("displays the ordered, delivered and invoiced quantities", () => {
    render(<ReconciliationLinesTable lines={LINES} />)

    const firstRow = screen.getByText("A-100").closest("tr") as HTMLElement
    const firstCells = Array.from(firstRow.querySelectorAll("td")).map(
      (cell) => cell.textContent
    )

    expect(firstCells[0]).toBe("1")
    expect(firstCells[1]).toBe("A-100")
    expect(firstCells[2]).toBe("Clavier mécanique")
    expect(firstCells[3]).toBe("10")
    expect(firstCells[4]).toBe("8")
    expect(firstCells[5]).toBe("10")
  })

  it("formats the prices with 2 decimals and a thousands separator", () => {
    render(<ReconciliationLinesTable lines={LINES} />)

    const firstRow = screen.getByText("A-100").closest("tr") as HTMLElement
    const firstCells = Array.from(firstRow.querySelectorAll("td")).map(
      (cell) => cell.textContent
    )

    expect(norm(firstCells[6] ?? "")).toBe("EUR 125,50")
    expect(norm(firstCells[7] ?? "")).toBe("EUR 125,50")
  })

  it("displays the variances with their sign", () => {
    render(<ReconciliationLinesTable lines={LINES} />)

    const secondRow = screen.getByText("B-200").closest("tr") as HTMLElement
    const secondCells = Array.from(secondRow.querySelectorAll("td")).map(
      (cell) => cell.textContent
    )

    expect(norm(secondCells[8] ?? "")).toBe("+0,00")
    expect(norm(secondCells[9] ?? "")).toBe("+5,00")
    expect(norm(secondCells[10] ?? "")).toBe("+25,00")
    expect(secondCells[11]).toBe("DISCREPANCY")
  })

  it("shows an explicit message when there is no line", () => {
    render(<ReconciliationLinesTable lines={[]} />)
    expect(screen.getByText(/aucune ligne/i)).toBeInTheDocument()
  })
})
