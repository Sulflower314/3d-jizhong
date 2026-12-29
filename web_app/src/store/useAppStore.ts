import { create } from 'zustand';
import type { WorldEngine } from '../engine/WorldEngine';
import { detectMobile } from '../hooks/useIsMobile';
import type {
  AssetsManifest,
  Landmark,
  PlayerMode,
  QualityPreset,
  TimeOfDayKey,
  WorldBounds,
  ZoneId,
  ZoneStatus,
} from '../types';

export type AppPhase = 'loading' | 'ready' | 'error';

export const WALK_SPEED_RANGE = { min: 0.5, max: 2, step: 0.05, initial: 1 } as const;

/** 瞬态 FPS 发布/订阅通道：绕过 React reconciliation，彻底消除 TopBar 每 0.5s 全树重渲染 */
type FpsListener = (fps: number) => void;
let latestFps = 0;
const fpsListeners = new Set<FpsListener>();

export function emitFps(fps: number): void {
  if (fps === latestFps) return;
  latestFps = fps;
  for (const listener of fpsListeners) {
    listener(fps);
  }
}

export function subscribeFps(listener: FpsListener): () => void {
  fpsListeners.add(listener);
  return () => {
    fpsListeners.delete(listener);
  };
}

export function getLatestFps(): number {
  return latestFps;
}

/** 把 WebGL 画布当前帧同步拷贝到独立离屏 2D Canvas，避免下一帧清屏覆盖，且零 PNG 编解码 */
function cloneCanvasSnapshot(source: HTMLCanvasElement): HTMLCanvasElement | null {
  if (source.width <= 0 || source.height <= 0) return null;
  const copy = document.createElement('canvas');
  copy.width = source.width;
  copy.height = source.height;
  const ctx = copy.getContext('2d');
  if (!ctx) return null;
  ctx.drawImage(source, 0, 0);
  return copy;
}

interface AppState {
  phase: AppPhase;
  progress: number;
  loadLabel: string;
  loadedBytes: number;
  totalBytes: number;
  errorMessage: string | null;

  /** 后台流式高精分块加载进度（0-100） */
  backgroundProgress: number;
  backgroundLabel: string;
  backgroundLoadedTiles: number;
  backgroundTotalTiles: number;

  /** 按需步行物理引擎加载状态与 WebGL 上下文丢失状态 */
  physicsLoading: boolean;
  webglContextLost: boolean;
  manifest: AssetsManifest | null;

  landmarks: Landmark[];
  worldBounds: WorldBounds | null;

  mode: PlayerMode;
  timeOfDay: TimeOfDayKey;
  qualityPreset: QualityPreset;
  walkSpeedMultiplier: number;
  showLabels: boolean;
  audioEnabled: boolean;
  fps: number;
  zoneStatus: Record<ZoneId, ZoneStatus>;
  selectedLandmark: Landmark | null;
  tourStep: { index: number; name: string } | null;
  photoDataUrl: string | null;
  photoCanvas: HTMLCanvasElement | null;
  toast: string | null;

  /** 手机端 Bottom Sheet 抽屉状态与小地图开关 */
  mobileSheet: 'none' | 'landmarks' | 'detail';
  showMobileMap: boolean;
  showDesktopMap: boolean;

  /** 引擎实例（非响应式数据，仅用于派发动作） */
  engine: WorldEngine | null;

  setEngine: (engine: WorldEngine | null) => void;
  setProgress: (progress: number, label: string, loadedBytes?: number, totalBytes?: number) => void;
  setBackgroundProgress: (
    progress: number,
    label: string,
    loadedTiles: number,
    totalTiles: number,
  ) => void;
  setPhysicsLoading: (loading: boolean) => void;
  setWebglContextLost: (lost: boolean) => void;
  setManifest: (manifest: AssetsManifest | null) => void;
  setReady: () => void;
  setError: (message: string) => void;
  setLandmarks: (landmarks: Landmark[], bounds: WorldBounds) => void;
  setMode: (mode: PlayerMode) => void;
  applyModeFromEngine: (mode: PlayerMode) => void;
  setTimeOfDay: (key: TimeOfDayKey) => void;
  setQualityPreset: (preset: QualityPreset) => void;
  setWalkSpeedMultiplier: (multiplier: number) => void;
  toggleLabels: () => void;
  toggleAudio: () => void;
  setFps: (fps: number) => void;
  setZoneStatus: (zone: ZoneId, status: ZoneStatus) => void;
  selectLandmark: (landmark: Landmark, options?: { fly?: boolean }) => void;
  clearSelection: () => void;
  walkToLandmark: (landmark: Landmark) => void;
  resetToGate: () => void;
  capturePhoto: () => void;
  closePhoto: () => void;
  setTourStep: (index: number, name: string) => void;
  showToast: (message: string) => void;
  clearToast: () => void;
  setMobileSheet: (sheet: 'none' | 'landmarks' | 'detail') => void;
  toggleMobileMap: () => void;
  toggleDesktopMap: () => void;
  syncViewport: (isMobile: boolean) => void;
}

export const useAppStore = create<AppState>((set, get) => ({
  phase: 'loading',
  progress: 0,
  loadLabel: '正在唤醒翠亨校园…',
  loadedBytes: 0,
  totalBytes: 0,
  errorMessage: null,

  backgroundProgress: 0,
  backgroundLabel: '',
  backgroundLoadedTiles: 0,
  backgroundTotalTiles: 0,

  physicsLoading: false,
  webglContextLost: false,
  manifest: null,

  landmarks: [],
  worldBounds: null,

  mode: 'orbit',
  timeOfDay: 'sunset',
  qualityPreset: detectMobile() ? 'balanced' : 'ultra',
  walkSpeedMultiplier: WALK_SPEED_RANGE.initial,
  showLabels: true,
  audioEnabled: false,
  fps: 0,
  zoneStatus: {
    zone_01_heritage_core: 'loading',
    zone_02_campus_modern: 'idle',
    zone_03_foliage: 'idle',
  },
  selectedLandmark: null,
  tourStep: null,
  photoDataUrl: null,
  photoCanvas: null,
  toast: null,

  mobileSheet: 'none',
  showMobileMap: false,
  showDesktopMap: true,

  engine: null,

  setEngine: (engine) => {
    engine?.setWalkSpeedMultiplier(get().walkSpeedMultiplier);
    set({ engine });
  },

  setProgress: (progress, label, loadedBytes = 0, totalBytes = 0) =>
    set({ progress, loadLabel: label, loadedBytes, totalBytes }),

  setBackgroundProgress: (progress, label, loadedTiles, totalTiles) =>
    set({
      backgroundProgress: Math.min(100, Math.max(0, Math.round(progress))),
      backgroundLabel: label,
      backgroundLoadedTiles: loadedTiles,
      backgroundTotalTiles: totalTiles,
    }),

  setPhysicsLoading: (loading) => set({ physicsLoading: loading }),

  setWebglContextLost: (lost) => set({ webglContextLost: lost }),

  setManifest: (manifest) => set({ manifest }),

  setReady: () => set({ phase: 'ready', progress: 100 }),

  setError: (message) => set({ phase: 'error', errorMessage: message }),

  setLandmarks: (landmarks, bounds) => set({ landmarks, worldBounds: bounds }),

  setMode: (mode) => {
    set({ mode, tourStep: mode === 'tour' ? get().tourStep : null });
    get().engine?.setMode(mode);
  },

  applyModeFromEngine: (mode) => set({ mode }),

  setTimeOfDay: (key) => {
    set({ timeOfDay: key });
    get().engine?.setTimeOfDay(key);
  },

  setQualityPreset: (preset) => {
    set({ qualityPreset: preset });
    get().engine?.setQualityPreset(preset);
  },

  setWalkSpeedMultiplier: (multiplier) => {
    if (!Number.isFinite(multiplier)) return;
    const clamped = Math.min(WALK_SPEED_RANGE.max, Math.max(WALK_SPEED_RANGE.min, multiplier));
    const walkSpeedMultiplier = Math.round(clamped * 100) / 100;
    set({ walkSpeedMultiplier });
    get().engine?.setWalkSpeedMultiplier(walkSpeedMultiplier);
  },

  toggleLabels: () => set((state) => ({ showLabels: !state.showLabels })),

  toggleAudio: () => {
    const next = !get().audioEnabled;
    set({ audioEnabled: next });
    // 在点击事件同步链中直接触发，兼容 iOS Safari AudioContext 自动播放解锁策略
    get().engine?.setAudioEnabled(next);
  },

  setFps: (fps) => {
    emitFps(fps);
  },

  setZoneStatus: (zone, status) =>
    set((state) => ({ zoneStatus: { ...state.zoneStatus, [zone]: status } })),

  selectLandmark: (landmark, { fly = true } = {}) => {
    set({ selectedLandmark: landmark });
    if (fly) get().engine?.flyToLandmark(landmark);
  },

  clearSelection: () => set((state) => ({
    selectedLandmark: null,
    mobileSheet: state.mobileSheet === 'detail' ? 'none' : state.mobileSheet,
  })),

  walkToLandmark: (landmark) => {
    set({ selectedLandmark: landmark });
    get().engine?.walkToLandmark(landmark);
  },

  resetToGate: () => {
    get().clearSelection();
    get().engine?.resetToGate();
  },

  capturePhoto: () => {
    const engine = get().engine;
    if (!engine) return;
    try {
      if (typeof engine.renderForScreenshot === 'function') {
        const rendered = engine.renderForScreenshot(2);
        const snapshot = cloneCanvasSnapshot(rendered);
        if (snapshot) {
          set({ photoCanvas: snapshot, photoDataUrl: null });
          return;
        }
      }
      const dataUrl = engine.captureScreenshot();
      set({ photoDataUrl: dataUrl, photoCanvas: null });
    } catch (error) {
      console.error('[App] 截图失败', error);
      set({ toast: '拍照失败，请稍后重试' });
    }
  },

  closePhoto: () => set({ photoDataUrl: null, photoCanvas: null }),

  setTourStep: (index, name) => set({ tourStep: { index, name } }),

  showToast: (message) => set({ toast: message }),

  clearToast: () => set({ toast: null }),

  setMobileSheet: (sheet) => set((state) => ({
    mobileSheet: sheet,
    selectedLandmark: state.mobileSheet === 'detail' && sheet !== 'detail' ? null : state.selectedLandmark,
  })),

  toggleMobileMap: () => set((state) => ({ showMobileMap: !state.showMobileMap })),

  toggleDesktopMap: () => set((state) => ({ showDesktopMap: !state.showDesktopMap })),

  syncViewport: (isMobile) => set((state) => {
    if (isMobile) {
      if (state.mobileSheet === 'detail' && !state.selectedLandmark) {
        return { mobileSheet: 'none' };
      }
      if (state.mobileSheet !== 'detail' && state.selectedLandmark) {
        return { selectedLandmark: null };
      }
      return state;
    }
    if (state.mobileSheet !== 'none') {
      return { mobileSheet: 'none' };
    }
    return state;
  }),
}));
