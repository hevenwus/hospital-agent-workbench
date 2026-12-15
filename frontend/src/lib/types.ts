/** Aligned with backend app/models/schemas.py */

export type AgentType =
  | "supervisor"
  | "triage"
  | "appointment"
  | "insurance"
  | "drug";

export type RiskLevel = "low" | "medium" | "high" | "critical";

export type HitlStatus = "pending" | "approved" | "rejected" | "expired";

export interface ToolCallInfo {
  name: string;
  args: Record<string, unknown>;
  result?: string | null;
}

export interface ChatRequest {
  message: string;
  session_id?: string | null;
  patient_id?: string | null;
  force_agent?: AgentType | null;
}

export interface ChatResponse {
  reply: string;
  session_id: string;
  agent_path: string[];
  risk_level: RiskLevel;
  requires_hitl: boolean;
  hitl_token?: string | null;
  tool_calls: ToolCallInfo[];
  latency_ms?: number | null;
}

export interface HITLDecision {
  hitl_token: string;
  approved: boolean;
  doctor_id: string;
  note?: string | null;
}

export interface HITLResponse {
  status: "approved" | "rejected" | "expired";
  reply?: string | null;
  session_id: string;
}

export interface HealthResponse {
  status: string;
  version: string;
  env: string;
  tracing_enabled: boolean;
  timestamp: string;
}

export interface SessionHistory {
  session_id: string;
  messages: Array<{ type?: string; content?: string; [k: string]: unknown }>;
  created_at?: string | null;
}

/** GET /api/v1/sessions 单项（服务端字段，命名加 Api 前缀以区别于 UI 态 SessionSummary） */
export interface ApiSessionSummary {
  session_id: string;
  title: string;
  updated_at: string;
  message_count: number;
}

export interface SessionList {
  items: ApiSessionSummary[];
  total: number;
}

export interface PendingHITLItem {
  hitl_token: string;
  session_id: string;
  message_preview: string;
  draft_preview: string;
  risk_level: RiskLevel;
  created_at: string;
  status: HitlStatus;
}

export interface PendingHITLList {
  items: PendingHITLItem[];
  total: number;
}

export type Role = "user" | "assistant" | "system";

export interface ChatMessage {
  id: string;
  role: Role;
  content: string;
  agent_path?: string[];
  risk_level?: RiskLevel;
  tool_calls?: ToolCallInfo[];
  latency_ms?: number | null;
  requires_hitl?: boolean;
  hitl_token?: string | null;
  hitl_status?: HitlStatus;
  hitl_doctor_id?: string;
  hitl_resolved_at?: number;
  created_at: number;
}

/** UI 态会话摘要 */
export interface SessionSummary {
  id: string;
  title: string;
  updated_at: number;
  message_count?: number;
}
