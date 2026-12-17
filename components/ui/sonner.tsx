"use client"

import { Toaster as Sonner, ToasterProps } from "sonner"

// El shell pasa su apariencia explícita; sin selección, se conserva oscuro.
// No depender de la preferencia del SO ni de un provider adicional.
const Toaster = ({ theme = 'dark', ...props }: ToasterProps) => {
  return (
    <Sonner
      theme={theme}
      position="top-center"
      className="toaster group"
      style={
        {
          "--normal-bg": "var(--popover)",
          "--normal-text": "var(--popover-foreground)",
          "--normal-border": "var(--border)",
        } as React.CSSProperties
      }
      {...props}
    />
  )
}

export { Toaster }
