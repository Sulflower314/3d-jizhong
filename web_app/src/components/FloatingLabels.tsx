import { useEffect, useRef } from 'react';
import { useIsMobile } from '../hooks/useIsMobile';
import { useAppStore } from '../store/useAppStore';
import type { PlayerMode } from '../types';

const FALLBACK_INTERVAL_MS = 60;

/** 不同模式下的标签淡出距离（米）：[完全可见上限, 完全淡出下限] */
const FADE_RANGE: Record<PlayerMode, [number, number]> = {
  walk: [140, 460],
  tour: [280, 900],
  orbit: [620, 1800],
};

interface LabelBounds {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

interface LabelSize {
  w: number;
  h: number;
}

/** 优先保留选中和较近的地标，避免投影后的标签互相遮挡；rAF 帧同步 + ResizeObserver 尺寸缓存零 Forced Reflow */
export function FloatingLabels() {
  const isMobile = useIsMobile();
  const landmarks = useAppStore((state) => state.landmarks);
  const showLabels = useAppStore((state) => state.showLabels);
  const engine = useAppStore((state) => state.engine);
  const mode = useAppStore((state) => state.mode);
  const selectedId = useAppStore((state) => state.selectedLandmark?.id ?? null);
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const sizesRef = useRef<Map<string, LabelSize>>(new Map());
  const viewportRef = useRef({
    width: typeof document !== 'undefined' ? document.documentElement.clientWidth : 1280,
    height: typeof document !== 'undefined' ? document.documentElement.clientHeight : 720,
  });

  // 挂载/字号变化时用 ResizeObserver 维护尺寸缓存，彻底消除每帧读取 offsetWidth/offsetHeight
  useEffect(() => {
    if (!showLabels || landmarks.length === 0) return;

    const sizes = sizesRef.current;
    sizes.clear();

    const measureAll = () => {
      for (let i = 0; i < landmarks.length; i += 1) {
        const el = refs.current[i];
        if (!el) continue;
        sizes.set(landmarks[i].id, { w: el.offsetWidth, h: el.offsetHeight });
      }
    };
    measureAll();

    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver((entries) => {
        for (const entry of entries) {
          const target = entry.target as HTMLElement;
          const id = target.dataset.landmarkId;
          if (!id) continue;
          const box = entry.borderBoxSize?.[0];
          if (box) {
            sizes.set(id, { w: box.inlineSize, h: box.blockSize });
          } else {
            sizes.set(id, {
              w: entry.contentRect.width,
              h: entry.contentRect.height,
            });
          }
        }
      });
      for (let i = 0; i < landmarks.length; i += 1) {
        const el = refs.current[i];
        if (el) observer.observe(el);
      }
    }

    const onResize = () => {
      viewportRef.current.width = document.documentElement.clientWidth;
      viewportRef.current.height = document.documentElement.clientHeight;
    };
    onResize();
    window.addEventListener('resize', onResize, { passive: true });

    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', onResize);
    };
  }, [showLabels, landmarks, isMobile]);

  useEffect(() => {
    if (!engine || !showLabels) return;

    const [fullDistance, fadeDistance] = FADE_RANGE[mode];
    const maxLabels = isMobile ? 5 : 12;
    const halfGap = (isMobile ? 12 : 10) / 2;

    const tick = (includeCached = false) => {
      const projected = engine.getProjectedLandmarks(includeCached);
      if (!projected) return;
      const { width: viewportWidth, height: viewportHeight } = viewportRef.current;
      const sizes = sizesRef.current;
      const candidates = [];

      for (let i = 0; i < projected.length; i += 1) {
        const element = refs.current[i];
        const item = projected[i];
        if (!element || !item.visible) continue;

        const active = item.id === selectedId;
        const opacity =
          active || item.distance <= fullDistance
            ? 1
            : 1 - (item.distance - fullDistance) / (fadeDistance - fullDistance);
        if (opacity < 0.01) continue;

        let size = sizes.get(item.id);
        if (!size || size.w === 0) {
          size = { w: element.offsetWidth, h: element.offsetHeight };
          sizes.set(item.id, size);
        }

        const halfWidth = size.w / 2;
        const left = item.x - halfWidth;
        const right = item.x + halfWidth;
        const top = item.y - size.h;
        const bottom = item.y;
        if (right <= 0 || left >= viewportWidth || bottom <= 0 || top >= viewportHeight) continue;

        candidates.push({
          element,
          item,
          active,
          opacity,
          bounds: {
            left: left - halfGap,
            right: right + halfGap,
            top: top - halfGap,
            bottom: bottom + halfGap,
          },
        });
      }

      candidates.sort(
        (a, b) => Number(b.active) - Number(a.active) || a.item.distance - b.item.distance,
      );
      const placed: LabelBounds[] = [];
      const shown = new Set<HTMLButtonElement>();
      for (const { element, item, opacity, bounds } of candidates) {
        if (placed.length >= maxLabels) break;
        if (
          placed.some(
            (other) =>
              bounds.left < other.right &&
              bounds.right > other.left &&
              bounds.top < other.bottom &&
              bounds.bottom > other.top,
          )
        ) {
          continue;
        }

        placed.push(bounds);
        shown.add(element);
        const style = element.style;
        const transform = `translate3d(${item.x}px, ${item.y}px, 0px) translate(-50%, -100%)`;
        const alpha = String(Math.round(opacity * 100) / 100);
        const pointerEvents = opacity > 0.4 ? 'auto' : 'none';
        if (style.transform !== transform) style.transform = transform;
        if (style.opacity !== alpha) style.opacity = alpha;
        if (style.visibility !== 'visible') style.visibility = 'visible';
        if (style.pointerEvents !== pointerEvents) style.pointerEvents = pointerEvents;
      }

      for (const element of refs.current) {
        if (!element || shown.has(element)) continue;
        if (element.style.visibility !== 'hidden') element.style.visibility = 'hidden';
        if (element.style.pointerEvents !== 'none') element.style.pointerEvents = 'none';
      }
    };

    tick(true);

    if (typeof engine.addFrameListener === 'function') {
      return engine.addFrameListener((moved) => {
        if (moved) tick(false);
      });
    }

    const timer = window.setInterval(() => tick(false), FALLBACK_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [engine, showLabels, mode, landmarks, isMobile, selectedId]);

  if (!showLabels || landmarks.length === 0) return null;

  return (
    <div className="pointer-events-none fixed inset-0 z-10 overflow-hidden">
      {landmarks.map((landmark, index) => {
        const active = landmark.id === selectedId;
        return (
          <button
            key={landmark.id}
            data-landmark-id={landmark.id}
            ref={(element) => {
              refs.current[index] = element;
            }}
            type="button"
            onClick={() => {
              useAppStore.getState().selectLandmark(landmark);
              if (isMobile) useAppStore.getState().setMobileSheet('detail');
            }}
            style={{
              opacity: 0,
              visibility: 'hidden',
              pointerEvents: 'none',
              willChange: 'transform',
              contain: 'layout style',
            }}
            className={`absolute left-0 top-0 whitespace-nowrap rounded-full border transition-colors ${
              isMobile ? 'px-1.5 py-[1px] text-[10px]' : 'px-2.5 py-0.5 text-[11px]'
            } tracking-wider ${
              active
                ? 'border-jz-gold bg-jz-red/95 text-jz-paper shadow-sm'
                : 'border-jz-gold/45 bg-slate-950/88 text-jz-goldlight hover:border-jz-gold'
            }`}
          >
            {landmark.name}
          </button>
        );
      })}
    </div>
  );
}
