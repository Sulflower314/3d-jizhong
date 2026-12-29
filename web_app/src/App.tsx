import { lazy, Suspense, useEffect, useRef } from 'react';
import { FloatingLabels } from './components/FloatingLabels';
import { LoadingScreen } from './components/LoadingScreen';
import { MobileControls } from './components/MobileControls';
import { ModeSwitcher } from './components/ModeSwitcher';
import { TopBar } from './components/TopBar';
import { WalkHints } from './components/WalkHints';
import { WorldEngine } from './engine/WorldEngine';
import { detectMobile, useIsMobile } from './hooks/useIsMobile';
import { emitFps, useAppStore } from './store/useAppStore';

// 非首屏重组件延迟加载，进一步压缩首屏 JS 体积
const LandmarkSidebar = lazy(() =>
  import('./components/LandmarkSidebar').then((mod) => ({ default: mod.LandmarkSidebar })),
);
const LandmarkCard = lazy(() =>
  import('./components/LandmarkCard').then((mod) => ({ default: mod.LandmarkCard })),
);
const Minimap = lazy(() =>
  import('./components/Minimap').then((mod) => ({ default: mod.Minimap })),
);
const PhotoFrameModal = lazy(() =>
  import('./components/PhotoFrameModal').then((mod) => ({ default: mod.PhotoFrameModal })),
);

export default function App() {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const isMobile = useIsMobile();
  const prevIsMobileRef = useRef(isMobile);
  const phase = useAppStore((state) => state.phase);
  const toast = useAppStore((state) => state.toast);
  const engine = useAppStore((state) => state.engine);
  const audioEnabled = useAppStore((state) => state.audioEnabled);
  const selectedLandmark = useAppStore((state) => state.selectedLandmark);
  const webglContextLost = useAppStore((state) => state.webglContextLost);
  const physicsLoading = useAppStore((state) => state.physicsLoading);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let disposed = false;

    const worldEngine = new WorldEngine(container, {
      onProgress: (progress, label, loadedBytes, totalBytes) => {
        if (disposed) return;
        useAppStore.getState().setProgress(progress * 100, label, loadedBytes, totalBytes);
      },
      onBackgroundProgress: (progress, label, loadedTiles, totalTiles) => {
        if (disposed) return;
        useAppStore.getState().setBackgroundProgress(progress, label, loadedTiles, totalTiles);
      },
      onPhysicsLoading: (loading) => {
        if (disposed) return;
        useAppStore.getState().setPhysicsLoading(loading);
      },
      onContextLost: (lost) => {
        if (disposed) return;
        useAppStore.getState().setWebglContextLost(lost);
      },
      onManifestLoaded: (manifest) => {
        if (disposed) return;
        useAppStore.getState().setManifest(manifest);
      },
      onLandmarkSelect: (landmark) => {
        if (disposed) return;
        const store = useAppStore.getState();
        store.selectLandmark(landmark, { fly: false });
        if (detectMobile()) store.setMobileSheet('detail');
      },
      onReady: () => {
        if (disposed) return;
        const data = worldEngine.getData();
        const store = useAppStore.getState();
        if (data) {
          store.setLandmarks(data.landmarks, data.world_bounds);
        }
        const manifest = worldEngine.getManifest?.() ?? null;
        if (manifest) {
          store.setManifest(manifest);
        }
        store.setZoneStatus('zone_01_heritage_core', 'ready');
        store.setReady();
      },
      onError: (message) => {
        if (disposed) return;
        useAppStore.getState().setError(message);
      },
      onZoneStatus: (zone, status) => {
        if (disposed) return;
        useAppStore.getState().setZoneStatus(zone, status);
      },
      onFps: (fps) => {
        if (disposed) return;
        emitFps(fps);
      },
      onModeChange: (mode) => {
        if (disposed) return;
        useAppStore.getState().applyModeFromEngine(mode);
      },
      onTourStep: (index, name) => {
        if (disposed) return;
        useAppStore.getState().setTourStep(index, name);
      },
    });

    const store = useAppStore.getState();
    worldEngine.setQualityPreset(store.qualityPreset);
    store.setEngine(worldEngine);
    worldEngine.init().catch((error) => {
      if (disposed) return;
      console.error('[App] 引擎初始化失败', error);
    });

    return () => {
      disposed = true;
      useAppStore.getState().setEngine(null);
      worldEngine.dispose();
    };
  }, []);

  useEffect(() => {
    if (prevIsMobileRef.current !== isMobile) {
      prevIsMobileRef.current = isMobile;
      useAppStore.getState().syncViewport(isMobile);
    }
  }, [isMobile]);

  useEffect(() => {
    engine?.setAudioEnabled(audioEnabled);
  }, [engine, audioEnabled]);

  useEffect(() => {
    engine?.setSelectedLandmark(selectedLandmark);
  }, [engine, selectedLandmark]);

  useEffect(() => {
    if (phase !== 'ready' || engine?.isMobile) return;

    const handleShortcut = (event: KeyboardEvent) => {
      if (
        event.repeat ||
        event.isComposing ||
        event.defaultPrevented ||
        event.altKey ||
        event.ctrlKey ||
        event.metaKey
      ) {
        return;
      }
      const target = event.target;
      if (
        target instanceof HTMLElement &&
        (target.isContentEditable || target.closest('input, textarea, select, [role="textbox"]'))
      ) {
        return;
      }

      const store = useAppStore.getState();
      switch (event.key.toLowerCase()) {
        case '1':
          store.setMode('walk');
          break;
        case '2':
          store.setMode('orbit');
          break;
        case '3':
          store.setMode('tour');
          break;
        case 'm':
          store.toggleAudio();
          break;
        case 'l':
          store.toggleLabels();
          break;
        case 'r':
          store.resetToGate();
          break;
        case 'escape':
          if (store.photoCanvas || store.photoDataUrl) store.closePhoto();
          else if (store.selectedLandmark) store.clearSelection();
          else return;
          break;
        default:
          return;
      }
      event.preventDefault();
    };

    window.addEventListener('keydown', handleShortcut);
    return () => window.removeEventListener('keydown', handleShortcut);
  }, [engine, phase]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => {
      useAppStore.getState().clearToast();
    }, 3200);
    return () => window.clearTimeout(timer);
  }, [toast]);

  return (
    <div className="relative h-full w-full overflow-hidden bg-[#0b1220]">
      <main ref={containerRef} aria-label="三维校园" className="absolute inset-0" />

      {phase === 'ready' ? (
        <>
          <FloatingLabels />
          <TopBar />
          <Suspense fallback={null}>
            <LandmarkSidebar />
            <LandmarkCard />
            <Minimap />
            <PhotoFrameModal />
          </Suspense>
          <MobileControls />
          <WalkHints />
          <ModeSwitcher />
        </>
      ) : null}

      <LoadingScreen />

      {phase === 'ready' && physicsLoading ? (
        <div
          role="status"
          aria-live="polite"
          className="pointer-events-none fixed left-1/2 top-16 z-50 flex -translate-x-1/2 items-center gap-2 rounded-full border border-jz-gold/35 bg-slate-950/85 px-3.5 py-1.5 text-xs tracking-wider text-jz-goldlight shadow-glass"
        >
          <span className="h-3 w-3 animate-spin rounded-full border border-jz-gold border-t-transparent" />
          <span>正在准备步行地面数据…</span>
        </div>
      ) : null}

      {toast ? (
        <div
          role="status"
          aria-live="polite"
          className="pointer-events-none fixed left-1/2 top-24 z-50 -translate-x-1/2 rounded-full border border-jz-gold/40 bg-slate-950/85 px-4 py-2 text-xs tracking-wider text-jz-goldlight shadow-glass"
        >
          {toast}
        </div>
      ) : null}

      {webglContextLost ? (
        <div
          role="alert"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 px-6 backdrop-blur-sm"
        >
          <div className="glass-panel w-full max-w-sm rounded-2xl p-6 text-center">
            <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-jz-gold border-t-transparent" />
            <p className="font-serif text-base font-semibold tracking-[0.2em] text-jz-paper">
              3D 渲染上下文正在恢复
            </p>
            <p className="mt-2 text-xs leading-relaxed text-slate-300">
              设备切换后台或显存回收导致画布短暂中断，通常数秒内自动恢复。
            </p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-4 inline-flex items-center justify-center rounded-full bg-gradient-to-r from-jz-gold to-jz-goldlight px-4 py-2 text-xs font-medium tracking-wider text-jz-ink transition hover:brightness-110 active:scale-95"
            >
              手动刷新页面
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
