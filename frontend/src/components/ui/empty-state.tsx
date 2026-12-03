import type { ReactNode } from "react";

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="grid justify-items-center px-6 py-11 text-center">
      <div
        aria-hidden="true"
        className="grid size-11 place-items-center rounded-xl bg-accent text-accent-foreground [&>svg]:size-5"
      >
        {icon}
      </div>
      <p className="mt-4 font-semibold">{title}</p>
      <p className="mt-2 max-w-sm text-sm leading-6 text-muted-foreground">{description}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}
