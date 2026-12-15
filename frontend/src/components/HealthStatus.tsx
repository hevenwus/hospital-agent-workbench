"use client";

import { Activity, RefreshCw } from "lucide-react";
import type { HealthResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

export function HealthStatus({
  health,
  error,
  loading,
  onRetry,
}: {
  health: HealthResponse | null;
  error: string | null;
  loading: boolean;
  onRetry: () => void;
}) {
  const online = Boolean(health) && !error;
  const title = error || (health ? `环境：${health.env}` : "");

  if (loading && !health && !error) {
    return (
      <div
        className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600 ring-1 ring-slate-200"
        role="status"
        aria-live="polite"
      >
        <span className="h-1.5 w-6 animate-pulse rounded-full bg-slate-300" aria-hidden="true" />
        正在连接后端…
      </div>
    );
  }

  if (!online) {
    return (
      <button
        type="button"
        onClick={onRetry}
        title={title}
        aria-label="重新连接后端"
        className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600 ring-1 ring-slate-200 transition hover:bg-slate-200 focus-visible:ring-2 focus-visible:ring-hospital-300 focus-visible:ring-offset-2"
      >
        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
        <span className="hidden lg:inline">后端离线 · 点击重试</span>
        <span className="lg:hidden">离线</span>
      </button>
    );
  }

  return (
    <div
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 ring-1 ring-emerald-200"
      )}
      title={title}
      role="status"
      aria-live="polite"
    >
      <Activity className="h-3.5 w-3.5" aria-hidden="true" />
      <span className="hidden lg:inline">
        后端在线 · v{health?.version}
        {health?.tracing_enabled ? " · LangSmith" : ""}
      </span>
      <span className="lg:hidden">在线</span>
    </div>
  );
}
