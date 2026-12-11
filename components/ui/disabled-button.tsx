import * as React from "react"

import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

/** Native disabled button with a visible reason for touch and keyboard users. */
export function DisabledButton({
  reason,
  showReason = true,
  className,
  reasonClassName,
  children,
  "aria-describedby": describedBy,
  ...props
}: Omit<React.ComponentProps<typeof Button>, "disabledReason" | "asChild"> & {
  /** Motivo del deshabilitado, en lenguaje humano (sin segundos crudos). */
  reason?: string
  /** Hide the visible reason only when the surrounding UI already explains it. */
  showReason?: boolean
  className?: string
  reasonClassName?: string
}) {
  const reasonId = React.useId()
  return (
    <span className={cn("inline-flex min-w-0 max-w-full flex-col items-start gap-1", className)}>
      <Button
        {...props}
        disabled={props.disabled || Boolean(reason)}
        disabledReason={showReason ? undefined : reason}
        aria-describedby={showReason && reason ? [describedBy, reasonId].filter(Boolean).join(" ") : describedBy}
      >
        {children}
      </Button>
      {showReason && reason ? (
        <span id={reasonId} className={cn("max-w-full break-words text-xs leading-5 text-gray-400", reasonClassName)}>
          {reason}
        </span>
      ) : null}
    </span>
  )
}
