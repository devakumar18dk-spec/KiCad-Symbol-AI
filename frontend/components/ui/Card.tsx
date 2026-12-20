import { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  bracketed?: boolean;
}

export function Card({ className, bracketed = false, children, ...props }: CardProps) {
  return (
    <div className={cn("panel p-5", bracketed && "panel-bracketed", className)} {...props}>
      {bracketed && (
        <>
          <span className="corner-tl" />
          <span className="corner-tr" />
          <span className="corner-bl" />
          <span className="corner-br" />
        </>
      )}
      {children}
    </div>
  );
}

interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: "neutral" | "high" | "medium" | "low" | "accent";
}

const toneClasses: Record<NonNullable<BadgeProps["tone"]>, string> = {
  neutral: "bg-ink-700 text-neutral-300",
  high: "bg-confidence-high/15 text-confidence-high ring-1 ring-inset ring-confidence-high/25",
  medium: "bg-confidence-medium/15 text-confidence-medium ring-1 ring-inset ring-confidence-medium/25",
  low: "bg-confidence-low/15 text-confidence-low ring-1 ring-inset ring-confidence-low/25",
  accent: "bg-accent-500/15 text-accent-400 ring-1 ring-inset ring-accent-500/25",
};

export function Badge({ className, tone = "neutral", ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-sm px-1.5 py-0.5 font-mono text-[11px]",
        toneClasses[tone],
        className
      )}
      {...props}
    />
  );
}
