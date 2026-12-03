import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export function Table({ className, ...props }: ComponentProps<"table">) {
  return (
    <div className="overflow-x-auto">
      <table
        data-slot="table"
        className={cn(
          "w-full text-left text-sm [&_tbody_tr]:border-t [&_th]:bg-secondary/55 [&_th]:font-medium [&_th]:text-muted-foreground [&_td]:px-5 [&_td]:py-3.5 [&_th]:px-5 [&_th]:py-2.5",
          className,
        )}
        {...props}
      />
    </div>
  );
}
