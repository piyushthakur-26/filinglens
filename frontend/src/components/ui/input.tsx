import * as React from "react";

import { cn } from "@/lib/utils";

export function Input({ className, ...props }: React.ComponentProps<"input">) {
  return (
    <input
      className={cn(
        "border-input placeholder:text-muted-foreground focus-visible:outline-ring flex h-9 w-full rounded-lg border bg-transparent px-3 text-sm focus-visible:outline-2 disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}
