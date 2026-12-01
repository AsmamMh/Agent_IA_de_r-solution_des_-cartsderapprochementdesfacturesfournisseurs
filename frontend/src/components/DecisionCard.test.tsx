import { describe, expect, it, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { DecisionCard } from "@/components/DecisionCard"
import type { Decision } from "@/lib/api"

const DECISION: Decision = {
  id: "dec-1",
  workspace_id: "ws-1",
  reconciliation_id: "rec-1",
  action: "pay_partially",
  rationale: "Livraison partielle : 8 unités sur 10 ont été réceptionnées.",
  proposed_amount: 800,
  invoiced_amount: 1000,
  confidence: 0.82,
  status: "proposed",
  model: "MiniMax-M3.1-Flash",
  prompt_version: "v1",
  tokens_in: 120,
  tokens_out: 60,
  cost_usd: 0.01,
  latency_ms: 1500,
  trace_id: "trace-1",
  rationale_steps: null,
  created_at: "2026-11-28T10:00:00Z",
  updated_at: "2026-11-28T10:00:00Z",
}

describe("DecisionCard", () => {
  it("displays the proposed action and its rationale", () => {
    render(<DecisionCard decision={DECISION} />)

    expect(screen.getByTestId("decision-action")).toHaveTextContent(
      "PAY_PARTIALLY"
    )
    expect(screen.getByText("Payer partiellement")).toBeInTheDocument()
    expect(screen.getByTestId("decision-rationale")).toHaveTextContent(
      "Livraison partielle : 8 unités sur 10 ont été réceptionnées."
    )
    expect(screen.getByText(/82,0 %/)).toBeInTheDocument()
  })

  it("emits the validation event when a human approves the decision", async () => {
    const user = userEvent.setup()
    const onValidate = vi.fn()

    render(<DecisionCard decision={DECISION} onValidate={onValidate} />)

    await user.type(
      screen.getByLabelText("Identité du validateur"),
      "Service Achats"
    )
    await user.click(screen.getByLabelText("Approuver"))
    await user.click(
      screen.getByRole("button", { name: "Valider la décision" })
    )

    expect(onValidate).toHaveBeenCalledTimes(1)
    expect(onValidate).toHaveBeenCalledWith(
      expect.objectContaining({
        action: "approved",
        validator: "Service Achats",
      })
    )
  })

  it("emits the validation event with the final action when modified", async () => {
    const user = userEvent.setup()
    const onValidate = vi.fn()

    render(<DecisionCard decision={DECISION} onValidate={onValidate} />)

    await user.type(screen.getByLabelText("Identité du validateur"), "Finance")
    await user.click(screen.getByLabelText("Modifier"))
    await user.selectOptions(
      screen.getByLabelText("Décision finale (si modification)"),
      "request_correction"
    )
    await user.click(
      screen.getByRole("button", { name: "Valider la décision" })
    )

    expect(onValidate).toHaveBeenCalledWith(
      expect.objectContaining({
        action: "modified",
        final_action: "request_correction",
        validator: "Finance",
      })
    )
  })

  it("hides the validation form when no handler is provided", () => {
    render(<DecisionCard decision={DECISION} />)
    expect(
      screen.queryByRole("button", { name: "Valider la décision" })
    ).not.toBeInTheDocument()
  })
})
