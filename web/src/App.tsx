import { lazy, Suspense } from "react";
import { Route, Routes } from "react-router";
import { AppShell } from "@/components/layout/AppShell";
import { EmptyState } from "@/components/page";
import { PageLoading } from "@/components/ui/spinner";
import { RequireAuth } from "@/features/auth/AuthProvider";
import { LoginPage } from "@/features/auth/LoginPage";

const DashboardPage = lazy(() => import("@/features/dashboard/DashboardPage"));
const WorkflowPage = lazy(() => import("@/features/workflows/WorkflowPage"));
const LineagePage = lazy(() => import("@/features/lineage/LineagePage"));
const RunPage = lazy(() => import("@/features/runs/RunPage"));
const WorkbenchPage = lazy(() => import("@/features/breaks/WorkbenchPage"));
const CopilotPage = lazy(() => import("@/features/copilot/CopilotPage"));
const RulesPage = lazy(() => import("@/features/rules/RulesPage"));
const AuditPage = lazy(() => import("@/features/audit/AuditPage"));
const UsersPage = lazy(() => import("@/features/users/UsersPage"));

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route path="/" element={<Lazy><DashboardPage /></Lazy>} />
        <Route path="/workflows/:id/lineage" element={<Lazy><LineagePage /></Lazy>} />
        <Route path="/workflows/:id/:step?" element={<Lazy><WorkflowPage /></Lazy>} />
        <Route path="/runs/:id" element={<Lazy><RunPage /></Lazy>} />
        <Route path="/breaks" element={<Lazy><WorkbenchPage /></Lazy>} />
        <Route path="/copilot" element={<Lazy><CopilotPage /></Lazy>} />
        <Route path="/rules" element={<Lazy><RulesPage /></Lazy>} />
        <Route path="/audit" element={<Lazy><AuditPage /></Lazy>} />
        <Route path="/users" element={<Lazy><UsersPage /></Lazy>} />
        <Route path="*" element={<EmptyState title="This page doesn't exist" body="Check the address, or go back to the dashboard." />} />
      </Route>
    </Routes>
  );
}

function Lazy({ children }: { children: React.ReactNode }) {
  return <Suspense fallback={<PageLoading />}>{children}</Suspense>;
}
