import { useId, type ReactElement, type ReactNode, cloneElement } from "react";
import { cn } from "@/lib/cn";

/** Label + control + optional hint/error. Wires htmlFor/aria-describedby onto the child control. */
export function Field({ label, hint, error, children, className }: {
  label: ReactNode; hint?: ReactNode; error?: ReactNode; children: ReactElement<Record<string, unknown>>; className?: string;
}) {
  const id = useId();
  const hintId = hint || error ? `${id}-hint` : undefined;
  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      <label htmlFor={id} className="text-[13px] font-medium text-fg">{label}</label>
      {cloneElement(children, { id, "aria-describedby": hintId, "aria-invalid": error ? true : undefined })}
      {(hint || error) && <p id={hintId} role={error ? "alert" : undefined} className={cn("text-xs", error ? "text-crimson" : "text-muted")}>{error || hint}</p>}
    </div>
  );
}

export function CheckField({ label, hint, children }: { label: ReactNode; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="flex cursor-pointer items-start gap-2 text-sm">
      <span className="mt-0.5">{children}</span>
      <span>
        <span className="font-medium">{label}</span>
        {hint && <span className="block text-xs text-muted">{hint}</span>}
      </span>
    </label>
  );
}
