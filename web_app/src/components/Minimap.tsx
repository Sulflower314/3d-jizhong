import { Map, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { CAMPUS_ASSET_REVISION, resolveAssetUrl } from '../engine/assetUrl';
import { useIsMobile } from '../hooks/useIsMobile';
import { useAppStore } from '../store/useAppStore';
import type { Landmark, Pose2D } from '../types';

const DESKTOP_WIDTH = 160;
const DESKTOP_HEIGHT = 199;
const MOBILE_WIDTH = 120;
const MOBILE_HEIGHT = 148;
const UPDATE_INTERVAL_MS = 60;
const MOVE_THRESHOLD_SQUARED = 0.5 ** 2;
const YAW_THRESHOLD = Math.PI / 360;
const INDEX_CONTOUR_STEPS = 5;
const ZONE_COLORS: Record<string, string> = {
  zone_01_heritage_core: '#d9634f',
  zone_02_campus_modern: '#58b08a',
  zone_03_foliage: '#7fbf6a',
};

interface TerrainContours {
  source: string;
  interval: number;
  contours: { elevation: number; points: [x: number, z: number][] }[];
}

function isTerrainContours(data: unknown): data is TerrainContours {
  if (!data || typeof data !== 'object') return false;
  const { source, interval, contours } = data as Partial<TerrainContours>;
  return typeof source === 'string' && typeof interval === 'number' && Number.isFinite(interval) && interval > 0
    && Array.isArray(contours) && contours.length > 0
    && contours.every((line) => line && Number.isFinite(line.elevation)
      && Array.isArray(line.points) && line.points.length >= 2
      && line.points.every((point) => Array.isArray(point) && point.length === 2 && point.every(Number.isFinite)));
}

/** 右下角 2D 校园俯视小地图：地标点 + 实时玩家位置与朝向扇形，点击地标一键传送 */
export function Minimap() {
  const isMobile = useIsMobile();
  const mode = useAppStore((state) => state.mode);
  const showMobileMap = useAppStore((state) => state.showMobileMap);
  const toggleMobileMap = useAppStore((state) => state.toggleMobileMap);
  const showDesktopMap = useAppStore((state) => state.showDesktopMap);
  const toggleDesktopMap = useAppStore((state) => state.toggleDesktopMap);
  const mapVisible = isMobile ? showMobileMap : showDesktopMap;
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const bounds = useAppStore((state) => state.worldBounds);
  const landmarks = useAppStore((state) => state.landmarks);
  const engine = useAppStore((state) => state.engine);
  const selectedId = useAppStore((state) => state.selectedLandmark?.id ?? null);
  const [mapImage, setMapImage] = useState<HTMLImageElement | null>(null);
  const [showContours, setShowContours] = useState(false);
  const [terrainContours, setTerrainContours] = useState<TerrainContours | null>(null);
  const [contoursError, setContoursError] = useState(false);
  const visibleContours = showContours ? terrainContours : null;

  const normalWidth = isMobile ? MOBILE_WIDTH : DESKTOP_WIDTH;
  const normalHeight = isMobile ? MOBILE_HEIGHT : DESKTOP_HEIGHT;
  const aspect = bounds && (bounds.max[0] - bounds.min[0]) / (bounds.max[2] - bounds.min[2]);
  const validAspect = aspect && Number.isFinite(aspect) && aspect > 0 ? aspect : normalWidth / normalHeight;
  const height = Math.min(isMobile ? 182 : 244, Math.round(normalWidth / validAspect));
  const width = Math.round(height * validAspect);
  const loadMap = mapVisible && bounds !== null;

  useEffect(() => {
    if (!loadMap || mapImage) return;
    const image = new Image();
    image.onload = () => setMapImage(image);
    image.src = resolveAssetUrl(`assets/minimap_bg.png?rev=${CAMPUS_ASSET_REVISION}`);
    return () => {
      image.onload = null;
    };
  }, [loadMap, mapImage]);

  useEffect(() => {
    if (!mapVisible || !showContours || terrainContours) return;
    const controller = new AbortController();
    fetch(resolveAssetUrl(`assets/terrain_contours.json?rev=${CAMPUS_ASSET_REVISION}`), { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data: unknown = await response.json();
        if (!isTerrainContours(data)) throw new Error('等高线数据格式错误');
        if (!controller.signal.aborted) setTerrainContours(data);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setShowContours(false);
        setContoursError(true);
      });
    return () => controller.abort();
  }, [mapVisible, showContours, terrainContours]);

  const projection = useMemo(() => {
    if (!bounds) return null;
    const minX = bounds.min[0];
    const minZ = bounds.min[2];
    const sizeX = bounds.max[0] - bounds.min[0];
    const sizeZ = bounds.max[2] - bounds.min[2];
    if (sizeX <= 0 || sizeZ <= 0) return null;
    const scaleX = width / sizeX;
    const scaleZ = height / sizeZ;
    return {
      toX: (x: number) => (x - minX) * scaleX,
      toY: (z: number) => (z - minZ) * scaleZ,
      heading: (yaw: number) => Math.atan2(-Math.cos(yaw) * scaleZ, -Math.sin(yaw) * scaleX),
      bearing: ([x, z]: [number, number]) => Math.atan2(z * scaleZ, x * scaleX),
    };
  }, [bounds, width, height]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!mapVisible || !canvas || !projection) return;
    const context = canvas.getContext('2d');
    const background = document.createElement('canvas');
    const mapContext = background.getContext('2d');
    if (!context || !mapContext) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    background.width = canvas.width = Math.round(width * dpr);
    background.height = canvas.height = Math.round(height * dpr);
    const pixelScaleX = canvas.width / width;
    const pixelScaleY = canvas.height / height;
    mapContext.setTransform(pixelScaleX, 0, 0, pixelScaleY, 0, 0);

    // PNG 四边和地标共用 world_bounds，无留白或裁切。
    if (mapImage) mapContext.drawImage(mapImage, 0, 0, width, height);
    mapContext.fillStyle = mapImage ? 'rgba(20, 49, 42, 0.15)' : '#111a29';
    mapContext.fillRect(0, 0, width, height);
    if (!mapImage) {
      mapContext.strokeStyle = 'rgba(230, 207, 156, 0.12)';
      mapContext.lineWidth = 1;
      mapContext.beginPath();
      for (let x = 16.5; x < width; x += 16) {
        mapContext.moveTo(x, 0);
        mapContext.lineTo(x, height);
      }
      for (let y = 16.5; y < height; y += 16) {
        mapContext.moveTo(0, y);
        mapContext.lineTo(width, y);
      }
      mapContext.stroke();
    }
    mapContext.strokeStyle = 'rgba(201, 162, 90, 0.45)';
    mapContext.lineWidth = 1;
    mapContext.strokeRect(0.5, 0.5, width - 1, height - 1);

    const outline = bounds?.campus_outline;
    if (outline && outline.length >= 3) {
      mapContext.save();
      mapContext.setLineDash([3, 2]);
      mapContext.strokeStyle = '#e8dbad';
      mapContext.lineWidth = 1;
      mapContext.beginPath();
      mapContext.moveTo(projection.toX(outline[0][0]), projection.toY(outline[0][1]));
      for (const [x, z] of outline.slice(1)) {
        mapContext.lineTo(projection.toX(x), projection.toY(z));
      }
      mapContext.closePath();
      mapContext.stroke();
      mapContext.restore();
    }

    // 中轴线（牌坊 → 逸仙堂）
    const gate = landmarks.find((item) => item.id === 'gate_paifang');
    const hall = landmarks.find((item) => item.id === 'yixiantang');
    if (!mapImage && gate && hall) {
      mapContext.strokeStyle = 'rgba(230, 207, 156, 0.35)';
      mapContext.setLineDash([3, 3]);
      mapContext.beginPath();
      mapContext.moveTo(projection.toX(gate.position[0]), projection.toY(gate.position[2]));
      mapContext.lineTo(projection.toX(hall.position[0]), projection.toY(hall.position[2]));
      mapContext.stroke();
      mapContext.setLineDash([]);
    }

    if (visibleContours) {
      const minorPath = new Path2D();
      const indexPath = new Path2D();
      for (const { elevation, points } of visibleContours.contours) {
        const level = elevation / (visibleContours.interval * INDEX_CONTOUR_STEPS);
        const path = Math.abs(level - Math.round(level)) < 1e-6 ? indexPath : minorPath;
        path.moveTo(projection.toX(points[0][0]), projection.toY(points[0][1]));
        for (let i = 1; i < points.length; i += 1) {
          const [x, z] = points[i];
          path.lineTo(projection.toX(x), projection.toY(z));
        }
      }
      mapContext.lineJoin = 'round';
      mapContext.strokeStyle = 'rgba(161, 223, 212, 0.88)';
      mapContext.lineWidth = 0.55;
      mapContext.stroke(minorPath);
      mapContext.strokeStyle = 'rgba(15, 46, 43, 0.7)';
      mapContext.lineWidth = 1.8;
      mapContext.stroke(indexPath);
      mapContext.strokeStyle = '#ffe0a1';
      mapContext.lineWidth = 0.95;
      mapContext.stroke(indexPath);
    }

    for (const landmark of landmarks) {
      const x = projection.toX(landmark.position[0]);
      const y = projection.toY(landmark.position[2]);
      const isSelected = landmark.id === selectedId;
      mapContext.beginPath();
      mapContext.arc(x, y, isSelected ? 4 : 2.4, 0, Math.PI * 2);
      mapContext.fillStyle = ZONE_COLORS[landmark.zone] ?? '#e6cf9c';
      mapContext.fill();
      mapContext.strokeStyle = 'rgba(10, 16, 28, 0.92)';
      mapContext.lineWidth = 1;
      mapContext.stroke();
      if (isSelected) {
        mapContext.strokeStyle = '#f6efe2';
        mapContext.lineWidth = 1.2;
        mapContext.beginPath();
        mapContext.arc(x, y, 6.5, 0, Math.PI * 2);
        mapContext.stroke();
      }
    }

    mapContext.fillStyle = '#f6efe2';
    mapContext.strokeStyle = '#111a29';
    mapContext.font = '10px serif';
    mapContext.textAlign = 'center';
    mapContext.lineWidth = 2;
    const northX = bounds?.north_direction ? width - 12 : width / 2;
    mapContext.strokeText('北', northX, 12);
    mapContext.fillText('北', northX, 12);
    if (bounds?.north_direction) {
      mapContext.save();
      mapContext.translate(northX, 20);
      mapContext.rotate(projection.bearing(bounds.north_direction));
      mapContext.beginPath();
      mapContext.moveTo(6, 0);
      mapContext.lineTo(-4, 3);
      mapContext.lineTo(-2, 0);
      mapContext.lineTo(-4, -3);
      mapContext.closePath();
      mapContext.stroke();
      mapContext.fill();
      mapContext.restore();
    }

    let lastPose: Pose2D | null | undefined;
    const draw = () => {
      const pose = engine?.getPose() ?? null;
      if (lastPose === null && pose === null) return;
      if (lastPose && pose) {
        const dx = pose.x - lastPose.x;
        const dz = pose.z - lastPose.z;
        const yaw = Math.abs(pose.yaw - lastPose.yaw) % (Math.PI * 2);
        if (dx * dx + dz * dz < MOVE_THRESHOLD_SQUARED &&
            Math.min(yaw, Math.PI * 2 - yaw) < YAW_THRESHOLD) return;
      }
      lastPose = pose;

      context.setTransform(1, 0, 0, 1, 0, 0);
      context.clearRect(0, 0, canvas.width, canvas.height);
      context.drawImage(background, 0, 0);
      context.setTransform(pixelScaleX, 0, 0, pixelScaleY, 0, 0);

      // 玩家位置与朝向扇形
      if (pose) {
        const px = Math.min(Math.max(projection.toX(pose.x), 0), width);
        const py = Math.min(Math.max(projection.toY(pose.z), 0), height);
        const angle = projection.heading(pose.yaw);

        context.fillStyle = 'rgba(255, 214, 130, 0.28)';
        context.beginPath();
        context.moveTo(px, py);
        context.arc(px, py, 18, angle - 0.5, angle + 0.5);
        context.closePath();
        context.fill();

        context.fillStyle = '#ffd682';
        context.save();
        context.translate(px, py);
        context.rotate(angle);
        context.beginPath();
        context.moveTo(6, 0);
        context.lineTo(-4, 3.5);
        context.lineTo(-2, 0);
        context.lineTo(-4, -3.5);
        context.closePath();
        context.fill();
        context.strokeStyle = 'rgba(20, 26, 36, 0.9)';
        context.lineWidth = 1;
        context.stroke();
        context.restore();
      }
    };

    draw();
    if (!engine) return;
    const timer = window.setInterval(draw, UPDATE_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [projection, bounds, landmarks, engine, selectedId, width, height, mapVisible, mapImage, visibleContours]);

  const handleClick = (event: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas || !projection) return;

    const rect = canvas.getBoundingClientRect();
    const clickX = ((event.clientX - rect.left) / rect.width) * width;
    const clickY = ((event.clientY - rect.top) / rect.height) * height;

    let nearest: Landmark | null = null;
    let nearestDistance = Number.POSITIVE_INFINITY;
    for (const landmark of landmarks) {
      const dx = projection.toX(landmark.position[0]) - clickX;
      const dy = projection.toY(landmark.position[2]) - clickY;
      const distance = Math.hypot(dx, dy);
      if (distance < nearestDistance) {
        nearestDistance = distance;
        nearest = landmark;
      }
    }

    if (nearest && nearestDistance <= 16) {
      const store = useAppStore.getState();
      store.selectLandmark(nearest);
      if (isMobile) store.setMobileSheet('detail');
    }
  };

  if (!bounds || !mapVisible) return null;

  const contourStatus = contoursError ? '加载失败，点按等高线重试'
    : visibleContours ? `等高距 ${visibleContours.interval} 米`
    : showContours ? '正在加载等高线…' : null;

  const mobileWalk = isMobile && mode === 'walk';

  return (
    <section
      aria-label="校园小地图"
      className={`jz-touch-none fixed z-20 overflow-hidden rounded-2xl border border-jz-gold/25 bg-slate-950/75 p-1.5 text-jz-paper shadow-glass backdrop-blur-md ${
        isMobile
          ? mobileWalk
            ? 'right-2.5 bottom-[calc(env(safe-area-inset-bottom,0px)+132px)]'
            : 'right-2.5 bottom-[calc(env(safe-area-inset-bottom,0px)+60px)]'
          : 'right-4 bottom-4'
      }`}
    >
      <div className="mb-1 flex items-center justify-between gap-1 px-1 text-[11px] text-jz-goldlight">
        <span className="flex items-center gap-1 font-medium" aria-hidden="true">
          <Map size={12} />
          {!isMobile ? <span>小地图</span> : null}
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            aria-pressed={showContours}
            onClick={() => {
              setContoursError(false);
              setShowContours((active) => !active);
            }}
            className={`rounded-md border px-1.5 py-0.5 text-[10px] transition ${
              showContours
                ? 'border-jz-gold/60 bg-jz-red/85 text-jz-paper'
                : 'border-jz-gold/20 bg-slate-900/70 text-slate-300 hover:border-jz-gold/45 hover:text-jz-goldlight'
            }`}
          >
            等高线
          </button>
          <button
            type="button"
            onClick={isMobile ? toggleMobileMap : toggleDesktopMap}
            aria-label={isMobile ? '关闭小地图' : '收起小地图'}
            title={isMobile ? '关闭小地图' : '收起小地图'}
            className="flex h-5 w-5 items-center justify-center rounded-md border border-jz-gold/20 bg-slate-900/70 text-slate-300 transition hover:border-jz-gold/45 hover:text-jz-goldlight"
          >
            <X size={12} aria-hidden="true" />
          </button>
        </div>
      </div>
      <canvas
        ref={canvasRef}
        onClick={handleClick}
        style={{ width, aspectRatio: `${width} / ${height}` }}
        className={`block cursor-pointer rounded-xl ${
          isMobile
            ? mobileWalk
              ? '[@media(max-height:460px)]:max-h-[calc(100dvh-env(safe-area-inset-top,0px)-env(safe-area-inset-bottom,0px)-236px)] [@media(max-height:460px)]:w-auto'
              : '[@media(max-height:460px)]:max-h-[calc(100dvh-env(safe-area-inset-top,0px)-env(safe-area-inset-bottom,0px)-170px)] [@media(max-height:460px)]:w-auto'
            : ''
        }`}
        title="点击地标点飞抵"
      />
      {contourStatus ? (
        <p className="mt-1 text-center text-[10px] text-slate-300/90" role="status" title={visibleContours?.source}>
          {contourStatus}
        </p>
      ) : null}
    </section>
  );
}
