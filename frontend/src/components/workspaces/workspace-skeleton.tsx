import { Skeleton } from "@/components/ui/skeleton";

export function WorkspaceSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading workspace"
      className="min-h-screen lg:grid lg:grid-cols-[15.25rem_minmax(0,1fr)]"
    >
      <div className="hidden border-r bg-card p-5 lg:block">
        <Skeleton className="h-8 w-32" />
        <Skeleton className="mt-5 h-12 w-full" />
        <div className="mt-7 grid gap-4">
          {["w-25", "w-32", "w-20", "w-24", "w-35"].map((width) => (
            <Skeleton className={`h-5 ${width}`} key={width} />
          ))}
        </div>
      </div>
      <div>
        <div className="flex h-16 items-center justify-between gap-4 border-b px-5 sm:px-8">
          <Skeleton className="h-5 w-32" />
          <Skeleton className="h-8 w-28" />
        </div>
        <div className="grid gap-5 px-5 py-8 sm:px-8">
          <Skeleton className="h-8 max-w-55" />
          <Skeleton className="h-44 w-full" />
          <div className="grid gap-4 sm:grid-cols-3">
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-24 w-full" />
          </div>
        </div>
      </div>
    </div>
  );
}
