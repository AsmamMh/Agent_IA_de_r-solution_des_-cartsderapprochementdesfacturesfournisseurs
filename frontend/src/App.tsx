import { Route, Routes, useLocation } from "react-router-dom"
import { Header } from "@/components/Header"
import { Sidebar } from "@/components/Sidebar"
import { AuditPage } from "@/pages/AuditPage"
import { DashboardPage } from "@/pages/DashboardPage"
import { DecisionsPage } from "@/pages/DecisionsPage"
import { EvaluationPage } from "@/pages/EvaluationPage"
import { ReconciliationDetailPage } from "@/pages/ReconciliationDetailPage"
import { WorkspacesPage } from "@/pages/WorkspacesPage"

const TITLES: { match: string; title: string }[] = [
  { match: "/workspaces", title: "Workspaces" },
  { match: "/reconciliations", title: "Détail du rapprochement" },
  { match: "/decisions", title: "Décisions à valider" },
  { match: "/audit", title: "Piste d'audit" },
  { match: "/evaluation", title: "Évaluation" },
]

function usePageTitle(): string {
  const { pathname } = useLocation()
  const entry = TITLES.find((item) => pathname.startsWith(item.match))
  return entry ? entry.title : "Dashboard"
}

export default function App() {
  const title = usePageTitle()

  return (
    <div className="flex min-h-screen bg-white">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Header title={title} />
        <main className="flex-1 overflow-y-auto p-6">
          <Routes>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/workspaces" element={<WorkspacesPage />} />
            <Route
              path="/reconciliations/:id"
              element={<ReconciliationDetailPage />}
            />
            <Route path="/decisions" element={<DecisionsPage />} />
            <Route path="/audit" element={<AuditPage />} />
            <Route path="/evaluation" element={<EvaluationPage />} />
            <Route
              path="*"
              element={
                <p className="rounded-md border border-[#E5E5E5] bg-white p-6 text-center text-sm text-[#404040]">
                  Page introuvable.
                </p>
              }
            />
          </Routes>
        </main>
      </div>
    </div>
  )
}
