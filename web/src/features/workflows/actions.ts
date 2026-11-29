import { useNavigate } from "react-router";
import { useAct } from "@/hooks/queries";
import { api } from "@/lib/api";
import type { Run } from "@/lib/types";

export function useRunWorkflow() {
  const act = useAct();
  const navigate = useNavigate();
  return async (id: number) => {
    const r = await act(() => api.post<Run>(`/api/workflows/${id}/runs`), (r) => `Run #${r.run_no} started`);
    if (r) navigate(`/runs/${r.id}`);
  };
}
