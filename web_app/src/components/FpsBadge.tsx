import { useEffect, useRef } from 'react';
import { getLatestFps, subscribeFps } from '../store/useAppStore';

interface FpsBadgeProps {
  className?: string;
}

/** 独立瞬态 FPS 显示组件：通过 pub/sub 直接写 DOM，彻底避免触发 TopBar 重渲染 */
export function FpsBadge({ className = '' }: FpsBadgeProps) {
  const spanRef = useRef<HTMLSpanElement | null>(null);

  useEffect(() => {
    const update = (fps: number) => {
      if (spanRef.current) {
        spanRef.current.textContent = fps > 0 ? `${fps} FPS` : '-- FPS';
      }
    };
    update(getLatestFps());
    return subscribeFps(update);
  }, []);

  return (
    <span ref={spanRef} className={className}>
      -- FPS
    </span>
  );
}
