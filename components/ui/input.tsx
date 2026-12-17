import * as React from "react"

import { cn } from "@/lib/utils"

function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "file:text-foreground placeholder:text-muted-foreground selection:bg-primary selection:text-primary-foreground dark:bg-surface-1/90 border-border-strong h-10 w-full min-w-0 rounded-lg border bg-transparent px-3.5 py-2 text-base transition-colors duration-150 outline-none hover:border-muted-foreground file:inline-flex file:h-7 file:border-0 file:bg-transparent file:text-sm file:font-medium disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50 md:text-sm",
        // Anillo al 100%: al 50% daba ~2:1 sobre superficie, por debajo del 3:1
        // de WCAG 2.2 SC 2.4.11. El borde sube a gray-600 como segunda pista.
        "focus-visible:border-ring focus-visible:bg-surface-2/80 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-0",
        "aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 aria-invalid:border-destructive",
        className
      )}
      {...props}
    />
  )
}

export { Input }
