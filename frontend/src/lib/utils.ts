import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import { ApiError } from "./api";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function uid(prefix = "id") {
  return `${prefix}-${Math.random().toString(36).slice(2, 10)}`;
}

export function formatTime(ts: number) {
  return new Date(ts).toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** 会话列表副行：今天 14:32 / 昨天 09:10 / 12月13日 18:20 */
export function formatDayTime(ts: number) {
  const date = new Date(ts);
  const now = new Date();
  const sameDay =
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate();
  if (sameDay) return `今天 ${formatTime(ts)}`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  const isYesterday =
    date.getFullYear() === yesterday.getFullYear() &&
    date.getMonth() === yesterday.getMonth() &&
    date.getDate() === yesterday.getDate();
  if (isYesterday) return `昨天 ${formatTime(ts)}`;
  return `${date.getMonth() + 1}月${date.getDate()}日 ${formatTime(ts)}`;
}

const AGENT_LABEL: Record<string, string> = {
  input_guardrail: "安全拦截",
  supervisor: "调度",
  triage: "分诊",
  appointment: "预约",
  insurance: "保险",
  drug: "药品",
  final: "汇总",
};

/** 轨迹节点中文名（覆盖 agentPath 全集，未知值原样展示） */
export function agentLabel(name: string) {
  return AGENT_LABEL[name] || name;
}

/** 工具名列表：超过 3 个折叠为「工具 a, b 等 N 个」 */
export function toolSummary(names: string[]): string | null {
  const unique = Array.from(new Set(names.filter(Boolean)));
  if (unique.length === 0) return null;
  if (unique.length <= 3) return `工具 ${unique.join(", ")}`;
  return `工具 ${unique.slice(0, 2).join(", ")} 等 ${unique.length} 个`;
}

export interface ErrorCopy {
  title: string;
  hint: string;
}

/** HTTP 状态 → 中文可读文案（设计文档 §4.5） */
export function errorCopy(error: unknown): ErrorCopy {
  const status = error instanceof ApiError ? error.status : -1;
  switch (status) {
    case 400:
      return { title: "消息太长，无法发送", hint: "请精简到 2000 字以内再试" };
    case 422:
      return { title: "输入不合法", hint: "消息不能为空，请检查后重试" };
    case 404:
      return { title: "该会话不存在或已过期", hint: "已为你新建一个会话" };
    case 429:
      return { title: "请求过于频繁", hint: "请稍等片刻再试" };
    case 502:
      return { title: "智能助手暂时不可用", hint: "上游模型无响应，请稍后重试或联系人工" };
    case 503:
      return { title: "服务繁忙", hint: "依赖服务暂不可用，请稍后重试" };
    case 0:
      return {
        title: "无法连接后端",
        hint: "请确认后端已启动（uvicorn :8000）且代理配置正确",
      };
    default:
      return { title: "服务异常", hint: "请稍后重试；若持续出现请联系信息科" };
  }
}

/** HITL 接口错误 → 行内中文提示 */
export function hitlErrorCopy(error: unknown): string {
  const status = error instanceof ApiError ? error.status : -1;
  if (status === 422) return "请填写医生工号";
  if (status === 429) return "操作过于频繁，请稍等片刻再试";
  if (status === 0) return "无法连接后端，请确认服务已启动";
  return "审批失败，请稍后重试";
}
