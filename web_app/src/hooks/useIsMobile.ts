import { useSyncExternalStore } from 'react';

/**
 * 识别移动端：粗指针 / 触摸设备 / 窄屏 / 手机横屏（如 844×390）。
 * 桌面端（>=768px 且无触摸）保持 false，完整沿用桌面布局。
 */
export function detectMobile(): boolean {
  if (typeof window === 'undefined') return false;
  const coarse = window.matchMedia?.('(pointer: coarse)').matches ?? false;
  const touchCapable = (navigator.maxTouchPoints ?? 0) > 0;
  const narrow = window.innerWidth < 768;
  const shortLandscape = window.innerHeight <= 500 && window.innerWidth <= 900;
  return coarse || touchCapable || narrow || shortLandscape;
}

function isTextInputFocused(): boolean {
  if (typeof document === 'undefined') return false;
  const active = document.activeElement;
  if (!(active instanceof HTMLElement)) return false;
  return (
    active.isContentEditable ||
    active.tagName === 'INPUT' ||
    active.tagName === 'TEXTAREA' ||
    active.tagName === 'SELECT'
  );
}

let currentMobile = detectMobile();
let rafId: number | null = null;
let teardownListeners: (() => void) | null = null;
const listeners = new Set<() => void>();

function notifyIfChanged(): void {
  rafId = null;
  // 软键盘弹起会临时压缩 innerHeight，输入聚焦期间保持当前视口判定防抖动
  if (isTextInputFocused()) return;
  const next = detectMobile();
  if (next !== currentMobile) {
    currentMobile = next;
    for (const listener of listeners) {
      listener();
    }
  }
}

function scheduleUpdate(): void {
  if (rafId !== null) return;
  rafId = window.requestAnimationFrame(notifyIfChanged);
}

function attachGlobalListeners(): void {
  if (typeof window === 'undefined' || teardownListeners) return;
  const query = window.matchMedia?.('(pointer: coarse)');
  window.addEventListener('resize', scheduleUpdate, { passive: true });
  window.addEventListener('orientationchange', scheduleUpdate, { passive: true });
  query?.addEventListener?.('change', scheduleUpdate);

  teardownListeners = () => {
    window.removeEventListener('resize', scheduleUpdate);
    window.removeEventListener('orientationchange', scheduleUpdate);
    query?.removeEventListener?.('change', scheduleUpdate);
    if (rafId !== null) {
      window.cancelAnimationFrame(rafId);
      rafId = null;
    }
    teardownListeners = null;
  };
}

function subscribe(listener: () => void): () => void {
  if (listeners.size === 0) {
    currentMobile = detectMobile();
    attachGlobalListeners();
  }
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && teardownListeners) {
      teardownListeners();
    }
  };
}

function getSnapshot(): boolean {
  return currentMobile;
}

function getServerSnapshot(): boolean {
  return false;
}

/** 模块级单源移动端判定 Hook：全应用共享唯一一组 resize/orientation/media 监听 */
export function useIsMobile(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
