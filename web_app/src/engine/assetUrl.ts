/** 生产环境从入口脚本定位应用根目录，兼容子路径及 Safari 的 Blob Worker。 */
export function resolveAppBaseUrl(): string {
  try {
    if (import.meta.env.PROD) {
      return new URL(/* @vite-ignore */ '../', import.meta.url).href;
    }
    return new URL(import.meta.env.BASE_URL || '/', window.location.href).href;
  } catch {
    return import.meta.env.BASE_URL || './';
  }
}

const appBase = resolveAppBaseUrl();
export const CAMPUS_ASSET_REVISION = 'campus-staff-highrise-v2';

export function resolveAssetUrl(path: string): string {
  return new URL(path, appBase).href;
}

export interface FetchWithTimeoutOptions {
  timeoutMs?: number;
  retries?: number;
  retryDelayMs?: number;
  signal?: AbortSignal;
}

function createTimeoutController(
  timeoutMs: number,
  externalSignal?: AbortSignal,
): { signal: AbortSignal; cleanup: () => void } {
  if (!externalSignal && typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
    return { signal: AbortSignal.timeout(timeoutMs), cleanup: () => {} };
  }

  const controller = new AbortController();
  const timer = window.setTimeout(() => {
    controller.abort(new DOMException(`Request timed out after ${timeoutMs}ms`, 'TimeoutError'));
  }, timeoutMs);

  const onExternalAbort = () => {
    controller.abort(externalSignal?.reason);
  };
  if (externalSignal) {
    if (externalSignal.aborted) {
      onExternalAbort();
    } else {
      externalSignal.addEventListener('abort', onExternalAbort, { once: true });
    }
  }

  return {
    signal: controller.signal,
    cleanup: () => {
      window.clearTimeout(timer);
      externalSignal?.removeEventListener('abort', onExternalAbort);
    },
  };
}

async function fetchResponseWithRetry(
  url: string,
  options: FetchWithTimeoutOptions = {},
): Promise<Response> {
  const { timeoutMs = 12000, retries = 2, retryDelayMs = 450, signal } = options;
  let lastError: unknown;

  for (let attempt = 0; attempt <= retries; attempt += 1) {
    if (signal?.aborted) {
      throw signal.reason instanceof Error ? signal.reason : new DOMException('Aborted', 'AbortError');
    }
    const { signal: attemptSignal, cleanup } = createTimeoutController(timeoutMs, signal);
    try {
      const response = await fetch(url, { signal: attemptSignal });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status} (${url})`);
      }
      return response;
    } catch (error) {
      lastError = error;
      if (signal?.aborted || attempt >= retries) break;
      const delay = retryDelayMs * Math.pow(2, attempt);
      await new Promise<void>((resolve) => {
        window.setTimeout(resolve, delay);
      });
    } finally {
      cleanup();
    }
  }

  throw lastError instanceof Error ? lastError : new Error(String(lastError));
}

export async function fetchJsonWithTimeout<T>(
  url: string,
  options?: FetchWithTimeoutOptions,
): Promise<T> {
  const response = await fetchResponseWithRetry(url, options);
  return (await response.json()) as T;
}

export async function fetchBinaryWithTimeout(
  url: string,
  options?: FetchWithTimeoutOptions,
): Promise<ArrayBuffer> {
  const response = await fetchResponseWithRetry(url, options);
  return response.arrayBuffer();
}
