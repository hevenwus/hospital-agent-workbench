"use client";

import { useId, useState } from "react";
import { Loader2, ShieldCheck, ShieldX } from "lucide-react";
import { postHitl } from "@/lib/api";
import { hitlErrorCopy } from "@/lib/utils";

const NOTE_LIMIT = 500;
const MAX_TOKEN_SHOWN = 8;

export function HitlPanel({
  token,
  onDone,
}: {
  token: string;
  onDone: (
    status: "approved" | "rejected" | "expired",
    reply?: string,
    doctorId?: string
  ) => void;
}) {
  const [doctorId, setDoctorId] = useState("DR-001");
  const [note, setNote] = useState("");
  const [loading, setLoading] = useState(false);
  const [pendingAction, setPendingAction] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const doctorInputId = useId();
  const noteInputId = useId();
  const errorId = useId();

  const decide = async (approved: boolean) => {
    const trimmed = doctorId.trim();
    if (!trimmed) {
      setError("请填写医生工号");
      return;
    }
    setLoading(true);
    setPendingAction(approved ? "approve" : "reject");
    setError(null);
    try {
      const res = await postHitl({
        hitl_token: token,
        approved,
        doctor_id: trimmed,
        note: note.trim() || null,
      });
      onDone(res.status, res.reply || undefined, trimmed);
    } catch (e) {
      setError(hitlErrorCopy(e));
    } finally {
      setLoading(false);
      setPendingAction(null);
    }
  };

  return (
    <div className="mt-3 rounded-xl border border-orange-200 bg-orange-50/70 p-3.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-orange-900">
          <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
          医生审批 · 高风险内容
        </div>
        <span
          className="font-mono text-[11px] text-orange-700/70"
          title={token}
        >
          {token.slice(0, MAX_TOKEN_SHOWN + 5)}…
        </span>
      </div>

      <p className="mt-1 text-[11.5px] leading-5 text-orange-900/80">
        该建议在批准前不会展示给患者。请核对后决定。
      </p>

      <div className="mt-2.5 flex flex-col gap-2 sm:flex-row">
        <div className="flex-1">
          <label htmlFor={doctorInputId} className="text-[11px] font-medium text-orange-900">
            医生工号 <span aria-hidden="true">*</span>
          </label>
          <input
            id={doctorInputId}
            value={doctorId}
            onChange={(e) => setDoctorId(e.target.value)}
            disabled={loading}
            required
            aria-invalid={Boolean(error)}
            aria-describedby={error ? errorId : undefined}
            className="mt-1 h-9 w-full rounded-lg border border-orange-200 bg-white px-2.5 text-sm text-slate-800 outline-none focus:ring-2 focus:ring-orange-300 disabled:opacity-60"
          />
        </div>
        <div className="flex-1">
          <label htmlFor={noteInputId} className="text-[11px] font-medium text-orange-900">
            审批备注（可选）
          </label>
          <input
            id={noteInputId}
            value={note}
            maxLength={NOTE_LIMIT}
            onChange={(e) => setNote(e.target.value.slice(0, NOTE_LIMIT))}
            disabled={loading}
            placeholder="审批说明（可选）"
            className="mt-1 h-9 w-full rounded-lg border border-orange-200 bg-white px-2.5 text-sm text-slate-800 outline-none focus:ring-2 focus:ring-orange-300 disabled:opacity-60"
          />
          <div className="mt-0.5 text-right text-[11px] text-orange-700/70">
            {note.length}/{NOTE_LIMIT}
          </div>
        </div>
      </div>

      {error && (
        <p id={errorId} className="mt-1 text-xs text-rose-700" role="alert">
          {error}
        </p>
      )}

      <div className="mt-2.5 flex flex-col gap-2 sm:flex-row">
        <button
          type="button"
          disabled={loading}
          onClick={() => void decide(true)}
          aria-busy={loading && pendingAction === "approve"}
          className="inline-flex h-10 flex-1 items-center justify-center gap-1.5 rounded-lg bg-emerald-600 text-sm font-medium text-white transition hover:bg-emerald-700 focus-visible:ring-2 focus-visible:ring-emerald-400 focus-visible:ring-offset-2 disabled:opacity-60"
        >
          {loading && pendingAction === "approve" ? (
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
          )}
          批准并发送
        </button>
        <button
          type="button"
          disabled={loading}
          onClick={() => void decide(false)}
          aria-busy={loading && pendingAction === "reject"}
          className="inline-flex h-10 flex-1 items-center justify-center gap-1.5 rounded-lg bg-white text-sm font-medium text-rose-700 ring-1 ring-rose-200 transition hover:bg-rose-50 focus-visible:ring-2 focus-visible:ring-rose-300 focus-visible:ring-offset-2 disabled:opacity-60"
        >
          {loading && pendingAction === "reject" ? (
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <ShieldX className="h-4 w-4" aria-hidden="true" />
          )}
          驳回
        </button>
      </div>
    </div>
  );
}
