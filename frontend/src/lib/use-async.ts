"use client";

import { useCallback, useEffect, useEffectEvent, useState } from "react";

export type AsyncState<T> = {
  /** The latest successful result for the current key. Kept while a reload is in flight. */
  data: T | undefined;
  /** The error of the latest request, if it failed. */
  error: Error | undefined;
  /** True until the latest request (for the current key) has finished. */
  loading: boolean;
  reload: () => void;
};

type Settled = { request: string; error?: Error };

/**
 * Run `load` on mount, whenever `key` changes (pass a string that identifies the request, such as
 * its serialized parameters) and on `reload()`. Results of superseded requests are ignored.
 */
export function useAsync<T>(load: () => Promise<T>, key: string): AsyncState<T> {
  const [version, setVersion] = useState(0);
  const [settled, setSettled] = useState<Settled>();
  const [data, setData] = useState<{ key: string; value: T }>();
  const request = `${version}:${key}`;

  // Always calls the latest `load` without making it a dependency of the effect.
  const run = useEffectEvent(() => load());

  useEffect(() => {
    let active = true;
    run().then(
      (value) => {
        if (!active) return;
        setData({ key, value });
        setSettled({ request });
      },
      (err: unknown) => {
        if (!active) return;
        setSettled({ request, error: err instanceof Error ? err : new Error(String(err)) });
      },
    );
    return () => {
      active = false;
    };
  }, [request, key]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  const current = settled?.request === request;
  return {
    data: data?.key === key ? data.value : undefined,
    error: current ? settled?.error : undefined,
    loading: !current,
    reload,
  };
}
