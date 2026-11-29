import { Upload } from "lucide-react";
import { useRef, type ReactNode } from "react";
import { Button, type ButtonProps } from "@/components/ui/button";

/** A button that opens the file chooser; the chosen file is handed to onFile and the input is reset. */
export function FilePicker({ accept, onFile, children, ...btn }: { accept: string; onFile: (f: File) => void; children: ReactNode } & Omit<ButtonProps, "onClick">) {
  const ref = useRef<HTMLInputElement>(null);
  return (
    <>
      <Button {...btn} onClick={() => ref.current?.click()}><Upload />{children}</Button>
      <input ref={ref} type="file" accept={accept} className="hidden" tabIndex={-1} aria-hidden
        onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; }} />
    </>
  );
}
