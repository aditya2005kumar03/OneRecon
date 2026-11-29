import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { toast } from "sonner";
import { api, errorMessage } from "@/lib/api";
import type {
  AuditPage, Dashboard, FieldPanel, Integrations, Mapping, Rule, RunDetail, SourceDetail, User, Workflow, WorkflowDetail,
} from "@/lib/types";

const isActive = (s?: string) => s === "running" || s === "queued";

export const useDashboard = () =>
  useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.get<Dashboard>("/api/dashboard"),
    refetchInterval: (q) => ((q.state.data?.running ?? 0) > 0 ? 4000 : false),
  });

export const useWorkflows = () =>
  useQuery({
    queryKey: ["workflows"],
    queryFn: () => api.get<Workflow[]>("/api/workflows"),
    refetchInterval: (q) => (q.state.data?.some((w) => isActive(w.status) || isActive(w.last_run?.status)) ? 4000 : false),
  });

export const useWorkflow = (id: number) =>
  useQuery({
    queryKey: ["workflow", id],
    queryFn: () => api.get<WorkflowDetail>(`/api/workflows/${id}`),
    refetchInterval: (q) => (q.state.data?.sources.some((s) => s.status === "ingesting") ? 3000 : q.state.data && isActive(q.state.data.status) ? 4000 : false),
  });

export const useRun = (id: number) =>
  useQuery({
    queryKey: ["run", id],
    queryFn: () => api.get<RunDetail>(`/api/runs/${id}`),
    refetchInterval: (q) => (isActive(q.state.data?.status) ? 2500 : false),
  });

export const useSource = (id: number | null) =>
  useQuery({ queryKey: ["source", id], queryFn: () => api.get<SourceDetail>(`/api/sources/${id}`), enabled: id !== null });

export const useFields = (wid: number) =>
  useQuery({
    queryKey: ["fields", wid],
    queryFn: () => api.get<{ panels: FieldPanel[]; mapping: Mapping | null; thresholds: Record<string, number> }>(`/api/workflows/${wid}/fields`),
    staleTime: 60_000,
  });

export const useRules = () => useQuery({ queryKey: ["rules"], queryFn: () => api.get<Rule[]>("/api/rules") });
export const useUsers = () => useQuery({ queryKey: ["users"], queryFn: () => api.get<User[]>("/api/users") });
export const useIntegrations = () =>
  useQuery({ queryKey: ["integrations"], queryFn: () => api.get<Integrations>("/api/integrations"), staleTime: 300_000 });
export const useAudit = (qs: string) => useQuery({ queryKey: ["audit", qs], queryFn: () => api.get<AuditPage>(`/api/audit${qs}`), placeholderData: (p) => p });

/** Run an API action with toasts, then refresh every cached read. Returns undefined when it failed. */
export function useAct() {
  const qc = useQueryClient();
  return useCallback(
    async <T,>(fn: () => Promise<T>, ok?: string | ((r: T) => string)): Promise<T | undefined> => {
      try {
        const r = await fn();
        if (ok) toast.success(typeof ok === "function" ? ok(r) : ok);
        void qc.invalidateQueries();
        return r;
      } catch (e) {
        toast.error(errorMessage(e));
        return undefined;
      }
    },
    [qc],
  );
}
