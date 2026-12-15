"use client";

import { useCallback, useEffect, useState } from "react";
import { getHealth } from "@/lib/api";
import type { HealthResponse } from "@/lib/types";

const POLL_INTERVAL_MS = 15_000;

/** 后端健康轮询：首屏探测 + 15s 轮询 + 手动重试 */
export function useHealth() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const res = await getHealth();
      setHealth(res);
      setError(null);
    } catch (e) {
      setHealth(null);
      setError(e instanceof Error ? e.message : "后端未连接");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const res = await getHealth();
        if (!alive) return;
        setHealth(res);
        setError(null);
      } catch (e) {
        if (!alive) return;
        setHealth(null);
        setError(e instanceof Error ? e.message : "后端未连接");
      } finally {
        if (alive) setLoading(false);
      }
    };
    void tick();
    const id = setInterval(() => void tick(), POLL_INTERVAL_MS);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, []);

  return { health, error, loading, refresh };
}
