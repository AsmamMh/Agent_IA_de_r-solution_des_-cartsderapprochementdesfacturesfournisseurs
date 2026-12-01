import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"
import { DiscrepancyList } from "@/components/DiscrepancyList"
import type { Discrepancy } from "@/lib/api"

const DISCREPANCIES: Discrepancy[] = [
  {
    id: "disc-1",
    type: "quantity_mismatch",
    severity: "high",
    item_number: "A-100",
    message: "Quantité facturée (10) supérieure à la quantité livrée (8).",
  },
  {
    id: "disc-2",
    type: "price_change",
    severity: "critical",
    item_number: "B-200",
    message: "Prix unitaire facturé supérieur au prix du bon de commande.",
  },
]

describe("DiscrepancyList", () => {
  it("displays the type, the severity and the message of each écart", () => {
    render(<DiscrepancyList discrepancies={DISCREPANCIES} />)

    expect(screen.getByText("Écart de quantité")).toBeInTheDocument()
    expect(screen.getByText("Écart de prix")).toBeInTheDocument()
    expect(screen.getByText("Élevée")).toBeInTheDocument()
    expect(screen.getByText("Critique")).toBeInTheDocument()
    expect(
      screen.getByText(
        "Quantité facturée (10) supérieure à la quantité livrée (8)."
      )
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        "Prix unitaire facturé supérieur au prix du bon de commande."
      )
    ).toBeInTheDocument()
  })

  it("shows an explicit message when there is no écart", () => {
    render(<DiscrepancyList discrepancies={[]} />)
    expect(screen.getByText(/aucun écart/i)).toBeInTheDocument()
  })
})
