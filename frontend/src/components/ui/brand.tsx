import { Aperture } from "lucide-react";
import Link from "next/link";

import { cn } from "@/lib/utils";

export function Brand({ href = "/", className }: { href?: string; className?: string }) {
  return (
    <Link
      href={href}
      className={cn(
        "inline-flex w-fit items-center gap-2.5 rounded-lg font-semibold tracking-[-0.045em]",
        className,
      )}
    >
      <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-primary text-white shadow-sm">
        <Aperture className="size-[19px]" aria-hidden="true" />
      </span>
      <span>Operate AI</span>
    </Link>
  );
}
