import * as React from "react"
import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils"

// Móvil (<640 px): todas las tallas llegan a 44 px de área táctil (WCAG 2.5.5).
// Medido a 375 px el 2026-10-27: default 40 px, sm 36 px e icon 40 px en
// cada página (avatar de la cabecera, Guardar, Reintentar, Evaluar ahora).
// En escritorio no cambia nada.
const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap max-sm:whitespace-normal max-sm:text-center rounded-lg text-sm font-semibold transition-[color,background-color,border-color,box-shadow,opacity,transform] duration-150 active:scale-[0.99] disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg:not([class*='size-'])]:size-4 shrink-0 [&_svg]:shrink-0 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-primary/90 shadow-sm",
        destructive:
          "bg-destructive text-destructive-foreground hover:bg-destructive/90 shadow-sm",
        outline:
          "border border-border-strong bg-surface-1/80 text-ink-emphasis hover:border-muted-foreground hover:bg-surface-2 hover:text-ink-maximum",
        secondary:
          "bg-secondary text-secondary-foreground hover:bg-secondary/80",
        ghost:
          "hover:bg-surface-2/70 hover:text-ink-heading",
        link: "text-primary underline underline-offset-4 hover:text-accent-ink",
      },
      size: {
        default: "h-11 px-5 py-2 has-[>svg]:px-4 max-sm:min-h-11",
        sm: "h-10 rounded-lg gap-1.5 px-3.5 has-[>svg]:px-3 text-sm max-sm:min-h-11",
        lg: "h-11 rounded-lg px-6 has-[>svg]:px-4 text-base",
        icon: "size-10 max-sm:min-h-11 max-sm:min-w-11",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

type ButtonMode =
  | { asChild: true; disabledReason?: never }
  | { asChild?: false; disabledReason?: string }

function Button({
  className,
  variant,
  size,
  asChild = false,
  disabledReason,
  children,
  ...props
}: React.ComponentProps<"button"> & VariantProps<typeof buttonVariants> & ButtonMode) {
  const reasonId = React.useId()
  const classes = cn(
    buttonVariants({ variant, size }),
    !asChild && disabledReason && "disabled:pointer-events-auto disabled:cursor-not-allowed",
    className,
  )

  // Radix Slot requires one child. A disabled reason is a native-button
  // feature: it cannot disable navigation on an anchor.
  if (asChild) {
    return (
      <Slot data-slot="button" className={classes} {...props}>
        {children}
      </Slot>
    )
  }

  return (
    <button
      data-slot="button"
      className={classes}
      {...props}
      disabled={props.disabled || Boolean(disabledReason)}
      title={disabledReason ?? props.title}
      aria-describedby={
        disabledReason
          ? [props["aria-describedby"], reasonId].filter(Boolean).join(" ")
          : props["aria-describedby"]
      }
    >
      {children}
      {disabledReason ? (
        <span id={reasonId} hidden>{disabledReason}</span>
      ) : null}
    </button>
  )
}

export { Button, buttonVariants }
