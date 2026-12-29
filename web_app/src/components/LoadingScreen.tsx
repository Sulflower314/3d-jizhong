import { Compass, Footprints, MapPin, Sparkles } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useIsMobile } from '../hooks/useIsMobile';
import { useAppStore } from '../store/useAppStore';

const BYTES_PER_MB = 1_000_000;

const TIPS = [
  {
    icon: Footprints,
    title: '校园漫步',
    text: 'W A S D / 方向键移动 · Shift 奔跑 · 空格跳跃 · 按住鼠标拖拽旋转视角',
  },
  {
    icon: Compass,
    title: '鸟瞰沙盘',
    text: '左键拖拽旋转 · 右键拖拽平移 · 滚轮缩放，俯瞰全校三级台地中轴',
  },
  {
    icon: MapPin,
    title: '地标飞抵',
    text: '点击左侧 66 处纪中地标或右下角小地图，一键飞抵 / 传送',
  },
  {
    icon: Sparkles,
    title: '明信片打卡',
    text: '底部「明信片拍照打卡」可合成「翠亨记忆 1934」复古相框并下载',
  },
];

const MOBILE_TIPS = [
  {
    icon: Footprints,
    title: '校园漫步',
    text: '左下摇杆前后左右移动 · 推到外圈自动疾跑 · 右下键跳跃与回正视角',
  },
  {
    icon: Compass,
    title: '自由环顾',
    text: '右半屏单指滑动环顾四周，可边推摇杆边转头看逸仙堂',
  },
  {
    icon: MapPin,
    title: '地标飞抵',
    text: '顶部「地标」打开抽屉选 66 处纪中地标，「地图」可展开小地图',
  },
  {
    icon: Sparkles,
    title: '明信片打卡',
    text: '底部「拍照」合成「翠亨记忆 1934」明信片，长按或点按钮保存',
  },
];

interface DisplayProgress {
  percent: number;
  label: string;
  loadedBytes: number;
  totalBytes: number;
}

/** 国风雅致开场加载页：rAF 合并进度更新 + scaleX 纯合成器进度条 */
export function LoadingScreen() {
  const isMobile = useIsMobile();
  const phase = useAppStore((state) => state.phase);
  const errorMessage = useAppStore((state) => state.errorMessage);
  const [display, setDisplay] = useState<DisplayProgress>(() => {
    const s = useAppStore.getState();
    return {
      percent: Math.min(100, Math.max(0, Math.round(s.progress))),
      label: s.loadLabel,
      loadedBytes: s.loadedBytes,
      totalBytes: s.totalBytes,
    };
  });
  const rafRef = useRef<number | null>(null);

  useEffect(() => {
    if (phase === 'ready') return;

    const flush = () => {
      rafRef.current = null;
      const s = useAppStore.getState();
      const percent = Math.min(100, Math.max(0, Math.round(s.progress)));
      setDisplay((prev) => {
        if (
          prev.percent === percent &&
          prev.label === s.loadLabel &&
          prev.loadedBytes === s.loadedBytes &&
          prev.totalBytes === s.totalBytes
        ) {
          return prev;
        }
        return {
          percent,
          label: s.loadLabel,
          loadedBytes: s.loadedBytes,
          totalBytes: s.totalBytes,
        };
      });
    };

    const unsubscribe = useAppStore.subscribe(() => {
      if (rafRef.current === null) {
        rafRef.current = window.requestAnimationFrame(flush);
      }
    });
    flush();

    return () => {
      unsubscribe();
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [phase]);

  if (phase === 'ready') return null;

  const { percent, label, loadedBytes, totalBytes } = display;
  const download =
    totalBytes > 0
      ? `（${(loadedBytes / BYTES_PER_MB).toFixed(1)} / ${(totalBytes / BYTES_PER_MB).toFixed(1)} MB）`
      : '';

  return (
    <div className="fixed inset-0 z-50 flex flex-col items-center justify-center overflow-hidden bg-[#0b1220] text-slate-100">
      {/* 背景：山水意象渐变 + 细金线 */}
      <div
        className="pointer-events-none absolute inset-0 opacity-90"
        style={{
          background:
            'radial-gradient(120% 80% at 50% 0%, rgba(143,47,34,0.35) 0%, rgba(11,18,32,0) 60%), radial-gradient(90% 70% at 50% 100%, rgba(46,107,80,0.35) 0%, rgba(11,18,32,0) 65%)',
        }}
      />
      <div className="pointer-events-none absolute inset-x-0 top-10 mx-auto h-px w-2/3 bg-gradient-to-r from-transparent via-jz-gold/40 to-transparent" />
      <div className="pointer-events-none absolute inset-x-0 bottom-10 mx-auto h-px w-2/3 bg-gradient-to-r from-transparent via-jz-gold/40 to-transparent" />

      <div className="relative z-10 flex w-full max-w-2xl flex-col items-center px-6">
        <div className="mb-3 flex items-center gap-3 text-xs tracking-[0.5em] text-jz-goldlight/80">
          <span className="h-px w-10 bg-jz-gold/50" />
          <span>翠亨 · 1934</span>
          <span className="h-px w-10 bg-jz-gold/50" />
        </div>

        <h1 className="font-serif text-3xl font-semibold tracking-[0.18em] text-jz-paper sm:text-4xl">
          中山纪念中学
        </h1>
        <p className="mt-3 font-kai text-lg tracking-[0.3em] text-jz-goldlight sm:text-xl">
          翠亨 3D 校园漫游
        </p>

        {phase === 'error' ? (
          <div
            role="alert"
            className="mt-10 w-full rounded-xl border border-red-400/40 bg-red-950/40 p-5 text-sm text-red-100"
          >
            <p className="font-medium">加载失败</p>
            <p className="mt-2 break-all text-xs text-red-200/90">{errorMessage}</p>
            <p className="mt-3 text-xs text-red-200/70">
              移动端弱网或切换网络时可能中断，请点击重试。
            </p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-4 rounded-lg bg-jz-gold/90 px-4 py-2 text-xs font-medium text-slate-950 active:scale-95"
            >
              重新加载
            </button>
          </div>
        ) : (
          <>
            <div className="mt-10 w-full">
              <div className="flex items-baseline justify-between gap-2 text-xs text-slate-300">
                <span className="tracking-widest">
                  {label}
                  <span className="whitespace-nowrap">{download}</span>
                </span>
                <span className="shrink-0 font-mono text-sm text-jz-goldlight">{percent}%</span>
              </div>
              <div
                role="progressbar"
                aria-label="模型加载进度"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={percent}
                aria-valuetext={`${percent}%`}
                className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-slate-800/80"
              >
                <div
                  className="h-full w-full origin-left rounded-full bg-gradient-to-r from-jz-red via-jz-gold to-jz-jade transition-transform duration-200 will-change-transform"
                  style={{ transform: `scaleX(${percent / 100})` }}
                />
              </div>
              <p className="mt-3 text-center text-[11px] tracking-widest text-slate-400">
                全校宏观全景就绪后即可秒进漫游，高清建筑细节将在后台流式无缝增强
              </p>
            </div>

            <div className="mt-8 grid w-full grid-cols-1 gap-2.5 sm:grid-cols-2">
              {(isMobile ? MOBILE_TIPS : TIPS).map((tip) => {
                const Icon = tip.icon;
                return (
                  <div
                    key={tip.title}
                    className="flex items-start gap-3 rounded-lg border border-jz-gold/20 bg-slate-900/65 px-3.5 py-2.5"
                  >
                    <Icon className="mt-0.5 h-4 w-4 shrink-0 text-jz-gold" />
                    <div>
                      <p className="text-xs font-medium tracking-widest text-jz-goldlight">
                        {tip.title}
                      </p>
                      <p className="mt-1 text-[11px] leading-relaxed text-slate-300">{tip.text}</p>
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
