"use client";

import { Check, X } from "lucide-react";
import type { ChatMessage, HitlStatus } from "@/lib/types";
import { cn, formatTime, toolSummary } from "@/lib/utils";
import { AgentPath } from "./AgentPath";
import { RiskBadge } from "./RiskBadge";
import { HitlPanel } from "./HitlPanel";

function HitlResultBar({
  status,
  doctorId,
  resolvedAt,
}: {
  status: HitlStatus;
  doctorId?: string;
  resolvedAt?: number;
}) {
  if (status === "pending") return null;

  if (status === "expired") {
    return (
      <div className="mt-2.5 flex items-center gap-1.5 rounded-lg bg-slate-100 px-2.5 py-2 text-xs text-slate-600 ring-1 ring-slate-200">
        <span aria-hidden="true">•</span>
        审批已失效（令牌已使用或过期）。如仍需该建议，请重新提问。
      </div>
    );
  }

  const approved = status === "approved";
  const who = doctorId ? ` · 医生 ${doctorId}` : "";
  const when = resolvedAt ? ` · ${formatTime(resolvedAt)}` : "";
  return (
    <div
      className={cn(
        "mt-2.5 flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs ring-1",
        approved
          ? "bg-emerald-50 text-emerald-800 ring-emerald-200"
          : "bg-rose-50 text-rose-800 ring-rose-200"
      )}
    >
      {approved ? (
        <Check className="h-3.5 w-3.5" aria-hidden="true" />
      ) : (
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      )}
      {approved ? "审批通过" : "已驳回"}
      {who}
      {when}
    </div>
  );
}

export function MessageBubble({
  message,
  onHitlDone,
}: {
  message: ChatMessage;
  onHitlDone?: (
    msgId: string,
    status: "approved" | "rejected" | "expired",
    reply?: string,
    doctorId?: string
  ) => void;
}) {
  const isUser = message.role === "user";
  const isCritical = message.risk_level === "critical";
  const tools = toolSummary((message.tool_calls || []).map((t) => t.name));

  return (
    <div
      className={cn(
        "animate-fade-in flex w-full",
        isUser ? "justify-end" : "justify-start"
      )}
    >
      <div
        className={cn(
          "max-w-[88%] rounded-2xl px-4 py-3 sm:max-w-[85%]",
          isUser
            ? "rounded-br-md bg-hospital-600 py-2.5 text-white"
            : "rounded-bl-md bg-white text-slate-800 shadow-sm ring-1 ring-slate-200",
          isCritical &&
            "border-l-[3px] border-l-rose-500 bg-rose-50 text-slate-800 ring-rose-200"
        )}
      >
        <div className="whitespace-pre-wrap text-sm leading-7">{message.content}</div>

        {!isUser && !isCritical && (
          <div className="mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1.5 border-t border-slate-100 pt-2">
            <AgentPath path={message.agent_path} />
            <RiskBadge level={message.risk_level} />
            {typeof message.latency_ms === "number" && (
              <span className="text-[11px] text-slate-500">{message.latency_ms} ms</span>
            )}
            {tools && <span className="text-[11px] text-slate-500">{tools}</span>}
          </div>
        )}

        {!isUser &&
          isCritical && (
            <>
              <div className="mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1.5 border-t border-rose-200 pt-2">
                <AgentPath path={message.agent_path ?? ["input_guardrail"]} />
                <RiskBadge level={message.risk_level} />
              </div>
              <p className="mt-2 text-xs text-rose-700">
                本次请求未调用任何专家 Agent，也未生成医疗建议。
              </p>
            </>
          )}

        {!isUser &&
          message.requires_hitl &&
          message.hitl_token &&
          message.hitl_status === "pending" &&
          onHitlDone && (
            <HitlPanel
              token={message.hitl_token}
              onDone={(status, reply, doctorId) =>
                onHitlDone(message.id, status, reply, doctorId)
              }
            />
          )}

        {!isUser && !isCritical && (
          <HitlResultBar
            status={message.hitl_status || "pending"}
            doctorId={message.hitl_doctor_id}
            resolvedAt={message.hitl_resolved_at}
          />
        )}

        <div
          className={cn(
            "mt-1 text-[11px]",
            isUser ? "text-right text-hospital-50" : "text-slate-500"
          )}
        >
          {formatTime(message.created_at)}
        </div>
      </div>
    </div>
  );
}
