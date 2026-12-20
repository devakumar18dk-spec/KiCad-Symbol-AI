import { ButtonHTMLAttributes, forwardRef } from "react";
import { cn } from "@/lib/utils";

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "sm" | "md";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
}

const variantClasses: Record<Variant, string> = {
  primary:
    "bg-gradient-to-b from-accent-400 to-accent-500 text-on-accent shadow-accent hover:shadow-accent-lg hover:from-accent-300 hover:to-accent-400 disabled:from-accent-500/40 disabled:to-accent-500/40 disabled:shadow-none",
  secondary: "bg-ink-700/80 text-neutral-100 hover:bg-ink-600 border border-ink-600",
  ghost: "bg-transparent text-neutral-300 hover:bg-ink-800 border border-transparent hover:border-ink-700",
  danger: "bg-transparent text-confidence-low border border-confidence-low/50 hover:bg-confidence-low/10",
};

const sizeClasses: Record<Size, string> = {
  sm: "px-2.5 py-1.5 text-[13px]",
  md: "px-4 py-2.5 text-sm",
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "primary", size = "md", ...props }, ref) => {
    return (
      <button
        ref={ref}
        className={cn(
          "inline-flex items-center justify-center gap-2 rounded-md font-semibold tracking-wide transition-all duration-150",
          "active:scale-[0.97]",
          "disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100",
          variantClasses[variant],
          sizeClasses[size],
          className
        )}
        {...props}
      />
    );
  }
);
Button.displayName = "Button";
