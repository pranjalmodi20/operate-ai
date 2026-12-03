"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ComponentProps } from "react";

import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export const Dialog = DialogPrimitive.Root;
export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;
export const DialogTitle = DialogPrimitive.Title;
export const DialogDescription = DialogPrimitive.Description;

export function DialogContent({
  className,
  children,
  drawer = false,
  ...props
}: ComponentProps<typeof DialogPrimitive.Content> & { drawer?: boolean }) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-[#221b32]/35 motion-safe:animate-in motion-safe:fade-in-0" />
      <DialogPrimitive.Content
        className={cn(
          "fixed z-50 overflow-y-auto border bg-card text-foreground shadow-xl outline-none motion-safe:animate-in motion-safe:fade-in-0",
          drawer
            ? "inset-y-0 left-0 w-[min(85vw,19rem)] motion-safe:slide-in-from-left-4"
            : "top-[max(1rem,12vh)] left-1/2 max-h-[min(74dvh,38rem)] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 rounded-2xl motion-safe:zoom-in-95",
          className,
        )}
        {...props}
      >
        {children}
        <DialogPrimitive.Close
          aria-label="Close"
          className={cn(
            buttonVariants({ variant: "ghost", size: "icon" }),
            "absolute top-2 right-2",
          )}
        >
          <X aria-hidden="true" />
        </DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}
