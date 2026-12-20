import { InputHTMLAttributes, forwardRef } from "react";
import { cn } from "@/lib/utils";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <input
      ref={ref}
      className={cn(
        "w-full rounded-md border border-ink-600 bg-ink-900/80 px-3 py-2.5 text-sm text-neutral-100 transition-colors",
        "placeholder:text-neutral-500",
        "focus:border-accent-400 focus:outline-none focus:ring-2 focus:ring-accent-400/20",
        className
      )}
      {...props}
    />
  )
);
Input.displayName = "Input";
