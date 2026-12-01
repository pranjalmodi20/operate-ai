import type { ComponentProps, ReactNode } from "react";

import { Button } from "@/components/ui/button";

export function Field({ label, ...props }: ComponentProps<"input"> & { label: string }) {
  return (
    <label className="grid gap-2 text-sm font-medium">
      {label}
      <input
        className="w-full min-w-0 rounded-md border bg-background px-3 py-2.5 text-base text-foreground outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring"
        {...props}
      />
    </label>
  );
}

export function Submit({ pending, children }: { pending: boolean; children: ReactNode }) {
  return (
    <Button
      type="submit"
      disabled={pending}
      className="min-h-11 w-full border-transparent bg-primary text-primary-foreground hover:bg-primary/85"
    >
      {pending ? "Please wait…" : children}
    </Button>
  );
}

export function Feedback({ message, error = false }: { message: string; error?: boolean }) {
  return (
    <p
      className={error ? "text-sm text-red-300" : "text-sm text-primary"}
      role={error ? "alert" : "status"}
    >
      {message}
    </p>
  );
}
