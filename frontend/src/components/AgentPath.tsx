import { agentLabel } from "@/lib/utils";

export function AgentPath({ path }: { path?: string[] }) {
  if (!path?.length) return null;
  return (
    <span className="flex flex-wrap items-center gap-1">
      <span className="sr-only">处理路径：</span>
      {path.map((name, i) => (
        <span key={`${name}-${i}`} className="inline-flex items-center gap-1">
          {i > 0 && (
            <span className="text-xs text-slate-300" aria-hidden="true">
              →
            </span>
          )}
          <span className="rounded-md bg-hospital-50 px-1.5 py-0.5 text-[11px] font-medium text-hospital-800 ring-1 ring-inset ring-hospital-100">
            {agentLabel(name)}
          </span>
        </span>
      ))}
    </span>
  );
}
