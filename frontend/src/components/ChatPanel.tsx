"use client";

import {
  type FormEvent,
  type KeyboardEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  AlertCircle,
  CalendarClock,
  Loader2,
  Pill,
  RotateCw,
  Send,
  ShieldCheck,
  Stethoscope,
} from "lucide-react";
import { postChat } from "@/lib/api";
import type { ChatMessage, SessionSummary } from "@/lib/types";

import { MessageBubble } from "./MessageBubble";
import { errorCopy, uid } from "@/lib/utils";
import type { ErrorCopy } from "@/lib/utils";

const MAX_LEN = 2000;
const SUGGESTIONS = [
  {
    label: "分诊",
    icon: Stethoscope,
    text: "我头痛两天了，还有点低烧，该看哪个科？",
  },
  { label: "药品", icon: Pill, text: "阿司匹林和华法林能一起吃吗？" },
  { label: "预约", icon: CalendarClock, text: "神经内科明天还有号吗？" },
  { label: "保险", icon: ShieldCheck, text: "职工医保看普通内科能报多少？" },
];

function EmptyState({
  onPick,
  disabled,
  notice,
}: {
  onPick: (text: string) => void;
  disabled: boolean;
  notice?: string | null;
}) {
  return (
    <div className="mx-auto max-w-xl pb-16 pt-12">
      <h2 className="text-xl font-semibold text-slate-900">今天需要什么帮助？</h2>
      <p className="mt-2 text-sm leading-7 text-slate-600">
        分诊建议 · 号源查询 · 医保测算 · 用药安全。涉及高风险内容会先转交执业医师审批。
      </p>
      {notice && (
        <p className="mt-3 rounded-xl bg-slate-100 px-3 py-2 text-xs leading-5 text-slate-600">
          {notice}
        </p>
      )}
      <div className="mt-6 grid gap-2.5 sm:grid-cols-2">
        {SUGGESTIONS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.label}
              type="button"
              disabled={disabled}
              onClick={() => onPick(item.text)}
              className="rounded-xl border border-slate-200 bg-white p-3 text-left shadow-sm transition hover:border-hospital-200 hover:bg-hospital-50 hover:shadow focus-visible:ring-2 focus-visible:ring-hospital-300 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <div className="flex items-center gap-1.5 text-[11px] font-semibold text-hospital-700">
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                {item.label}
              </div>
              <div className="mt-1 text-[13.5px] leading-6 text-slate-700">{item.text}</div>
            </button>
          );
        })}
      </div>
      <div className="mt-6 border-t border-dashed border-slate-200 pt-3 text-[11.5px] text-slate-500">
        AI 生成内容仅供参考，不构成诊疗建议。
      </div>
    </div>
  );
}

function LoadingBubble({ elapsed }: { elapsed: number }) {
  return (
    <div className="flex w-full justify-start" role="status" aria-live="polite">
      <div className="w-[60%] min-w-[240px] rounded-2xl rounded-bl-md bg-white px-4 py-3 shadow-sm ring-1 ring-slate-200">
        <div className="space-y-2" aria-hidden="true">
          <div className="h-3 w-full animate-pulse rounded bg-slate-100" />
          <div className="h-3 w-[92%] animate-pulse rounded bg-slate-100" />
          <div className="h-3 w-[64%] animate-pulse rounded bg-slate-100" />
        </div>
        <div className="mt-3 flex items-center gap-2 text-xs text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin text-hospital-600" aria-hidden="true" />
          Agent 正在处理（护栏 → 调度 → 专家）…
          {elapsed > 0 && <span className="text-slate-500">已等待 {elapsed}s</span>}
        </div>
      </div>
    </div>
  );
}

export function ChatPanel({
  sessionId,
  messages,
  onMessagesChange,
  onSessionMeta,
  online = true,
  notice = null,
  loadingHistory = false,
}: {
  sessionId: string | null;
  messages: ChatMessage[];
  onMessagesChange: (sessionId: string, messages: ChatMessage[]) => void;
  onSessionMeta: (meta: SessionSummary) => void;
  online?: boolean;
  notice?: string | null;
  loadingHistory?: boolean;
}) {
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<ErrorCopy | null>(null);
  const [pending, setPending] = useState<ChatMessage[]>([]);
  const [lastText, setLastText] = useState<string | null>(null);

  const scrollRef = useRef<HTMLDivElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const stickToBottom = useRef(true);

  const canSend = online && !loading && input.trim().length > 0 && input.length <= MAX_LEN;

  useEffect(() => {
    if (!loading) {
      setElapsed(0);
      return;
    }
    const started = Date.now();
    const id = setInterval(() => {
      setElapsed(Math.floor((Date.now() - started) / 1000));
    }, 1000);
    return () => clearInterval(id);
  }, [loading]);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [messages.length, pending.length, sessionId]);

  useEffect(() => {
    if (stickToBottom.current) {
      bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages, pending, loading]);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [input]);

  const onScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  }, []);

  const send = useCallback(
    async (raw: string) => {
      const content = raw.trim();
      if (!content || loading || !online) return;
      if (content.length > MAX_LEN) {
        setError({
          title: "消息太长，无法发送",
          hint: "请精简到 2000 字以内再试",
        });
        return;
      }

      const userMsg: ChatMessage = {
        id: uid("u"),
        role: "user",
        content,
        created_at: Date.now(),
      };

      setError(null);
      setLastText(content);
      setLoading(true);
      setPending([userMsg]);
      setInput("");
      stickToBottom.current = true;

      try {
        const res = await postChat({ message: content, session_id: sessionId });
        const assistant: ChatMessage = {
          id: uid("a"),
          role: "assistant",
          content: res.reply,
          agent_path: res.agent_path,
          risk_level: res.risk_level,
          tool_calls: res.tool_calls,
          latency_ms: res.latency_ms,
          requires_hitl: res.requires_hitl,
          hitl_token: res.hitl_token,
          hitl_status:
            res.requires_hitl && res.hitl_token ? "pending" : undefined,
          created_at: Date.now(),
        };
        const next = [...messages, userMsg, assistant];
        onMessagesChange(res.session_id, next);
        onSessionMeta({
          id: res.session_id,
          title: content.slice(0, 28) + (content.length > 28 ? "…" : ""),
          updated_at: Date.now(),
          message_count: next.length,
        });
        setPending([]);
      } catch (e) {
        setError(errorCopy(e));
      } finally {
        setLoading(false);
        inputRef.current?.focus();
      }
    },
    [loading, messages, onMessagesChange, onSessionMeta, online, sessionId]
  );

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void send(input);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key !== "Enter" || e.shiftKey) return;
    // 中文输入法选词中不发送
    if (e.nativeEvent.isComposing) return;
    e.preventDefault();
    void send(input);
  };

  const handleHitlDone = useCallback(
    (
      msgId: string,
      status: "approved" | "rejected" | "expired",
      reply?: string,
      doctorId?: string
    ) => {
      if (!sessionId) return;
      const next = messages.map((m) =>
        m.id === msgId
          ? {
              ...m,
              hitl_status: status,
              hitl_doctor_id: doctorId ?? m.hitl_doctor_id,
              hitl_resolved_at: Date.now(),
              requires_hitl: false,
              content: reply || m.content,
            }
          : m
      );
      onMessagesChange(sessionId, next);
    },
    [messages, onMessagesChange, sessionId]
  );

  const rendered = useMemo(() => [...messages, ...pending], [messages, pending]);
  const showCounter = input.length >= 1500;
  const counterClass =
    input.length >= MAX_LEN
      ? "text-rose-700"
      : input.length >= 1950
        ? "text-amber-700"
        : "text-slate-500";

  return (
    <div className="flex h-full min-h-0 flex-col bg-slate-50">
      <div
        ref={scrollRef}
        onScroll={onScroll}
        className="chat-scroll min-h-0 flex-1 overflow-y-auto px-4 pb-6 pt-4 sm:px-6"
      >
        <div
          className="mx-auto w-full max-w-3xl space-y-4"
          role="log"
          aria-live="polite"
          aria-relevant="additions text"
        >
          {rendered.length === 0 && !loading && !loadingHistory && (
            <EmptyState
              onPick={(text) => void send(text)}
              disabled={loading || !online}
              notice={notice}
            />
          )}

          {loadingHistory && rendered.length === 0 && (
            <div className="space-y-3" aria-hidden="true">
              {[0, 1, 2].map((i) => (
                <div
                  key={i}
                  className={`h-16 animate-pulse rounded-2xl bg-white/80 ring-1 ring-slate-200 ${
                    i % 2 === 0 ? "w-[70%]" : "ml-auto w-[55%]"
                  }`}
                />
              ))}
            </div>
          )}

          {rendered.map((m) => (
            <MessageBubble key={m.id} message={m} onHitlDone={handleHitlDone} />
          ))}

          {loading && <LoadingBubble elapsed={elapsed} />}

          {error && (
            <div
              role="alert"
              className="mx-auto flex max-w-3xl items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-800"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <p className="font-medium">{error.title}</p>
                <p className="mt-0.5 text-xs text-rose-700/80">{error.hint}</p>
              </div>
              {lastText && online && (
                <button
                  type="button"
                  onClick={() => void send(lastText)}
                  className="inline-flex shrink-0 items-center gap-1 text-xs text-rose-700 underline underline-offset-2"
                >
                  <RotateCw className="h-3 w-3" aria-hidden="true" />
                  重试
                </button>
              )}
            </div>
          )}

          {!online && (
            <div
              role="alert"
              className="mx-auto flex max-w-3xl items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-800"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <div>
                <p className="font-medium">后端未连接，暂时无法发送。</p>
                <p className="mt-0.5 text-xs text-rose-700/80">
                  请确认后端已启动（uvicorn app.main:app --port 8000）。
                </p>
              </div>
            </div>
          )}

          <div ref={bottomRef} />
        </div>
      </div>

      <form
        onSubmit={onSubmit}
        aria-label="发送消息"
        className="shrink-0 border-t border-slate-200 bg-white px-4 py-3 sm:px-6"
      >
        <div className="mx-auto max-w-3xl">
          <div className="flex items-end gap-2">
            <label htmlFor="chat-input" className="sr-only">
              输入消息
            </label>
            <textarea
              id="chat-input"
              ref={inputRef}
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value.slice(0, MAX_LEN))}
              onKeyDown={onKeyDown}
              placeholder="描述症状、问药品相互作用、查号源或医保…"
              aria-label="输入消息"
              className="max-h-40 min-h-[44px] flex-1 resize-none rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm leading-6 text-slate-800 outline-none transition focus:border-hospital-300 focus:bg-white focus:ring-2 focus:ring-hospital-100 disabled:cursor-not-allowed disabled:opacity-60"
              disabled={loading || !online}
            />
            <button
              type="submit"
              disabled={!canSend}
              aria-label="发送"
              aria-busy={loading}
              className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-hospital-600 text-white transition hover:bg-hospital-700 focus-visible:ring-2 focus-visible:ring-hospital-300 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500"
            >
              {loading ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Send className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
          </div>

          <div className="mt-1.5 flex items-center justify-between gap-2">
            <span className="text-[11px] text-slate-500">
              Enter 发送 · Shift + Enter 换行
            </span>
            {showCounter && (
              <span className={`text-[11px] ${counterClass}`}>
                {input.length} / {MAX_LEN}
              </span>
            )}
          </div>

          <p className="mt-1.5 text-center text-[11.5px] leading-4 text-slate-500">
            仅供参考，不构成诊疗建议。危急情况请立即就医或拨打急救电话。
          </p>
        </div>
      </form>
    </div>
  );
}
