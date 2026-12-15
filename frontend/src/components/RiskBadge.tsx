import type { ReactNode } from "react";
import { OctagonAlert, ShieldAlert } from "lucide-react";
import type { RiskLevel } from "@/lib/types";
import { cn } from "@/lib/utils";

/** 文案与配色冻结（设计文档 §3.4.5） */
const MAP: Record<
  RiskLevel,
  { label: string; className: string; icon?: ReactNode }
> = {
  low: {
    label: "低风险",
    className: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  },
  medium: {
    label: "中风险",
    className: "bg-amber-50 text-amber-800 ring-amber-200",
  },
  high: {
    label: "高风险 · 需审批",
    className: "bg-orange-50 text-orange-800 ring-orange-200",
    icon: <ShieldAlert className="h-3 w-3" aria-hidden="true" />,
  },
  critical: {
    label: "危急 · 已拦截",
    className: "bg-rose-50 text-rose-800 ring-rose-200",
    icon: <OctagonAlert className="h-3 w-3" aria-hidden="true" />,
  },
};

export function RiskBadge({ level }: { level?: RiskLevel }) {
  if (!level) return null;
  const item = MAP[level];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset",
        item.className
      )}
    >
      <span className="h-1.5 w-1.5 rounded-full bg-current opacity-70" aria-hidden="true" />
      {item.icon}
      {item.label}
    </span>
  );
}
