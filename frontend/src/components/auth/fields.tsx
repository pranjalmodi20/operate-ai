import type { ComponentProps, ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export function Field({ label, ...props }: ComponentProps<"input"> & { label: string }) {
  return (
    <label className="grid gap-2 text-sm font-medium">
      {label}
      <Input {...props} />
    </label>
  );
}

export function Submit({ pending, children }: { pending: boolean; children: ReactNode }) {
  return (
    <Button type="submit" disabled={pending} variant="primary" className="min-h-11 w-full">
      {pending ? "Please wait…" : children}
    </Button>
  );
}

export function Feedback({ message, error = false }: { message: string; error?: boolean }) {
  return (
    <p
      className={error ? "text-sm text-destructive" : "text-sm text-positive"}
      role={error ? "alert" : "status"}
    >
      {message}
    </p>
  );
}
