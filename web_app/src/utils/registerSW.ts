import { resolveAppBaseUrl } from '../engine/assetUrl';

/** 生产环境注册轻量 Service Worker，兼容根路径与子路径部署；开发环境不注册以免干扰热更新 */
export function registerServiceWorker(): void {
  if (import.meta.env.DEV) return;
  if (typeof window === 'undefined' || !('serviceWorker' in navigator)) return;

  const register = () => {
    try {
      const base = resolveAppBaseUrl();
      const swUrl = new URL('./sw.js', base).href;
      navigator.serviceWorker.register(swUrl, { scope: base }).catch((error) => {
        console.warn('[SW] 注册失败（已静默忽略）', error);
      });
    } catch (error) {
      console.warn('[SW] URL 解析失败（已静默忽略）', error);
    }
  };

  if (document.readyState === 'complete') {
    register();
  } else {
    window.addEventListener('load', register, { once: true });
  }
}
