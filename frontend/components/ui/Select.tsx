import { SelectHTMLAttributes, forwardRef } from "react";
import { cn } from "@/lib/utils";

export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(
  ({ className, children, ...props }, ref) => (
    <select
      ref={ref}
      className={cn(
        "rounded-md border border-ink-600 bg-ink-900/80 px-2 py-1.5 text-sm text-neutral-100 transition-colors",
        "focus:border-accent-400 focus:outline-none focus:ring-2 focus:ring-accent-400/20",
        className
      )}
      {...props}
    >
      {children}
    </select>
  )
);
Select.displayName = "Select";
