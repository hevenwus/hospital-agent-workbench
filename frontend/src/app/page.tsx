"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Hospital, Info, Menu, X } from "lucide-react";
import { ChatPanel } from "@/components/ChatPanel";
import { HealthStatus } from "@/components/HealthStatus";
import { SessionSidebar } from "@/components/SessionSidebar";
import { getSession, getSessions } from "@/lib/api";
import type { ChatMessage, SessionSummary } from "@/lib/types";
import { uid } from "@/lib/utils";
import { useHealth } from "@/lib/useHealth";

type Store = Record<string, ChatMessage[]>;

const HISTORY_MISSING_NOTICE = "该会话不存在或已过期，已为你新建会话。";

function HelpPopover({ onClose }: { onClose: () => void }) {
  return (
    <div
      role="dialog"
      aria-label="使用说明"
      className="absolute right-0 top-12 z-30 w-80 rounded-2xl bg-white p-4 shadow-lg ring-1 ring-slate-200"
    >
      <div className="flex items-start justify-between">
        <h2 className="text-sm font-semibold text-slate-900">使用说明</h2>
        <button
          type="button"
          onClick={onClose}
          aria-label="关闭使用说明"
          className="rounded-md p-1 text-slate-500 hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-hospital-300"
        >
          <X className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>
      <dl className="mt-2 space-y-2 text-xs leading-5 text-slate-600">
        <div>
          <dt className="font-medium text-slate-800">四位专家</dt>
          <dd>分诊（症状与就诊科室）· 预约（号源查询）· 保险（报销测算）· 药品（相互作用与用药安全）。</dd>
        </div>
        <div>
          <dt className="font-medium text-slate-800">三道关口</dt>
          <dd>低/中风险直接回答；高风险转执业医师审批后才显示；危急内容直接拦截并提示立即就医。</dd>
        </div>
        <div>
          <dt className="font-medium text-slate-800">一个诚实声明</dt>
          <dd>所有内容仅供参考，不构成诊疗建议。</dd>
        </div>
      </dl>
    </div>
  );
}

export default function HomePage() {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [store, setStore] = useState<Store>({});
  const [activeId, setActiveId] = useState<string | null>(null);
  const [sessionLoading, setSessionLoading] = useState(true);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const helpButtonRef = useRef<HTMLButtonElement>(null);
  const drawerRef = useRef<HTMLDivElement>(null);

  const { health, error: healthError, loading: healthLoading, refresh } = useHealth();
  const online = !healthError;

  const messages = activeId ? store[activeId] || [] : [];

  const loadSessions = useCallback(async () => {
    setSessionLoading(true);
    setSessionError(null);
    try {
      const res = await getSessions(20, 0);
      setSessions(
        res.items.map((item) => ({
          id: item.session_id,
          title: item.title,
          updated_at: new Date(item.updated_at).getTime(),
          message_count: item.message_count,
        }))
      );
    } catch (e) {
      setSessionError(e instanceof Error ? e.message : "会话列表加载失败");
    } finally {
      setSessionLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  const onMessagesChange = useCallback((sessionId: string, next: ChatMessage[]) => {
    setStore((prev) => ({ ...prev, [sessionId]: next }));
    setActiveId(sessionId);
  }, []);

  const onSessionMeta = useCallback((meta: SessionSummary) => {
    setSessions((prev) => {
      const rest = prev.filter((s) => s.id !== meta.id);
      return [meta, ...rest];
    });
    setActiveId(meta.id);
  }, []);

  const onSelect = useCallback(
    async (id: string) => {
      setSidebarOpen(false);
      setNotice(null);
      setActiveId(id);
      if (store[id]) return;

      setHistoryLoading(true);
      try {
        const history = await getSession(id);
        const restored: ChatMessage[] = history.messages
          .filter((m) => m.type === "human" || m.type === "ai")
          .map((m, index) => ({
            id: uid(m.type === "human" ? "u" : "a") + `-${index}`,
            role: m.type === "human" ? "user" : "assistant",
            content: String(m.content ?? ""),
            created_at: Date.now() + index,
          }));
        setStore((prev) => ({ ...prev, [id]: restored }));
      } catch {
        setStore((prev) => ({ ...prev, [id]: [] }));
        setActiveId(null);
        setNotice(HISTORY_MISSING_NOTICE);
      } finally {
        setHistoryLoading(false);
      }
    },
    [store]
  );

  const onNew = useCallback(() => {
    setSidebarOpen(false);
    setActiveId(null);
    setNotice(null);
  }, []);

  useEffect(() => {
    if (!helpOpen) return;
    const onDocDown = (e: MouseEvent) => {
      const target = e.target as Node;
      const root = document.getElementById("help-popover-root");
      if (root && !root.contains(target)) {
        setHelpOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocDown);
    return () => document.removeEventListener("mousedown", onDocDown);
  }, [helpOpen]);

  useEffect(() => {
    if (!helpOpen) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        setHelpOpen(false);
        helpButtonRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [helpOpen]);

  useEffect(() => {
    if (!sidebarOpen) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        setSidebarOpen(false);
        menuButtonRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    drawerRef.current?.querySelector<HTMLButtonElement>("button")?.focus();
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = previousOverflow;
    };
  }, [sidebarOpen]);

  const sidebar = (id: string) => (
    <SessionSidebar
      id={id}
      sessions={sessions}
      activeId={activeId}
      onSelect={(sessionId) => void onSelect(sessionId)}
      onNew={onNew}
      loading={sessionLoading}
      error={sessionError}
      onRetry={() => void loadSessions()}
    />
  );

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-slate-50">
      <header className="relative flex h-[52px] shrink-0 items-center justify-between border-b border-slate-200 bg-white px-3 sm:h-14 sm:px-4">
        <div className="flex items-center gap-2 sm:gap-3">
          <button
            ref={menuButtonRef}
            type="button"
            onClick={() => setSidebarOpen((v) => !v)}
            aria-label="切换会话栏"
            aria-expanded={sidebarOpen}
            aria-controls="session-sidebar"
            className="inline-flex h-10 w-10 items-center justify-center rounded-lg text-slate-600 hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-hospital-300 focus-visible:ring-offset-2 lg:hidden"
          >
            <Menu className="h-5 w-5" aria-hidden="true" />
          </button>
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-hospital-600 text-white">
              <Hospital className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900">医院 Agent 工作台</div>
              <div className="hidden text-[11px] text-slate-500 sm:block">
                Supervisor · 5 层护栏 · HITL 医生审批
              </div>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1.5 sm:gap-2">
          <div id="help-popover-root" className="relative">
            <button
              ref={helpButtonRef}
              type="button"
              onClick={() => setHelpOpen((v) => !v)}
              aria-label="使用说明"
              aria-haspopup="dialog"
              aria-expanded={helpOpen}
              className="inline-flex h-8 w-8 items-center justify-center rounded-full text-slate-500 hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-hospital-300 focus-visible:ring-offset-2"
            >
              <Info className="h-4 w-4" aria-hidden="true" />
            </button>
            {helpOpen && (
              <HelpPopover
                onClose={() => {
                  setHelpOpen(false);
                  helpButtonRef.current?.focus();
                }}
              />
            )}
          </div>
          <HealthStatus
            health={health}
            error={healthError}
            loading={healthLoading}
            onRetry={() => void refresh()}
          />
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        <div className="hidden w-64 shrink-0 border-r border-slate-200 lg:block">
          {sidebar("session-sidebar")}
        </div>

        {sidebarOpen && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <div
              className="absolute inset-0 bg-slate-900/30"
              onClick={() => setSidebarOpen(false)}
              aria-hidden="true"
            />
            <div
              ref={drawerRef}
              role="dialog"
              aria-modal="true"
              aria-label="会话列表"
              className="absolute bottom-0 left-0 top-[52px] w-72 max-w-[85%] border-r border-slate-200 bg-white shadow-lg sm:top-14"
            >
              {sidebar("session-sidebar-drawer")}
            </div>
          </div>
        )}

        <main className="min-w-0 flex-1">
          <ChatPanel
            sessionId={activeId}
            messages={messages}
            onMessagesChange={onMessagesChange}
            onSessionMeta={onSessionMeta}
            online={online}
            notice={notice}
            loadingHistory={historyLoading}
          />
        </main>
      </div>
    </div>
  );
}
