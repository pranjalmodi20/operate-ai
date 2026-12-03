import {
  ArrowRight,
  Check,
  ChevronDown,
  LayoutGrid,
  Search,
  Settings2,
  ShieldCheck,
  UsersRound,
} from "lucide-react";
import Link from "next/link";

import { Brand } from "@/components/ui/brand";
import { buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

const features = [
  {
    icon: LayoutGrid,
    title: "Workspaces with clear boundaries",
    description:
      "Give each team its own workspace and switch between the organizations you belong to.",
  },
  {
    icon: UsersRound,
    title: "A team directory you can use",
    description:
      "Invite teammates and find the right people by checking their skills and weekly availability.",
  },
  {
    icon: ShieldCheck,
    title: "Access by role",
    description: "Let owners, managers, and members work with the permissions each role needs.",
  },
];

function WorkspacePreview() {
  return (
    <figure className="relative isolate flex min-h-[18rem] items-center justify-center overflow-hidden rounded-3xl border border-[#e5d9f8] bg-[#eee5fa] px-4 py-7 sm:min-h-[23rem] sm:px-8 lg:min-h-[28rem]">
      <div aria-hidden="true" className="dot-grid absolute inset-0 -z-10 opacity-80" />
      <div
        aria-hidden="true"
        className="absolute -top-24 -right-24 -z-10 size-72 rounded-full bg-[#cbb3f6]/65 blur-3xl"
      />
      <div
        aria-hidden="true"
        className="absolute -bottom-24 -left-24 -z-10 size-64 rounded-full bg-white/80 blur-3xl"
      />
      <div className="w-full max-w-lg">
        <figcaption className="mb-3 text-xs font-semibold text-accent-foreground">
          Interface preview
        </figcaption>
        <div
          aria-hidden="true"
          className="overflow-hidden rounded-2xl border border-[#e1d7ee] bg-card text-[10px] shadow-[0_18px_65px_#47277626] sm:text-xs"
        >
          <div className="flex h-11 items-center justify-between gap-2 border-b px-3 sm:px-4">
            <div className="flex min-w-0 items-center gap-1.5 font-semibold">
              <span className="grid size-5 place-items-center rounded bg-primary text-[9px] text-white">
                S
              </span>
              <span className="truncate">Studio workspace</span>
              <ChevronDown className="size-3 shrink-0 text-muted-foreground" />
            </div>
            <Search className="size-3.5 shrink-0 text-muted-foreground" />
          </div>
          <div className="grid grid-cols-[28%_minmax(0,1fr)]">
            <div className="min-w-0 space-y-1 border-r bg-[#fbf9fc] px-1.5 py-3 sm:px-2.5">
              <div className="flex items-center gap-1.5 rounded-md bg-accent px-1.5 py-2 font-medium text-accent-foreground">
                <LayoutGrid className="size-3 shrink-0" />
                <span className="truncate">Overview</span>
              </div>
              <div className="flex items-center gap-1.5 px-1.5 py-2 text-muted-foreground">
                <UsersRound className="size-3 shrink-0" />
                <span>Team</span>
              </div>
              <div className="flex items-center gap-1.5 px-1.5 py-2 text-muted-foreground">
                <Settings2 className="size-3 shrink-0" />
                <span className="truncate">Settings</span>
              </div>
            </div>
            <div className="min-w-0 p-3.5 sm:p-5">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <p className="text-base font-semibold tracking-tight sm:text-xl">Overview</p>
                <span className="rounded-md bg-primary px-2 py-1 text-[9px] font-medium text-white">
                  Invite teammate
                </span>
              </div>
              <div className="mt-3 rounded-lg border bg-[#faf7ff] p-3">
                <p className="font-semibold">Team directory</p>
                <p className="mt-1 text-muted-foreground">Find people, skills, and availability.</p>
              </div>
              <div className="mt-2.5 flex items-center gap-2 rounded-lg border p-2.5">
                <span className="grid size-6 shrink-0 place-items-center rounded-full bg-accent text-accent-foreground">
                  <Check className="size-3.5" />
                </span>
                <span className="font-medium">Workspace settings</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </figure>
  );
}

export default function Home() {
  return (
    <>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-card focus:p-3"
      >
        Skip to content
      </a>
      <header className="border-b bg-background">
        <div className="mx-auto flex min-h-17 max-w-[84rem] items-center justify-between gap-3 px-5 sm:px-8 lg:px-12">
          <Brand className="text-lg" />
          <nav aria-label="Main navigation" className="flex items-center gap-2 sm:gap-4">
            <Link
              href="#features"
              className="hidden rounded-md px-2 py-2 text-sm font-medium text-muted-foreground hover:text-foreground sm:inline"
            >
              Features
            </Link>
            <Link href="/login" className={buttonVariants({ variant: "ghost", size: "small" })}>
              Sign in
            </Link>
            <Link
              href="/signup"
              className={buttonVariants({
                variant: "primary",
                size: "small",
                className: "hidden sm:inline-flex",
              })}
            >
              Get started <ArrowRight aria-hidden="true" />
            </Link>
          </nav>
        </div>
      </header>

      <main id="main-content">
        <section className="mx-auto grid max-w-[84rem] items-center gap-9 px-5 pt-13 pb-16 sm:px-8 sm:pt-20 lg:grid-cols-[minmax(0,0.92fr)_minmax(0,1fr)] lg:gap-12 lg:px-12 lg:pt-24 lg:pb-24">
          <div>
            <h1 className="max-w-xl text-[clamp(2.9rem,7vw,5.25rem)] leading-[0.98] font-semibold tracking-[-0.075em]">
              A shared workspace <span className="text-primary">for your team.</span>
            </h1>
            <p className="mt-6 max-w-md text-base leading-7 text-muted-foreground sm:text-lg">
              Bring your team together, find the skills you need, and manage workspace access in one
              place.
            </p>
            <div className="mt-7 flex flex-wrap gap-2.5 sm:gap-3">
              <Link
                href="/signup"
                className={buttonVariants({ variant: "primary", size: "large" })}
              >
                Create a workspace <ArrowRight aria-hidden="true" />
              </Link>
              <Link href="#features" className={buttonVariants({ size: "large" })}>
                Explore features
              </Link>
            </div>
          </div>
          <WorkspacePreview />
        </section>

        <section
          id="features"
          aria-labelledby="features-title"
          className="scroll-mt-6 border-y bg-[#fdfcfb]"
        >
          <div className="mx-auto max-w-[84rem] px-5 py-14 sm:px-8 sm:py-18 lg:px-12">
            <h2
              id="features-title"
              className="text-3xl font-semibold tracking-[-0.055em] sm:text-4xl"
            >
              What you can do today
            </h2>
            <div className="mt-7 grid gap-4 md:grid-cols-3">
              {features.map(({ icon: Icon, title, description }) => (
                <Card key={title} className="p-6">
                  <div className="grid size-10 place-items-center rounded-xl bg-accent text-accent-foreground">
                    <Icon aria-hidden="true" className="size-5" />
                  </div>
                  <h3 className="mt-5 font-semibold tracking-tight">{title}</h3>
                  <p className="mt-2 text-sm leading-6 text-muted-foreground">{description}</p>
                </Card>
              ))}
            </div>
          </div>
        </section>
      </main>

      <footer className="mx-auto flex max-w-[84rem] flex-wrap items-center justify-between gap-4 px-5 py-7 sm:px-8 lg:px-12">
        <Brand />
        <div className="flex flex-wrap gap-5 text-sm font-medium text-muted-foreground">
          <Link href="/workspaces" className="rounded-md hover:text-foreground">
            Workspaces
          </Link>
          <Link href="/connectivity" className="rounded-md hover:text-foreground">
            Connectivity
          </Link>
        </div>
      </footer>
    </>
  );
}
