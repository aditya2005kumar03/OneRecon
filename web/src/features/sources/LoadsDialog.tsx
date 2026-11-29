import { useQuery } from "@tanstack/react-query";
import { StatusBadge } from "@/components/status";
import { Dialog } from "@/components/ui/dialog";
import { PageLoading } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatDate, formatDuration, formatNumber, plural } from "@/lib/format";
import type { Load, Source } from "@/lib/types";

export function LoadsDialog({ source, onClose }: { source: Source; onClose: () => void }) {
  const { data } = useQuery({ queryKey: ["loads", source.id], queryFn: () => api.get<Load[]>(`/api/sources/${source.id}/loads`) });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`${source.name} load history`} size="lg">
      {!data ? <PageLoading /> : (
        <Table>
          <THead><TR><TH>#</TH><TH>Origin</TH><TH className="text-right">Records</TH><TH className="text-right">Time</TH><TH>Status</TH><TH>Validation</TH><TH>By</TH><TH>Finished</TH></TR></THead>
          <TBody>
            {data.map((l) => (
              <TR key={l.load_no}>
                <TD className="num">{l.load_no}</TD><TD className="text-[13px]">{l.origin}</TD>
                <TD className="text-right num">{formatNumber(l.records)}</TD><TD className="text-right num">{formatDuration(l.duration_ms)}</TD>
                <TD><StatusBadge status={l.status} /></TD>
                <TD className="num">{l.validation ? `${plural(l.validation.errors, "error")}, ${plural(l.validation.warnings, "warning")}` : "–"}</TD>
                <TD>{l.user}</TD><TD className="whitespace-nowrap">{formatDate(l.finished_at)}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      )}
    </Dialog>
  );
}
