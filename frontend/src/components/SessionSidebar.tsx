"use client";

import { MessageSquarePlus, MessagesSquare, RotateCw } from "lucide-react";
import type { SessionSummary } from "@/lib/types";
import { cn, formatDayTime } from "@/lib/utils";

const CAPABILITIES = ["分诊", "预约", "保险", "药品"];

export function SessionSidebar({
  sessions,
  activeId,
  onSelect,
  onNew,
  loading = false,
  error = null,
  onRetry,
  id = "session-sidebar",
}: {
  sessions: SessionSummary[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  id?: string;
}) {
  return (
    <aside
      id={id}
      className="flex h-full w-full flex-col bg-white"
      aria-label="会话栏"
    >
      <div className="flex h-12 shrink-0 items-center justify-between border-b border-slate-100 px-4">
        <div className="flex items-center gap-2 text-[13px] font-semibold text-slate-800">
          <MessagesSquare className="h-4 w-4 text-hospital-600" aria-hidden="true" />
          会话
        </div>
        <button
          type="button"
          onClick={onNew}
          className="inline-flex h-8 items-center gap-1 rounded-lg bg-hospital-600 px-2.5 text-xs font-medium text-white transition hover:bg-hospital-700 focus-visible:ring-2 focus-visible:ring-hospital-300 focus-visible:ring-offset-2"
        >
          <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" />＋ 新会话
        </button>
      </div>

      <nav aria-label="会话列表" className="chat-scroll min-h-0 flex-1 overflow-y-auto p-2">
        {loading && sessions.length === 0 && (
          <div className="space-y-1" aria-hidden="true">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-11 animate-pulse rounded-xl bg-slate-100" />
            ))}
          </div>
        )}

        {!loading && error && (
          <div className="rounded-xl border border-dashed border-slate-200 px-3 py-4 text-center">
            <p className="text-xs text-slate-600">会话列表加载失败</p>
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                className="mt-1 inline-flex items-center gap-1 text-xs text-hospital-700 underline underline-offset-2"
              >
                <RotateCw className="h-3 w-3" aria-hidden="true" />
                重试
              </button>
            )}
          </div>
        )}

        {!loading && !error && sessions.length === 0 && (
          <p className="rounded-xl border border-dashed border-slate-200 px-3 py-6 text-center text-xs leading-5 text-slate-500">
            还没有会话。在右侧输入症状或点一个示例开始。
          </p>
        )}

        <ul className="space-y-1">
          {sessions.map((s) => {
            const active = activeId === s.id;
            return (
              <li key={s.id}>
                <button
                  type="button"
                  onClick={() => onSelect(s.id)}
                  aria-current={active ? "true" : undefined}
                  className={cn(
                    "relative w-full rounded-xl px-3 py-2.5 text-left transition focus-visible:ring-2 focus-visible:ring-hospital-300 focus-visible:ring-offset-2",
                    active
                      ? "bg-hospital-50 ring-1 ring-hospital-100"
                      : "hover:bg-slate-50"
                  )}
                >
                  {active && (
                    <span
                      className="absolute bottom-2 left-0 top-2 w-[3px] rounded-full bg-hospital-500"
                      aria-hidden="true"
                    />
                  )}
                  <div
                    className={cn(
                      "truncate text-sm font-medium",
                      active ? "text-hospital-900" : "text-slate-800"
                    )}
                  >
                    {s.title}
                  </div>
                  <div className="mt-0.5 text-[11px] text-slate-500">
                    {formatDayTime(s.updated_at)}
                    {typeof s.message_count === "number" && s.message_count > 0
                      ? ` · ${s.message_count} 条`
                      : ""}
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="shrink-0 border-t border-slate-100 px-4 py-3">
        <div className="flex flex-wrap gap-1">
          {CAPABILITIES.map((c) => (
            <span
              key={c}
              className="rounded-full bg-hospital-50 px-1.5 py-0.5 text-[11px] text-hospital-800 ring-1 ring-inset ring-hospital-100"
            >
              {c}
            </span>
          ))}
        </div>
        <p className="mt-2 text-xs leading-5 text-slate-500">
          高风险内容将由执业医师审批后显示。
        </p>
        <p className="mt-1 text-[11px] leading-4 text-slate-500">
          仅供参考，不构成诊疗建议。
        </p>
      </div>
    </aside>
  );
}
