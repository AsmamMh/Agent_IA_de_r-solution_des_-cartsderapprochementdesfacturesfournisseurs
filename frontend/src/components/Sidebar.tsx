import { NavLink } from "react-router-dom"
import {
  Home,
  FolderOpen,
  ListChecks,
  ScrollText,
  FlaskConical,
} from "lucide-react"
import { cn } from "@/lib/utils"

const navigation = [
  { name: "Dashboard", href: "/", icon: Home, end: true },
  { name: "Workspaces", href: "/workspaces", icon: FolderOpen, end: false },
  { name: "Décisions", href: "/decisions", icon: ListChecks, end: false },
  { name: "Piste d'audit", href: "/audit", icon: ScrollText, end: false },
  { name: "Évaluation", href: "/evaluation", icon: FlaskConical, end: false },
]

export function Sidebar() {
  return (
    <div className="flex h-screen w-64 shrink-0 flex-col border-r border-[#E5E5E5] bg-black">
      <div className="flex h-16 items-center border-b border-white/10 px-6">
        <h1 className="text-lg font-semibold tracking-tight text-sidebar-foreground">
          InvoiceFlow
        </h1>
      </div>
      <nav className="flex-1 space-y-0.5 px-3 py-4">
        {navigation.map((item) => (
          <NavLink
            key={item.name}
            to={item.href}
            end={item.end}
            className={({ isActive }) =>
              cn(
                "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                isActive
                  ? "bg-white text-black"
                  : "text-white/80 hover:bg-white/10 hover:text-white"
              )
            }
          >
            <item.icon className="h-4 w-4" aria-hidden="true" />
            {item.name}
          </NavLink>
        ))}
      </nav>
    </div>
  )
}
