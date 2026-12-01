import { useCallback, useEffect, useMemo, useState } from "react"
import { FlaskConical, Play } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { ErrorMessage } from "@/components/ErrorMessage"
import { LoadingState } from "@/components/LoadingState"
import { StatusBadge } from "@/components/StatusBadge"
import { formatAmount, formatDateTime, formatPercent, toNumber } from "@/lib/format"
import {
  evaluationApi,
  type AnnotatedCase,
  type EvaluationMode,
  type EvaluationRun,
  type Numeric,
} from "@/lib/api"

const MODE_LABELS: Record<string, string> = {
  rules_only: "Règles seules",
  rules_plus_agent: "Règles + agent",
}

export function EvaluationPage() {
  const [cases, setCases] = useState<AnnotatedCase[]>([])
  const [runs, setRuns] = useState<EvaluationRun[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [runName, setRunName] = useState("")
  const [mode, setMode] = useState<EvaluationMode>("rules_plus_agent")
  const [launching, setLaunching] = useState(false)

  const load = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const [casesResponse, runsResponse] = await Promise.all([
        evaluationApi.listCases(),
        evaluationApi.listRuns(),
      ])
      setCases(casesResponse.data ?? [])
      setRuns(runsResponse.data ?? [])
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Impossible de charger les données d'évaluation."
      )
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const launch = async () => {
    setLaunching(true)
    setError(null)
    try {
      await evaluationApi.run({
        name: runName.trim() || `Campagne ${new Date().toLocaleDateString("fr-FR")}`,
        mode,
      })
      setRunName("")
      await load()
    } catch (launchError) {
      setError(
        launchError instanceof Error
          ? launchError.message
          : "Le lancement de la campagne a échoué."
      )
    } finally {
      setLaunching(false)
    }
  }

  /** Latest completed run per mode, for the rules vs rules+agent comparison. */
  const comparison = useMemo(() => {
    const latest: Partial<Record<EvaluationMode, EvaluationRun>> = {}
    for (const run of runs) {
      const runMode = run.mode as EvaluationMode
      if (runMode !== "rules_only" && runMode !== "rules_plus_agent") continue
      if (!latest[runMode] || latest[runMode]!.created_at < run.created_at) {
        latest[runMode] = run
      }
    }
    return latest
  }, [runs])

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-black">Évaluation</h1>
        <p className="text-sm text-[#404040]">
          Protocole d&apos;évaluation sur le jeu de cas annotés : mesure de la
          qualité des décisions, des approbations erronées, du coût et du temps.
        </p>
      </div>

      {error && <ErrorMessage message={error} onRetry={() => void load()} />}

      <Card className="border border-[#E5E5E5] bg-white">
        <div className="p-6">
          <h2 className="mb-3 text-sm font-semibold text-black">
            Lancer une campagne d&apos;évaluation
          </h2>
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex min-w-[240px] flex-1 flex-col gap-1">
              <label
                htmlFor="run-name"
                className="text-xs font-medium text-[#404040]"
              >
                Nom de la campagne
              </label>
              <input
                id="run-name"
                type="text"
                value={runName}
                onChange={(event) => setRunName(event.target.value)}
                placeholder="ex. Campagne v1 — jeu complet"
                className="rounded-md border border-[#E5E5E5] bg-white px-3 py-2 text-sm text-black focus:border-black focus:outline-none focus:ring-2 focus:ring-black"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label
                htmlFor="run-mode"
                className="text-xs font-medium text-[#404040]"
              >
                Mode
              </label>
              <select
                id="run-mode"
                value={mode}
                onChange={(event) => setMode(event.target.value as EvaluationMode)}
                className="rounded-md border border-[#E5E5E5] bg-white px-3 py-2 text-sm text-black focus:border-black focus:outline-none focus:ring-2 focus:ring-black"
              >
                <option value="rules_plus_agent">Règles + agent</option>
                <option value="rules_only">Règles seules</option>
              </select>
            </div>
            <Button onClick={() => void launch()} disabled={launching}>
              <Play className="mr-2 h-4 w-4" aria-hidden="true" />
              {launching ? "Lancement…" : "Lancer la campagne"}
            </Button>
          </div>
        </div>
      </Card>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-black">
          Comparaison « règles seules » vs « règles + agent »
        </h2>
        <div className="overflow-hidden rounded-md border border-[#E5E5E5] bg-white">
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr className="border-b border-[#E5E5E5] bg-[#FAFAFA]">
                <th className="p-2 text-left font-medium text-[#404040]">Métrique</th>
                <th className="p-2 text-right font-medium text-[#404040]">
                  Règles seules
                </th>
                <th className="p-2 text-right font-medium text-[#404040]">
                  Règles + agent
                </th>
              </tr>
            </thead>
            <tbody>
              <MetricRow
                label="Cas évalués"
                rulesOnly={comparison.rules_only?.total_cases ?? null}
                rulesPlusAgent={comparison.rules_plus_agent?.total_cases ?? null}
                format={(value) => String(value ?? "—")}
              />
              <MetricRow
                label="Taux de décisions correctes"
                rulesOnly={comparison.rules_only?.correct_decisions ?? null}
                rulesPlusAgent={comparison.rules_plus_agent?.correct_decisions ?? null}
                totalRulesOnly={comparison.rules_only?.total_cases ?? null}
                totalRulesPlusAgent={comparison.rules_plus_agent?.total_cases ?? null}
                format={(value, total) => {
                  const totalNumber = toNumber(total)
                  return totalNumber
                    ? formatPercent((toNumber(value) ?? 0) / totalNumber)
                    : "—"
                }}
              />
              <MetricRow
                label="Approbations erronées"
                rulesOnly={comparison.rules_only?.false_approvals ?? null}
                rulesPlusAgent={comparison.rules_plus_agent?.false_approvals ?? null}
                format={(value) => String(value ?? "—")}
              />
              <MetricRow
                label="Taux d'intervention humaine"
                rulesOnly={comparison.rules_only?.human_intervention_cases ?? null}
                rulesPlusAgent={
                  comparison.rules_plus_agent?.human_intervention_cases ?? null
                }
                totalRulesOnly={comparison.rules_only?.total_cases ?? null}
                totalRulesPlusAgent={comparison.rules_plus_agent?.total_cases ?? null}
                format={(value, total) => {
                  const totalNumber = toNumber(total)
                  return totalNumber
                    ? formatPercent((toNumber(value) ?? 0) / totalNumber)
                    : "—"
                }}
              />
              <MetricRow
                label="Coût total (USD)"
                rulesOnly={comparison.rules_only?.total_cost_usd ?? null}
                rulesPlusAgent={comparison.rules_plus_agent?.total_cost_usd ?? null}
                format={(value) => formatAmount(value, "USD")}
              />
              <MetricRow
                label="Temps total (ms)"
                rulesOnly={comparison.rules_only?.total_latency_ms ?? null}
                rulesPlusAgent={comparison.rules_plus_agent?.total_latency_ms ?? null}
                format={(value) => String(value ?? "—")}
              />
            </tbody>
          </table>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-black">Campagnes</h2>
        {loading ? (
          <LoadingState label="Chargement des campagnes…" />
        ) : runs.length === 0 ? (
          <p className="rounded-md border border-[#E5E5E5] bg-white p-6 text-center text-sm text-[#404040]">
            Aucune campagne d&apos;évaluation.
          </p>
        ) : (
          <div className="overflow-hidden rounded-md border border-[#E5E5E5] bg-white">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#E5E5E5] bg-[#FAFAFA]">
                  <th className="p-2 text-left font-medium text-[#404040]">Campagne</th>
                  <th className="p-2 text-left font-medium text-[#404040]">Mode</th>
                  <th className="p-2 text-center font-medium text-[#404040]">
                    Statut
                  </th>
                  <th className="p-2 text-right font-medium text-[#404040]">Cas</th>
                  <th className="p-2 text-right font-medium text-[#404040]">
                    Correctes
                  </th>
                  <th className="p-2 text-right font-medium text-[#404040]">Coût</th>
                  <th className="p-2 text-left font-medium text-[#404040]">Lancée le</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr
                    key={run.id}
                    className="border-b border-[#E5E5E5] hover:bg-[#FAFAFA]"
                  >
                    <td className="p-2 font-medium text-black">{run.name}</td>
                    <td className="p-2 text-black">
                      {MODE_LABELS[run.mode] ?? run.mode}
                    </td>
                    <td className="p-2 text-center">
                      <StatusBadge status={run.status} className="text-xs" />
                    </td>
                    <td className="p-2 text-right text-black">{run.total_cases}</td>
                    <td className="p-2 text-right text-black">
                      {run.correct_decisions}
                    </td>
                    <td className="p-2 text-right text-black">
                      {formatAmount(run.total_cost_usd, "USD")}
                    </td>
                    <td className="p-2 text-[#404040]">
                      {formatDateTime(run.started_at ?? run.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-black">
          Jeu de données annoté ({cases.length} cas)
        </h2>
        {loading ? (
          <LoadingState label="Chargement des cas annotés…" />
        ) : cases.length === 0 ? (
          <p className="rounded-md border border-[#E5E5E5] bg-white p-6 text-center text-sm text-[#404040]">
            Aucun cas annoté disponible.
          </p>
        ) : (
          <div className="overflow-hidden rounded-md border border-[#E5E5E5] bg-white">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#E5E5E5] bg-[#FAFAFA]">
                  <th className="p-2 text-left font-medium text-[#404040]">Cas</th>
                  <th className="p-2 text-left font-medium text-[#404040]">Titre</th>
                  <th className="p-2 text-left font-medium text-[#404040]">
                    Catégorie
                  </th>
                  <th className="p-2 text-left font-medium text-[#404040]">
                    Décision attendue
                  </th>
                  <th className="p-2 text-right font-medium text-[#404040]">
                    Montant attendu
                  </th>
                </tr>
              </thead>
              <tbody>
                {cases.map((testCase) => (
                  <tr
                    key={testCase.id}
                    className="border-b border-[#E5E5E5] hover:bg-[#FAFAFA]"
                  >
                    <td className="p-2 font-medium text-black">{testCase.case_key}</td>
                    <td className="p-2 text-black">{testCase.title}</td>
                    <td className="p-2 text-[#404040]">{testCase.category ?? "—"}</td>
                    <td className="p-2 text-black">
                      {MODE_LABELS[testCase.expected_decision] ??
                        testCase.expected_decision}
                    </td>
                    <td className="p-2 text-right text-black">
                      {formatAmount(testCase.expected_payable_amount)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <p className="flex items-center gap-2 text-xs text-[#404040]">
        <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
        Les campagnes sont exécutées par le backend sur le jeu de cas annotés.
      </p>
    </div>
  )
}

interface MetricRowProps {
  label: string
  rulesOnly: Numeric
  rulesPlusAgent: Numeric
  totalRulesOnly?: Numeric
  totalRulesPlusAgent?: Numeric
  format: (value: Numeric, total?: Numeric) => string
}

function MetricRow({
  label,
  rulesOnly,
  rulesPlusAgent,
  totalRulesOnly,
  totalRulesPlusAgent,
  format,
}: MetricRowProps) {
  return (
    <tr className="border-b border-[#E5E5E5]">
      <td className="p-2 text-[#404040]">{label}</td>
      <td className="p-2 text-right font-medium text-black">
        {format(rulesOnly, totalRulesOnly)}
      </td>
      <td className="p-2 text-right font-medium text-black">
        {format(rulesPlusAgent, totalRulesPlusAgent)}
      </td>
    </tr>
  )
}
