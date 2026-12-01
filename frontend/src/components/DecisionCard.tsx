import { useState } from "react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { StatusBadge } from "@/components/StatusBadge"
import { formatAmount, formatConfidence } from "@/lib/format"
import {
  DECISION_ACTION_LABELS,
  DECISION_STATUS_LABELS,
  label,
} from "@/lib/labels"
import type {
  Decision,
  DecisionValidationPayload,
  ValidationAction,
} from "@/lib/api"

export interface DecisionCardProps {
  decision: Decision
  /** Called when the human validates the proposed decision. */
  onValidate?: (payload: DecisionValidationPayload) => void
  /** Disables the validation form while a call is in flight. */
  busy?: boolean
}

const VALIDATION_ACTIONS: { value: ValidationAction; label: string }[] = [
  { value: "approved", label: "Approuver" },
  { value: "rejected", label: "Rejeter" },
  { value: "modified", label: "Modifier" },
]

/**
 * A decision proposed by the agent (or the rule engine) with the human
 * validation form attached to it (O2: "validée par un humain").
 */
export function DecisionCard({ decision, onValidate, busy = false }: DecisionCardProps) {
  const [action, setAction] = useState<ValidationAction>("approved")
  const [finalAction, setFinalAction] = useState<string>(decision.action)
  const [finalAmount, setFinalAmount] = useState<string>(
    decision.proposed_amount === null ? "" : String(decision.proposed_amount)
  )
  const [comment, setComment] = useState<string>("")
  const [validator, setValidator] = useState<string>("")

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!onValidate) return

    const amount = finalAmount.trim() === "" ? undefined : Number(finalAmount)
    const payload: DecisionValidationPayload = {
      action,
      validator: validator.trim(),
    }
    if (comment.trim() !== "") payload.comment = comment.trim()
    if (amount !== undefined && Number.isFinite(amount)) {
      payload.final_amount = amount
    }
    if (action === "modified") {
      payload.final_action = finalAction as DecisionValidationPayload["final_action"]
    }

    onValidate(payload)
  }

  return (
    <article className="rounded-md border border-[#E5E5E5] bg-white">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E5E5E5] p-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="default" className="text-xs" data-testid="decision-action">
            {(decision.action ?? "").toUpperCase()}
          </Badge>
          <span className="text-sm font-medium text-black">
            {label(DECISION_ACTION_LABELS, decision.action)}
          </span>
          <StatusBadge status={decision.status} className="text-xs" />
        </div>
        <div className="text-right text-xs text-[#404040]">
          <div>Confiance : {formatConfidence(decision.confidence)}</div>
          <div>
            Montant proposé :{" "}
            <span className="font-medium text-black">
              {formatAmount(decision.proposed_amount)}
            </span>
          </div>
        </div>
      </header>

      <div className="p-4">
        <p className="text-sm text-black" data-testid="decision-rationale">
          {decision.rationale || "Aucune justification fournie."}
        </p>

        <dl className="mt-3 grid grid-cols-1 gap-2 text-xs text-[#404040] sm:grid-cols-3">
          <div>
            <dt className="font-medium">Montant facturé</dt>
            <dd className="text-black">
              {formatAmount(decision.invoiced_amount)}
            </dd>
          </div>
          <div>
            <dt className="font-medium">Statut de la décision</dt>
            <dd className="text-black">
              {label(DECISION_STATUS_LABELS, decision.status)}
            </dd>
          </div>
          <div>
            <dt className="font-medium">Modèle</dt>
            <dd className="text-black">{decision.model ?? "—"}</dd>
          </div>
        </dl>

        {onValidate && (
          <form
            onSubmit={handleSubmit}
            className="mt-4 space-y-4 border-t border-[#E5E5E5] pt-4"
          >
            <fieldset>
              <legend className="mb-2 text-xs font-medium text-[#404040]">
                Validation humaine
              </legend>
              <div className="flex flex-wrap gap-4">
                {VALIDATION_ACTIONS.map((item) => (
                  <label
                    key={item.value}
                    className="flex items-center gap-2 text-sm text-black"
                  >
                    <input
                      type="radio"
                      name={`decision-action-${decision.id}`}
                      value={item.value}
                      checked={action === item.value}
                      onChange={() => setAction(item.value)}
                    />
                    {item.label}
                  </label>
                ))}
              </div>
            </fieldset>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="flex flex-col gap-1">
                <label
                  htmlFor={`decision-validator-${decision.id}`}
                  className="text-xs font-medium text-[#404040]"
                >
                  Identité du validateur
                </label>
                <input
                  id={`decision-validator-${decision.id}`}
                  type="text"
                  value={validator}
                  onChange={(event) => setValidator(event.target.value)}
                  placeholder="ex. Service Achats"
                  className="rounded-md border border-[#E5E5E5] bg-white px-3 py-2 text-sm text-black focus:border-black focus:outline-none focus:ring-2 focus:ring-black"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label
                  htmlFor={`decision-amount-${decision.id}`}
                  className="text-xs font-medium text-[#404040]"
                >
                  Montant final
                </label>
                <input
                  id={`decision-amount-${decision.id}`}
                  type="number"
                  step="0.01"
                  value={finalAmount}
                  onChange={(event) => setFinalAmount(event.target.value)}
                  className="rounded-md border border-[#E5E5E5] bg-white px-3 py-2 text-sm text-black focus:border-black focus:outline-none focus:ring-2 focus:ring-black"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label
                  htmlFor={`decision-final-action-${decision.id}`}
                  className="text-xs font-medium text-[#404040]"
                >
                  Décision finale (si modification)
                </label>
                <select
                  id={`decision-final-action-${decision.id}`}
                  value={finalAction}
                  onChange={(event) => setFinalAction(event.target.value)}
                  disabled={action !== "modified"}
                  className="rounded-md border border-[#E5E5E5] bg-white px-3 py-2 text-sm text-black focus:border-black focus:outline-none focus:ring-2 focus:ring-black disabled:opacity-50"
                >
                  {Object.entries(DECISION_ACTION_LABELS).map(([value, text]) => (
                    <option key={value} value={value}>
                      {text}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex flex-col gap-1">
                <label
                  htmlFor={`decision-comment-${decision.id}`}
                  className="text-xs font-medium text-[#404040]"
                >
                  Commentaire
                </label>
                <textarea
                  id={`decision-comment-${decision.id}`}
                  value={comment}
                  onChange={(event) => setComment(event.target.value)}
                  rows={2}
                  className="rounded-md border border-[#E5E5E5] bg-white px-3 py-2 text-sm text-black focus:border-black focus:outline-none focus:ring-2 focus:ring-black"
                />
              </div>
            </div>

            <Button type="submit" disabled={busy}>
              {busy ? "Validation en cours…" : "Valider la décision"}
            </Button>
          </form>
        )}
      </div>
    </article>
  )
}
