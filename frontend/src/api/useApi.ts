import { useCallback, useEffect, useState } from "react";
import { ApiFailure } from "./client";

export interface ApiState<T> {
  data: T | undefined;
  error: ApiFailure | undefined;
  loading: boolean;
  reload: () => Promise<void>;
}

/** Load once on mount (and when `key` changes); `reload` refetches. */
export function useApi<T>(load: () => Promise<T>, key: unknown = null): ApiState<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<ApiFailure>();
  const [loading, setLoading] = useState(true);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(async () => {
    setLoading(true);
    try {
      setData(await load());
      setError(undefined);
    } catch (e) {
      setError(e instanceof ApiFailure ? e : new ApiFailure(0, "unknown", String(e)));
    } finally {
      setLoading(false);
    }
  }, [key]);

  useEffect(() => {
    void run();
  }, [run]);

  return { data, error, loading, reload: run };
}

/** Start a refresh job and poll it every second until it finishes. */
export async function runJob(
  start: () => Promise<{ job: { id: string } }>,
  poll: (id: string) => Promise<{ job: import("./types").Job }>,
  onUpdate: (job: import("./types").Job) => void,
): Promise<import("./types").Job> {
  const { job } = await start();
  let current = (await poll(job.id)).job;
  onUpdate(current);
  while (current.status === "running") {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    current = (await poll(job.id)).job;
    onUpdate(current);
  }
  return current;
}
