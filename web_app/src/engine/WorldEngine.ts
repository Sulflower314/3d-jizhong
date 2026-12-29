import * as THREE from 'three';
import { DRACOLoader } from 'three/examples/jsm/loaders/DRACOLoader.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import type {
  AssetsManifest,
  Landmark,
  LandmarksData,
  PaletteData,
  PlayerMode,
  Pose2D,
  ProjectedLandmark,
  QualityPreset,
  TileEntry,
  TimeOfDayKey,
  ZoneId,
  ZoneStatus,
} from '../types';
import { detectMobile } from '../hooks/useIsMobile';
import { AmbientAudio } from './AmbientAudio';
import { AtmosphereParticles } from './AtmosphereParticles';
import { LandmarkBeacon } from './LandmarkBeacon';
import { NightAccents } from './NightAccents';
import { CampusPaletteMaterial, isPaletteMesh } from './PaletteMaterial';
import { PhysicsWorld } from './PhysicsWorld';
import { PlayerController, type VirtualAction } from './PlayerController';
import { SkyDome } from './SkyDome';
import { TerrainHeightfield } from './TerrainHeightfield';
import { WaterSurface } from './WaterSurface';
import {
  CAMPUS_ASSET_REVISION,
  fetchBinaryWithTimeout,
  fetchJsonWithTimeout,
  resolveAssetUrl,
} from './assetUrl';
import { mergeStaticMeshes } from './mergeUtils';
import {
  DEFAULT_TIME_OF_DAY,
  TIME_OF_DAY_PRESETS,
  copyEnvState,
  createEnvState,
  lerpEnvState,
  presetToState,
  type EnvState,
} from './timeOfDay';

export interface WorldEngineCallbacks {
  onProgress?: (progress: number, label: string, loadedBytes?: number, totalBytes?: number) => void;
  onReady?: () => void;
  onError?: (message: string) => void;
  onLandmarkSelect?: (landmark: Landmark) => void;
  onZoneStatus?: (zone: ZoneId, status: ZoneStatus) => void;
  onFps?: (fps: number) => void;
  onModeChange?: (mode: PlayerMode) => void;
  onTourStep?: (index: number, name: string) => void;
  onBackgroundProgress?: (progress: number, label: string, loadedTiles: number, totalTiles: number) => void;
  onPhysicsLoading?: (loading: boolean) => void;
  onContextLost?: (lost: boolean) => void;
  onManifestLoaded?: (manifest: AssetsManifest) => void;
}

export const ZONE_ASSETS: Record<ZoneId, string> = {
  zone_01_heritage_core: resolveAssetUrl(`assets/zones/zone_01_heritage_core.glb?rev=${CAMPUS_ASSET_REVISION}`),
  zone_02_campus_modern: resolveAssetUrl(`assets/zones/zone_02_campus_modern.glb?rev=${CAMPUS_ASSET_REVISION}`),
  zone_03_foliage: resolveAssetUrl(`assets/zones/zone_03_foliage.glb?rev=${CAMPUS_ASSET_REVISION}`),
};

const MANIFEST_ASSET = resolveAssetUrl('assets/assets-manifest.json');
const COLLIDER_ASSET = resolveAssetUrl(`assets/colliders/campus_collider.glb?rev=${CAMPUS_ASSET_REVISION}`);
const ACADEMIES_ASSET = resolveAssetUrl(`assets/zones/academies_v50.glb?rev=${CAMPUS_ASSET_REVISION}`);
const ACADEMIES_COLLIDER_ASSET = resolveAssetUrl(`assets/colliders/academies_v50_collider.glb?rev=${CAMPUS_ASSET_REVISION}`);
const LANDMARKS_ASSET = resolveAssetUrl(`assets/landmarks.json?rev=${CAMPUS_ASSET_REVISION}`);
const DRACO_PATH = resolveAssetUrl('draco/');

const DOWNLOAD_SIZE_ESTIMATES: Record<string, number> = {
  [ZONE_ASSETS.zone_01_heritage_core]: 15_998_324,
  [COLLIDER_ASSET]: 1_137_628,
  [ACADEMIES_COLLIDER_ASSET]: 1_396_060,
};

const LAKE_SURFACE_LANDMARK_IDS: { pattern: RegExp; landmarkId: string }[] = [
  { pattern: /逸仙湖水面/, landmarkId: 'yixian_lake' },
  { pattern: /心境湖水面/, landmarkId: 'xinjing_lake' },
  { pattern: /兰溪湖水/, landmarkId: 'lanxi_lake' },
];

const LABEL_HEIGHT = 7;
const LABEL_MOVE_THRESHOLD_SQUARED = 0.03 ** 2;
const LABEL_ROTATION_THRESHOLD = Math.cos(THREE.MathUtils.degToRad(0.05) / 2);
const FRAME_MOVE_THRESHOLD_SQUARED = 0.005 ** 2;
const FRAME_ROTATION_THRESHOLD = Math.cos(THREE.MathUtils.degToRad(0.02) / 2);
const TAP_DISTANCE = 6;
const TAP_DURATION = 350;
const LANDMARK_PICK_RADIUS_SQUARED = 38 ** 2;
const ENV_TRANSITION_SECONDS = 2.4;
const TILE_MOUNT_BUDGET_MS = 3.5;
const PIXEL_RATIO_CAPS: Record<QualityPreset, number> = { smooth: 1, balanced: 1.5, ultra: 2 };

const TEXTURE_SLOTS = [
  'map',
  'normalMap',
  'roughnessMap',
  'metalnessMap',
  'aoMap',
  'emissiveMap',
  'alphaMap',
  'bumpMap',
  'lightMap',
  'envMap',
] as const;

interface EmissiveEntry {
  material: THREE.MeshStandardMaterial;
  baseIntensity: number;
  hadEmissive: boolean;
  kind: 'lamp' | 'glass' | 'tail' | 'other';
}

interface PickableEntry {
  mesh: THREE.Mesh;
  worldBox: THREE.Box3;
  zone?: ZoneId;
  lakeLandmarkId?: string;
  ownsGeometry: boolean;
}

interface PendingTileMount {
  tile: TileEntry;
  group: THREE.Object3D;
  textures: THREE.Texture[];
}

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

function isVec3Tuple(value: unknown): value is [number, number, number] {
  return (
    Array.isArray(value) &&
    value.length === 3 &&
    typeof value[0] === 'number' &&
    typeof value[1] === 'number' &&
    typeof value[2] === 'number'
  );
}

function validateLandmarksData(raw: unknown): LandmarksData {
  const data = raw as Partial<LandmarksData> | null;
  if (
    !data ||
    typeof data !== 'object' ||
    !Array.isArray(data.landmarks) ||
    !data.spawn_point ||
    !isVec3Tuple(data.spawn_point.position) ||
    !isVec3Tuple(data.spawn_point.target) ||
    !data.world_bounds ||
    !isVec3Tuple(data.world_bounds.center)
  ) {
    throw new Error('地标清单数据结构校验失败（landmarks.json 格式不完整）');
  }
  return data as LandmarksData;
}

function isValidManifest(raw: unknown): raw is AssetsManifest {
  const manifest = raw as Partial<AssetsManifest> | null;
  return Boolean(
    manifest &&
    typeof manifest === 'object' &&
    typeof manifest.version === 'number' &&
    manifest.palette?.url &&
    manifest.macroShell?.url &&
    manifest.landmarks?.url &&
    Array.isArray(manifest.tiles),
  );
}

function disposeMaterialTextures(
  material: THREE.Material,
  skipTextures?: ReadonlySet<THREE.Texture>,
): void {
  const record = material as unknown as Record<string, unknown>;
  for (const slot of TEXTURE_SLOTS) {
    const tex = record[slot];
    if (tex instanceof THREE.Texture && !skipTextures?.has(tex)) {
      tex.dispose();
      record[slot] = null;
    }
  }
}

function disposeObjectTree(
  root: THREE.Object3D,
  skipMaterials?: ReadonlySet<THREE.Material>,
  skipTextures?: ReadonlySet<THREE.Texture>,
): void {
  const disposedGeometries = new Set<THREE.BufferGeometry>();
  const disposedMaterials = new Set<THREE.Material>();

  root.traverse((object) => {
    const mesh = object as THREE.Mesh;
    if (!mesh.isMesh) return;
    if (mesh.geometry && !disposedGeometries.has(mesh.geometry)) {
      disposedGeometries.add(mesh.geometry);
      mesh.geometry.dispose();
    }
    const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    for (const material of materials) {
      if (!material || skipMaterials?.has(material) || disposedMaterials.has(material)) continue;
      disposedMaterials.add(material);
      disposeMaterialTextures(material, skipTextures);
      material.dispose();
    }
  });
}

function collectMaterialTextures(
  root: THREE.Object3D,
  skipTextures?: ReadonlySet<THREE.Texture>,
): THREE.Texture[] {
  const seen = new Set<THREE.Texture>();
  root.traverse((object) => {
    const mesh = object as THREE.Mesh;
    if (!mesh.isMesh) return;
    const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    for (const material of materials) {
      if (!material) continue;
      const record = material as unknown as Record<string, unknown>;
      for (const slot of TEXTURE_SLOTS) {
        const tex = record[slot];
        if (tex instanceof THREE.Texture && !skipTextures?.has(tex)) {
          seen.add(tex);
        }
      }
    }
  });
  return Array.from(seen);
}

/** GPU 上传完成后释放 JS 堆中的原始顶点/索引数组（仅用于非 CPU 拾取的 Tier-1 高模） */
function releaseCpuGeometryOnUpload(geometry: THREE.BufferGeometry): void {
  if (!geometry.boundingBox) geometry.computeBoundingBox();
  if (!geometry.boundingSphere) geometry.computeBoundingSphere();

  const clearAttribute = function (this: THREE.BufferAttribute): void {
    (this as unknown as { array: null }).array = null;
  };
  for (const attr of Object.values(geometry.attributes)) {
    if (attr instanceof THREE.BufferAttribute) {
      attr.onUpload(clearAttribute);
    }
  }
  if (geometry.index instanceof THREE.BufferAttribute) {
    geometry.index.onUpload(clearAttribute);
  }
}

function detectLakeLandmarkId(material: THREE.Material | THREE.Material[]): string | undefined {
  const list = Array.isArray(material) ? material : [material];
  for (const item of list) {
    if (!item?.name) continue;
    const hit = LAKE_SURFACE_LANDMARK_IDS.find(({ pattern }) => pattern.test(item.name));
    if (hit) return hit.landmarkId;
  }
  return undefined;
}

function replaceLegacyAcademies(base: THREE.Object3D, academies: THREE.Object3D): void {
  // These features share the revised academy sites and their lakefront alignment.
  const previousSites = /^O6 · (?:初中学堂|高一学堂|高二学堂（新综合楼）|新综合楼 · (?:西翼\d+|入口转盘)|兰溪湖|兰溪石岸|状元桥|状元桥北岸广场|桥头圆形树坛广场|滨水大道与桥头广场)(?:$| · )/;
  const replaced: THREE.Object3D[] = [];
  base.traverse((object) => {
    if (previousSites.test(object.userData.source_object ?? '')) replaced.push(object);
  });
  for (const object of replaced) {
    object.removeFromParent();
    disposeObjectTree(object);
  }
  base.add(academies);
}

/**
 * 3D 世界引擎：渲染、Manifest 双阶段极速流式加载、调色板共享 PBR、时空光影、
 * 玩家控制与按需物理步进的总装。
 */
export class WorldEngine {
  private readonly container: HTMLElement;
  private readonly callbacks: WorldEngineCallbacks;
  /** 移动端（粗指针 / 触屏 / 窄屏 / 手机横屏）降低像素比与阴影分辨率 */
  readonly isMobile: boolean;

  private renderer!: THREE.WebGLRenderer;
  private readonly scene = new THREE.Scene();
  private camera!: THREE.PerspectiveCamera;
  private sky!: SkyDome;
  private sun!: THREE.DirectionalLight;
  private hemi!: THREE.HemisphereLight;
  private fog!: THREE.FogExp2;
  private particles: AtmosphereParticles | null = null;
  private nightAccents: NightAccents | null = null;
  private ambientAudio: AmbientAudio | null = null;
  private landmarkBeacon: LandmarkBeacon | null = null;

  private gltfLoader!: GLTFLoader;
  private dracoLoader: DRACOLoader | null = null;
  private paletteMaterial: CampusPaletteMaterial | null = null;
  private manifest: AssetsManifest | null = null;
  private heightfield: TerrainHeightfield | null = null;

  private physics: PhysicsWorld | null = null;
  private physicsPromise: Promise<PhysicsWorld | null> | null = null;
  private physicsWarmupTimer: number | null = null;
  private player: PlayerController | null = null;
  private walkSpeedMultiplier = 1;
  private data: LandmarksData | null = null;

  private readonly envCurrent = createEnvState();
  private readonly envFrom = createEnvState();
  private readonly envTo = createEnvState();
  private readonly water = new WaterSurface(this.envCurrent);
  private envT = 1;
  private timeOfDay: TimeOfDayKey = DEFAULT_TIME_OF_DAY;

  private readonly emissiveEntries: EmissiveEntry[] = [];
  private readonly projected: ProjectedLandmark[] = [];
  private readonly lastLabelPosition = new THREE.Vector3();
  private readonly lastLabelRotation = new THREE.Quaternion();
  private readonly lastLabelProjection = new THREE.Matrix4();
  private readonly lastFramePosition = new THREE.Vector3();
  private readonly lastFrameRotation = new THREE.Quaternion();
  private readonly lastFrameProjection = new THREE.Matrix4();
  private labelViewport: DOMRectReadOnly | null = null;
  private labelProjectionDirty = true;

  private readonly tmpVector = new THREE.Vector3();
  private readonly tmpBoxHit = new THREE.Vector3();
  private readonly tmpFrustum = new THREE.Frustum();
  private readonly tmpProjScreenMatrix = new THREE.Matrix4();
  private readonly tmpSphere = new THREE.Sphere();
  private readonly raycaster = new THREE.Raycaster();
  private readonly pointerNdc = new THREE.Vector2();

  private readonly pickableEntries: PickableEntry[] = [];
  private readonly pickProxyMaterial = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });
  private readonly shellNodes = new Map<string, THREE.Object3D[]>();
  private readonly pendingTileMounts: PendingTileMount[] = [];
  private readonly frameListeners = new Set<(moved: boolean) => void>();
  private readonly initAbortController = new AbortController();

  private tapStart: { id: number; x: number; y: number; time: number } | null = null;

  private rafId = 0;
  private lastTime = 0;
  private elapsed = 0;
  private disposed = false;
  private ready = false;
  private contextLost = false;
  private streamingTilesActive = false;

  private fpsFrames = 0;
  private fpsTime = 0;
  private lowFpsStreak = 0;
  private highFpsStreak = 0;
  private adaptCooldown = 4;
  private pixelRatio = 1;
  private maxPixelRatio = 1;
  private screenshotRestoreDpr: number | null = null;
  private qualityPreset: QualityPreset;

  private shadowDirty = true;
  private shadowForce = true;
  private shadowCooldown = 0;

  private resizeObserver: ResizeObserver | null = null;

  constructor(container: HTMLElement, callbacks: WorldEngineCallbacks = {}) {
    this.container = container;
    this.callbacks = callbacks;
    this.isMobile = detectMobile();
    this.qualityPreset = this.isMobile ? 'balanced' : 'ultra';
  }

  // ---------------------------------------------------------------- 初始化

  async init(): Promise<void> {
    try {
      this.setupRenderer();
      this.setupScene();
      this.setupLights();
      this.setupAtmosphere();
      await this.setupLoaders();
      if (this.disposed) return;

      presetToState(TIME_OF_DAY_PRESETS[this.timeOfDay], this.envCurrent);
      copyEnvState(this.envCurrent, this.envFrom);
      copyEnvState(this.envCurrent, this.envTo);
      this.applyEnvironment();
      this.particles?.update(0, this.timeOfDay, this.getAccentTarget());

      this.callbacks.onProgress?.(0.02, '正在连接翠亨校园资源清单…');

      const manifest = await this.tryLoadManifest();
      if (this.disposed) return;

      if (manifest) {
        await this.initFromManifest(manifest);
      } else {
        await this.initLegacy();
      }
    } catch (error) {
      if (this.disposed) return;
      const message = error instanceof Error ? error.message : String(error);
      this.callbacks.onError?.(message);
      throw error;
    }
  }

  private async tryLoadManifest(): Promise<AssetsManifest | null> {
    try {
      const raw = await fetchJsonWithTimeout<unknown>(MANIFEST_ASSET, {
        timeoutMs: 12000,
        retries: 1,
        signal: this.initAbortController.signal,
      });
      if (isValidManifest(raw)) return raw;
      console.warn('[WorldEngine] assets-manifest.json 结构无效，回退传统分区加载');
      return null;
    } catch (error) {
      if (this.disposed) return null;
      console.warn('[WorldEngine] 未读取到优化清单，回退传统分区加载:', error);
      return null;
    }
  }

  /** Tier-0 极速并发首屏：不阻塞物理，~1.5–3s 呈现 100% 完整校园全景 */
  private async initFromManifest(manifest: AssetsManifest): Promise<void> {
    this.manifest = manifest;
    this.callbacks.onManifestLoaded?.(manifest);

    const landmarksUrl = resolveAssetUrl(`assets/${manifest.landmarks.url}`);
    const paletteUrl = resolveAssetUrl(`assets/${manifest.palette.url}`);
    const shellUrl = resolveAssetUrl(`assets/${manifest.macroShell.url}`);
    const heightfieldUrl = manifest.heightfield?.url
      ? resolveAssetUrl(`assets/${manifest.heightfield.url}`)
      : null;

    const progress = { landmarks: 0, palette: 0, heightfield: 0, shell: 0 };
    let shellBytes: { loaded: number; total: number } | null = null;
    const report = (label: string) => {
      if (this.disposed) return;
      const fraction = Math.max(
        0.04,
        0.08 * progress.landmarks +
          0.07 * progress.palette +
          0.08 * progress.heightfield +
          0.72 * progress.shell,
      );
      if (shellBytes) {
        this.callbacks.onProgress?.(fraction, label, shellBytes.loaded, shellBytes.total);
      } else {
        this.callbacks.onProgress?.(fraction, label);
      }
    };

    report('正在并行加载全校地标与全景模型…');

    const [data, paletteData, heightfield, macroShell] = await Promise.all([
      fetchJsonWithTimeout<unknown>(landmarksUrl, {
        timeoutMs: 12000,
        retries: 2,
        signal: this.initAbortController.signal,
      }).then((raw) => {
        const validated = validateLandmarksData(raw);
        progress.landmarks = 1;
        report('已读取校园地标清单');
        return validated;
      }),
      fetchJsonWithTimeout<PaletteData>(paletteUrl, {
        timeoutMs: 12000,
        retries: 2,
        signal: this.initAbortController.signal,
      }).then((pal) => {
        progress.palette = 1;
        report('已加载材质调色板');
        return pal;
      }),
      heightfieldUrl
        ? TerrainHeightfield.load(heightfieldUrl, manifest.heightfield)
            .catch((err) => {
              console.warn('[WorldEngine] 地形高度场加载失败，降级运行:', err);
              return null;
            })
            .then((hf) => {
              progress.heightfield = 1;
              report('已加载校园地形高度场');
              return hf;
            })
        : Promise.resolve(null).then((hf) => {
            progress.heightfield = 1;
            return hf;
          }),
      this.withRetry('加载全校全景宏观模型', () =>
        this.loadGltf(shellUrl, (fraction, loaded, total) => {
          progress.shell = fraction;
          shellBytes = { loaded, total: Math.max(total, manifest.macroShell.bytes) };
          report('正在加载全校全景模型');
        }, manifest.macroShell.bytes),
      ),
    ]);

    if (this.disposed) {
      disposeObjectTree(macroShell);
      return;
    }

    this.data = data;
    this.heightfield = heightfield;
    this.paletteMaterial = new CampusPaletteMaterial(paletteData);
    this.paletteMaterial.setEmissiveBoost(this.envCurrent.emissiveBoost);
    this.nightAccents?.applyCampusScale(data.horizontal_scale ?? 1);
    for (const { id } of data.landmarks) {
      this.projected.push({ id, x: 0, y: 0, distance: 0, visible: false });
    }

    this.callbacks.onProgress?.(0.95, '正在装配全景校园…');
    this.adoptMacroShell(macroShell, manifest);

    this.player = new PlayerController(
      this.camera,
      this.renderer.domElement,
      null,
      data,
      {
        onModeChange: (mode) => this.callbacks.onModeChange?.(mode),
        onTourStep: (index, name) => this.callbacks.onTourStep?.(index, name),
        onFootstep: (sprint) => this.ambientAudio?.playFootstep(sprint),
      },
      {
        heightfield: this.heightfield,
        ensurePhysics: () => this.ensurePhysicsReady(),
      },
    );
    this.player.setWalkSpeedMultiplier(this.walkSpeedMultiplier);
    this.applyInitialOrbitView();

    this.callbacks.onProgress?.(0.98, '正在预编译着色器…');
    await this.compileSceneAsync(this.scene);
    if (this.disposed) return;

    this.applySunTransform();
    this.requestShadowUpdate(true);
    this.callbacks.onProgress?.(1, '翠亨校园已就绪');
    this.ready = true;
    this.startLoop();
    this.callbacks.onReady?.();

    // 后台：并发流式加载高清分块 + 600ms 空闲期静默预热步行物理世界
    void this.streamManifestTiles(manifest);
    this.physicsWarmupTimer = window.setTimeout(() => {
      this.physicsWarmupTimer = null;
      if (!this.disposed) void this.ensurePhysicsReady();
    }, 600);
  }

  /** 回退路径：当 assets-manifest.json 不存在时兼容原有 zones/*.glb */
  private async initLegacy(): Promise<void> {
    this.ensureDracoLoader();
    this.callbacks.onProgress?.(0.03, '正在读取校园地标清单…');

    const progress = { landmarks: 0, zone01: 0, collider: 0 };
    let coreDownload: { loadedBytes: number; totalBytes: number } | null = null;
    const report = (label: string, loadedBytes?: number, totalBytes?: number) => {
      if (this.disposed) return;
      const value = 0.03 * progress.landmarks + 0.79 * progress.zone01 + 0.18 * progress.collider;
      const fraction = Math.max(0.02, value);
      if (coreDownload) {
        this.callbacks.onProgress?.(
          fraction,
          '正在加载首屏核心中轴区',
          coreDownload.loadedBytes,
          coreDownload.totalBytes,
        );
      } else {
        this.callbacks.onProgress?.(fraction, label, loadedBytes, totalBytes);
      }
    };
    const reportCollider = (fraction: number, loadedBytes: number, totalBytes: number) => {
      progress.collider = fraction * 0.9;
      report('正在加载物理碰撞包', loadedBytes, totalBytes);
    };
    const reportCore = (fraction: number, loadedBytes: number, totalBytes: number) => {
      progress.zone01 = fraction * 0.85;
      coreDownload = { loadedBytes, totalBytes };
      report('正在加载首屏核心中轴区');
    };

    let data: LandmarksData;
    let colliderRoot: THREE.Object3D;
    let zone01Root: THREE.Object3D;
    let physics: PhysicsWorld;

    if (this.isMobile) {
      const [d, p] = await Promise.all([
        this.withRetry('读取地标清单', () => this.loadLandmarks()),
        this.withRetry('初始化物理引擎', () => PhysicsWorld.create()),
      ]);
      if (this.disposed) {
        p.dispose();
        return;
      }
      data = d;
      physics = p;
      progress.landmarks = 1;
      report('已读取地标清单，正在加载碰撞包…');

      colliderRoot = await this.loadCampusColliders(reportCollider);
      if (this.disposed) {
        disposeObjectTree(colliderRoot);
        physics.dispose();
        return;
      }
      progress.collider = 1;
      report('物理碰撞包就绪，正在加载核心中轴区…');

      zone01Root = await this.withRetry('加载首屏核心中轴区', () =>
        this.loadGltf(ZONE_ASSETS.zone_01_heritage_core, reportCore),
      );
    } else {
      [data, colliderRoot, zone01Root, physics] = await Promise.all([
        this.withRetry('读取地标清单', () => this.loadLandmarks()).then((result) => {
          progress.landmarks = 1;
          report('已读取地标清单');
          return result;
        }),
        this.loadCampusColliders(reportCollider).then((root) => {
          progress.collider = 1;
          report('物理碰撞包就绪');
          return root;
        }),
        this.withRetry('加载首屏核心中轴区', () =>
          this.loadGltf(ZONE_ASSETS.zone_01_heritage_core, reportCore),
        ),
        this.withRetry('初始化物理引擎', () => PhysicsWorld.create()),
      ]);
    }

    if (this.disposed) {
      disposeObjectTree(colliderRoot);
      disposeObjectTree(zone01Root);
      physics.dispose();
      return;
    }

    this.data = data;
    this.nightAccents?.applyCampusScale(data.horizontal_scale ?? 1);
    for (const { id } of data.landmarks) {
      this.projected.push({ id, x: 0, y: 0, distance: 0, visible: false });
    }
    this.physics = physics;

    this.callbacks.onProgress?.(0.9, '正在构建物理碰撞体…');
    await physics.addStaticTrimeshesAsync(colliderRoot, 4);
    disposeObjectTree(colliderRoot);
    if (this.disposed) {
      disposeObjectTree(zone01Root);
      return;
    }

    this.callbacks.onProgress?.(0.93, '正在合并首屏网格…');
    const merged = await mergeStaticMeshes(zone01Root, {
      yieldEvery: 8,
      onProgress: (done, total) => {
        this.callbacks.onProgress?.(
          0.93 + 0.06 * (done / Math.max(1, total)),
          '正在合并首屏网格…',
        );
      },
    });
    if (this.disposed) {
      disposeObjectTree(merged.group);
      return;
    }
    this.adoptLegacyZone(merged.group, 'zone_01_heritage_core');

    this.player = new PlayerController(this.camera, this.renderer.domElement, physics, data, {
      onModeChange: (mode) => this.callbacks.onModeChange?.(mode),
      onTourStep: (index, name) => this.callbacks.onTourStep?.(index, name),
      onFootstep: (sprint) => this.ambientAudio?.playFootstep(sprint),
    });
    this.player.setWalkSpeedMultiplier(this.walkSpeedMultiplier);
    this.applyInitialOrbitView();

    this.callbacks.onProgress?.(0.99, '正在预编译着色器…');
    await this.compileSceneAsync(this.scene);
    if (this.disposed) return;

    this.callbacks.onProgress?.(1, '翠亨校园已就绪');
    this.ready = true;
    this.startLoop();
    this.callbacks.onReady?.();

    void this.loadLegacyBackgroundZones();
  }

  private setupRenderer(): void {
    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      // 截图通过同步 renderForScreenshot() 在同帧读取，无需保留绘图缓冲（移动端省 15%-30% GPU 带宽）
      preserveDrawingBuffer: false,
      powerPreference: 'high-performance',
    });
    this.maxPixelRatio = this.getMaxPixelRatio();
    this.pixelRatio = this.maxPixelRatio;
    this.renderer.setPixelRatio(this.pixelRatio);
    this.renderer.setSize(this.container.clientWidth || 1280, this.container.clientHeight || 720, false);
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    // 场景是静态的：阴影贴图只在光照变化 / 新分区合入时重绘
    this.renderer.shadowMap.autoUpdate = false;

    const canvas = this.renderer.domElement;
    canvas.style.width = '100%';
    canvas.style.height = '100%';
    canvas.style.display = 'block';
    this.container.appendChild(canvas);
    canvas.addEventListener('pointerdown', this.handleTapStart, { passive: true });
    canvas.addEventListener('pointermove', this.handleTapMove, { passive: true });
    canvas.addEventListener('pointerup', this.handleTapEnd, { passive: true });
    canvas.addEventListener('pointercancel', this.cancelTap);
    canvas.addEventListener('pointerleave', this.cancelTap);
    canvas.addEventListener('lostpointercapture', this.cancelTap);
    canvas.addEventListener('webglcontextlost', this.handleContextLost, false);
    canvas.addEventListener('webglcontextrestored', this.handleContextRestored, false);
    document.addEventListener('visibilitychange', this.handleVisibilityChange);
  }

  private setupScene(): void {
    const width = this.container.clientWidth || 1280;
    const height = this.container.clientHeight || 720;
    this.camera = new THREE.PerspectiveCamera(55, width / height, 1, 12000);
    this.camera.position.set(0, 14, 54);

    this.fog = new THREE.FogExp2('#d9966c', 0.0012);
    this.scene.fog = this.fog;

    this.sky = new SkyDome();
    this.scene.add(this.sky.mesh);
    this.scene.add(this.sky.stars);
  }

  private setupLights(): void {
    this.hemi = new THREE.HemisphereLight('#ffffff', '#888888', 0.8);
    this.scene.add(this.hemi);

    this.sun = new THREE.DirectionalLight('#ffffff', 2);
    this.configureShadows();
    const extent = 440;
    const shadowCamera = this.sun.shadow.camera;
    shadowCamera.left = -extent;
    shadowCamera.right = extent;
    shadowCamera.top = extent;
    shadowCamera.bottom = -extent;
    shadowCamera.near = 100;
    shadowCamera.far = 1800;
    shadowCamera.updateProjectionMatrix();
    this.sun.shadow.bias = -0.0005;
    this.sun.shadow.normalBias = 0.3;
    this.scene.add(this.sun);
    this.scene.add(this.sun.target);
  }

  private setupAtmosphere(): void {
    this.nightAccents = new NightAccents();
    this.scene.add(this.nightAccents.group);

    this.ambientAudio = new AmbientAudio();
    this.ambientAudio.setTimeOfDay(this.timeOfDay);

    this.landmarkBeacon = new LandmarkBeacon();
    this.scene.add(this.landmarkBeacon.group);
    this.configureEffects();
  }

  private getMaxPixelRatio(): number {
    return Math.min(window.devicePixelRatio || 1, PIXEL_RATIO_CAPS[this.qualityPreset]);
  }

  private configureShadows(): void {
    const enabled = this.qualityPreset !== 'smooth';
    const size = this.qualityPreset === 'ultra' && !this.isMobile ? 4096 : 2048;
    const shadow = this.sun.shadow;
    this.renderer.shadowMap.enabled = enabled;
    this.sun.castShadow = enabled;
    if (shadow.map && (!enabled || shadow.mapSize.x !== size)) {
      shadow.map.dispose();
      shadow.map = null;
    }
    shadow.mapSize.set(size, size);
    if (enabled) this.requestShadowUpdate(true);
  }

  private configureEffects(): void {
    const enabled = this.qualityPreset !== 'smooth';
    this.water.setEnabled(enabled);
    if (enabled && !this.particles) {
      this.particles = new AtmosphereParticles({ isMobile: this.isMobile, pixelRatio: this.pixelRatio });
      this.particles.setCameraPosition(this.camera.position);
      this.scene.add(this.particles.points);
    }
    if (this.particles) this.particles.points.visible = enabled;
    if (this.nightAccents) {
      // 严禁切换 nightAccents.group.visible，避免改变 NUM_POINT_LIGHTS 触发全校 Shader 重编译
      this.nightAccents.setEnabled(enabled);
      if (enabled) this.nightAccents.update(0, this.getAccentTarget());
    }
  }

  private getAccentTarget(): number {
    if (this.timeOfDay === 'night') return 1;
    if (this.timeOfDay === 'sunset') return 0.45;
    return 0;
  }

  private async setupLoaders(): Promise<void> {
    this.gltfLoader = new GLTFLoader();
    try {
      await MeshoptDecoder.ready;
      this.gltfLoader.setMeshoptDecoder(MeshoptDecoder);
    } catch (error) {
      console.warn('[WorldEngine] MeshoptDecoder 初始化失败，尝试回退:', error);
    }
  }

  private ensureDracoLoader(): DRACOLoader {
    if (this.dracoLoader) return this.dracoLoader;
    const loader = new DRACOLoader();
    // 本地 Draco 解码器绝对 URL（兼容 iOS Safari Web Worker 与子路径部署）
    loader.setDecoderPath(DRACO_PATH);
    if (this.isMobile) {
      loader.setWorkerLimit(Math.min(2, navigator.hardwareConcurrency || 1));
    }
    this.dracoLoader = loader;
    this.gltfLoader.setDRACOLoader(loader);
    return loader;
  }

  private releaseDracoLoader(): void {
    if (!this.dracoLoader) return;
    this.dracoLoader.dispose();
    this.dracoLoader = null;
    this.gltfLoader.setDRACOLoader(null as unknown as DRACOLoader);
  }

  private async compileSceneAsync(
    object: THREE.Object3D,
    targetScene?: THREE.Scene,
  ): Promise<void> {
    if (this.disposed || this.contextLost) return;
    try {
      await this.renderer.compileAsync(object, this.camera, targetScene ?? null);
    } catch {
      if (!this.disposed && !this.contextLost) {
        this.renderer.compile(object, this.camera, targetScene);
      }
    }
  }

  private async withRetry<T>(stage: string, task: () => Promise<T>, retries = 2): Promise<T> {
    let lastError: unknown;
    for (let attempt = 0; attempt <= retries; attempt += 1) {
      if (this.disposed) {
        throw new Error(`[${stage}] 已取消`);
      }
      try {
        return await task();
      } catch (error) {
        lastError = error;
        if (attempt < retries && !this.disposed) {
          await new Promise((r) => window.setTimeout(r, 600 * (attempt + 1)));
        }
      }
    }
    const detail = lastError instanceof Error ? lastError.message : String(lastError);
    throw new Error(`[${stage}] ${detail}`);
  }

  private async loadLandmarks(): Promise<LandmarksData> {
    const raw = await fetchJsonWithTimeout<unknown>(LANDMARKS_ASSET, {
      timeoutMs: 12000,
      retries: 1,
      signal: this.initAbortController.signal,
    });
    return validateLandmarksData(raw);
  }

  private loadGltf(
    url: string,
    onProgress?: (fraction: number, loadedBytes: number, totalBytes: number) => void,
    knownBytes = 0,
  ): Promise<THREE.Object3D> {
    return new Promise((resolve, reject) => {
      const estimatedBytes = knownBytes || DOWNLOAD_SIZE_ESTIMATES[url] || 0;
      let loadedBytes = 0;
      onProgress?.(0, 0, estimatedBytes);
      this.gltfLoader.load(
        url,
        (gltf) => {
          const completedBytes = loadedBytes || estimatedBytes;
          onProgress?.(1, completedBytes, completedBytes);
          resolve(gltf.scene);
        },
        (event) => {
          if (!onProgress) return;
          loadedBytes = event.loaded;
          const totalBytes = Math.max(event.total || estimatedBytes, loadedBytes);
          const fraction = totalBytes > 0 ? loadedBytes / totalBytes : 0;
          onProgress(fraction, loadedBytes, totalBytes);
        },
        (error) => reject(error instanceof Error ? error : new Error(String(error))),
      );
    });
  }

  // ---------------------------------------------------------------- Tier-0 宏观壳与 Tier-1 并发流式替换

  private adoptMacroShell(root: THREE.Object3D, manifest: AssetsManifest): void {
    const tileZoneMap = new Map<string, ZoneId>();
    for (const tile of manifest.tiles) {
      tileZoneMap.set(tile.id, tile.zone);
    }

    root.name = 'campus_macro_shell';
    this.scene.add(root);
    root.updateMatrixWorld(true);

    const worldBox = new THREE.Box3();
    const resolveTileIdFromAncestors = (obj: THREE.Object3D): string | undefined => {
      let cur: THREE.Object3D | null = obj;
      while (cur && cur !== root) {
        if (cur.name.startsWith('shell_')) {
          return cur.name.slice('shell_'.length);
        }
        cur = cur.parent;
      }
      return undefined;
    };

    root.traverse((object) => {
      if (object.name.startsWith('shell_')) {
        const tileId = object.name.slice('shell_'.length);
        const list = this.shellNodes.get(tileId);
        if (list) list.push(object);
        else this.shellNodes.set(tileId, [object]);
      }

      if (object.matrixAutoUpdate) object.updateMatrix();
      object.matrixAutoUpdate = false;
      object.matrixWorldAutoUpdate = false;

      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh) return;

      const geometry = mesh.geometry;
      if (!geometry.boundingBox) geometry.computeBoundingBox();
      if (!geometry.boundingSphere) geometry.computeBoundingSphere();

      const lakeLandmarkId = detectLakeLandmarkId(mesh.material);
      const isPalette = Boolean(this.paletteMaterial && !lakeLandmarkId && isPaletteMesh(mesh));
      if (isPalette && this.paletteMaterial) {
        this.paletteMaterial.bindToMesh(mesh);
      }

      let isWaterMesh = false;
      if (!isPalette) {
        if (Array.isArray(mesh.material)) {
          for (const mat of mesh.material) {
            if (this.water.register(mat)) isWaterMesh = true;
          }
        } else if (mesh.material) {
          if (this.water.register(mesh.material)) isWaterMesh = true;
        }
      }

      const box = geometry.boundingBox;
      if (box) worldBox.copy(box).applyMatrix4(mesh.matrixWorld);
      const isFarBg = Boolean(box && worldBox.max.x - worldBox.min.x > 1500);
      const tileId = resolveTileIdFromAncestors(mesh);
      const zone = tileId ? tileZoneMap.get(tileId) : undefined;

      if (isFarBg || isWaterMesh) {
        mesh.castShadow = false;
        mesh.receiveShadow = false;
      } else {
        mesh.castShadow = zone !== 'zone_03_foliage' || !this.isMobile;
        mesh.receiveShadow = true;
      }

      // 构建轻量 CPU 独立拾取代理（0 GPU 显存），Tier-1 替换释放壳显存后仍保持 <0.5ms 极速拾取
      if (!isFarBg && zone !== 'zone_03_foliage' && box) {
        this.registerLightweightPickProxy(mesh, worldBox, zone, lakeLandmarkId);
      }
    });

    this.registerEmissiveMaterials(root);
    this.applyEmissiveBoost(this.envCurrent.emissiveBoost);
  }

  private registerLightweightPickProxy(
    sourceMesh: THREE.Mesh,
    worldBox: THREE.Box3,
    zone?: ZoneId,
    lakeLandmarkId?: string,
  ): void {
    const pos = sourceMesh.geometry.getAttribute('position');
    if (!pos || pos.count === 0) return;

    const proxyGeo = new THREE.BufferGeometry();
    if (pos instanceof THREE.BufferAttribute && pos.array instanceof Float32Array) {
      proxyGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(pos.array), pos.itemSize));
    } else {
      const copied = new Float32Array(pos.count * 3);
      for (let i = 0; i < pos.count; i += 1) {
        copied[i * 3] = pos.getX(i);
        copied[i * 3 + 1] = pos.getY(i);
        copied[i * 3 + 2] = pos.getZ(i);
      }
      proxyGeo.setAttribute('position', new THREE.BufferAttribute(copied, 3));
    }

    const idx = sourceMesh.geometry.index;
    if (idx) {
      const Ctor = idx.array.constructor as new (arr: ArrayLike<number>) => Uint8Array | Uint16Array | Uint32Array;
      proxyGeo.setIndex(new THREE.BufferAttribute(new Ctor(idx.array), 1));
    }
    proxyGeo.computeBoundingBox();
    proxyGeo.computeBoundingSphere();

    const proxyMesh = new THREE.Mesh(proxyGeo, this.pickProxyMaterial);
    proxyMesh.matrixAutoUpdate = false;
    proxyMesh.matrixWorldAutoUpdate = false;
    proxyMesh.matrix.copy(sourceMesh.matrixWorld);
    proxyMesh.matrixWorld.copy(sourceMesh.matrixWorld);

    this.pickableEntries.push({
      mesh: proxyMesh,
      worldBox: worldBox.clone(),
      zone,
      lakeLandmarkId,
      ownsGeometry: true,
    });
  }

  private async streamManifestTiles(manifest: AssetsManifest): Promise<void> {
    const tiles = manifest.tiles;
    if (tiles.length === 0) {
      this.callbacks.onBackgroundProgress?.(100, '高清细节已就绪', 0, 0);
      this.callbacks.onZoneStatus?.('zone_01_heritage_core', 'ready');
      this.callbacks.onZoneStatus?.('zone_02_campus_modern', 'ready');
      this.callbacks.onZoneStatus?.('zone_03_foliage', 'ready');
      return;
    }

    this.streamingTilesActive = true;
    const zoneTotal = new Map<ZoneId, number>();
    const zoneDone = new Map<ZoneId, number>();
    const zoneErrors = new Map<ZoneId, number>();
    for (const tile of tiles) {
      zoneTotal.set(tile.zone, (zoneTotal.get(tile.zone) ?? 0) + 1);
    }
    for (const zone of zoneTotal.keys()) {
      this.callbacks.onZoneStatus?.(zone, 'loading');
    }

    const totalTiles = tiles.length;
    let completedTiles = 0;
    this.callbacks.onBackgroundProgress?.(0, '正在流式加载高清细节…', 0, totalTiles);

    const pending = tiles.slice();
    const pickNextTile = (): TileEntry | undefined => {
      if (pending.length === 0) return undefined;
      this.camera.updateMatrixWorld();
      this.tmpProjScreenMatrix.multiplyMatrices(
        this.camera.projectionMatrix,
        this.camera.matrixWorldInverse,
      );
      this.tmpFrustum.setFromProjectionMatrix(this.tmpProjScreenMatrix);
      const camPos = this.camera.position;

      let bestIdx = 0;
      let bestScore = Infinity;
      for (let i = 0; i < pending.length; i += 1) {
        const t = pending[i];
        const [cx, cy, cz] = t.bounds.center;
        const dx = cx - camPos.x;
        const dy = cy - camPos.y;
        const dz = cz - camPos.z;
        let dist = Math.hypot(dx, dy, dz);
        this.tmpSphere.center.set(cx, cy, cz);
        this.tmpSphere.radius = Math.max(t.bounds.radius, 1);
        if (this.tmpFrustum.intersectsSphere(this.tmpSphere)) {
          dist *= 0.45;
        }
        // priority 数值越小优先级越高，同级按距相机与视野内动态排序
        const score = t.priority * 450 + dist;
        if (score < bestScore) {
          bestScore = score;
          bestIdx = i;
        }
      }
      return pending.splice(bestIdx, 1)[0];
    };

    const reportTileProgress = (zone: ZoneId, failed: boolean) => {
      completedTiles += 1;
      zoneDone.set(zone, (zoneDone.get(zone) ?? 0) + 1);
      if (failed) {
        zoneErrors.set(zone, (zoneErrors.get(zone) ?? 0) + 1);
      }

      const percent = Math.min(100, Math.round((completedTiles / totalTiles) * 100));
      const label = completedTiles >= totalTiles ? '全校高清细节已就绪' : '正在流式加载高清细节…';
      this.callbacks.onBackgroundProgress?.(percent, label, completedTiles, totalTiles);

      const zDone = zoneDone.get(zone) ?? 0;
      const zTotal = zoneTotal.get(zone) ?? 0;
      if (zDone >= zTotal) {
        const zErr = zoneErrors.get(zone) ?? 0;
        this.callbacks.onZoneStatus?.(zone, zErr === zTotal ? 'error' : 'ready');
      }
    };

    const concurrency = this.isMobile ? 2 : 4;
    const workers: Promise<void>[] = [];
    for (let w = 0; w < concurrency; w += 1) {
      workers.push(
        (async () => {
          while (!this.disposed) {
            const tile = pickNextTile();
            if (!tile) break;
            const tileUrl = resolveAssetUrl(`assets/${tile.url}`);
            try {
              const root = await this.withRetry(`加载分块 ${tile.id}`, () =>
                this.loadGltf(tileUrl, undefined, tile.bytes),
              );
              if (this.disposed) {
                disposeObjectTree(root, this.getSharedMaterialsSet(), this.getSharedTexturesSet());
                break;
              }
              const prepared = this.prepareTileGroup(root, tile);
              await this.compileSceneAsync(root, this.scene);
              if (this.disposed) {
                disposeObjectTree(root, this.getSharedMaterialsSet(), this.getSharedTexturesSet());
                break;
              }
              this.pendingTileMounts.push(prepared);
              reportTileProgress(tile.zone, false);
            } catch (error) {
              console.error(`[WorldEngine] 高清分块 ${tile.id} 加载失败:`, error);
              reportTileProgress(tile.zone, true);
            }
          }
        })(),
      );
    }

    await Promise.all(workers);
    this.streamingTilesActive = false;
    if (!this.disposed) {
      this.releaseDracoLoader();
      this.requestShadowUpdate(true);
    }
  }

  private prepareTileGroup(root: THREE.Object3D, tile: TileEntry): PendingTileMount {
    root.name = `tile_${tile.id}`;
    root.updateMatrixWorld(true);

    const castShadow = tile.zone !== 'zone_03_foliage' || !this.isMobile;
    const worldBox = new THREE.Box3();

    root.traverse((object) => {
      if (object.matrixAutoUpdate) object.updateMatrix();
      object.matrixAutoUpdate = false;
      object.matrixWorldAutoUpdate = false;

      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh) return;

      const geometry = mesh.geometry;
      if (!geometry.boundingBox) geometry.computeBoundingBox();
      if (!geometry.boundingSphere) geometry.computeBoundingSphere();

      const lakeLandmarkId = detectLakeLandmarkId(mesh.material);
      const isPalette = Boolean(this.paletteMaterial && !lakeLandmarkId && isPaletteMesh(mesh));
      if (isPalette && this.paletteMaterial) {
        this.paletteMaterial.bindToMesh(mesh);
      }

      let isWaterMesh = false;
      if (!isPalette) {
        if (Array.isArray(mesh.material)) {
          for (const mat of mesh.material) {
            if (this.water.register(mat)) isWaterMesh = true;
          }
        } else if (mesh.material) {
          if (this.water.register(mesh.material)) isWaterMesh = true;
        }
      }

      const box = geometry.boundingBox;
      if (box) worldBox.copy(box).applyMatrix4(mesh.matrixWorld);
      const isFarBg = Boolean(box && worldBox.max.x - worldBox.min.x > 1500);

      if (isFarBg || isWaterMesh) {
        mesh.castShadow = false;
        mesh.receiveShadow = false;
      } else {
        mesh.castShadow = castShadow;
        mesh.receiveShadow = true;
      }

      // Tier-1 不进入 CPU 拾取数组（拾取由轻量 Tier-0 代理承担），上传 GPU 后立即释放 JS 顶点数组
      releaseCpuGeometryOnUpload(geometry);
    });

    this.registerEmissiveMaterials(root);
    this.applyEmissiveBoost(this.envCurrent.emissiveBoost);

    const textures = collectMaterialTextures(root, this.getSharedTexturesSet());
    return { tile, group: root, textures };
  }

  /** 按每帧 3.5ms 预算将已就绪的高清瓦片挂载到场景，并同帧隐藏释放对应宏观壳 */
  private flushPendingTileMounts(): void {
    if (this.pendingTileMounts.length === 0 || this.contextLost) return;
    const start = performance.now();
    let mountedAny = false;

    while (this.pendingTileMounts.length > 0) {
      const next = this.pendingTileMounts.shift()!;
      for (const tex of next.textures) {
        this.renderer.initTexture(tex);
      }
      this.scene.add(next.group);

      const shells = this.shellNodes.get(next.tile.id);
      if (shells) {
        this.shellNodes.delete(next.tile.id);
        const sharedMats = this.getSharedMaterialsSet();
        const sharedTexs = this.getSharedTexturesSet();
        for (const shell of shells) {
          shell.visible = false;
          shell.removeFromParent();
          this.detachMaterialReferences(shell, sharedMats);
          disposeObjectTree(shell, sharedMats, sharedTexs);
        }
      }

      mountedAny = true;
      if (performance.now() - start >= TILE_MOUNT_BUDGET_MS) {
        break;
      }
    }

    if (mountedAny) {
      // 流式挂载期间节流阴影更新，全部瓦片就绪后自动补一次完整阴影
      this.requestShadowUpdate(!this.streamingTilesActive && this.pendingTileMounts.length === 0);
    }
  }

  // ---------------------------------------------------------------- 按需幂等物理世界加载

  private ensurePhysicsReady(): Promise<PhysicsWorld | null> {
    if (this.physics?.ready) return Promise.resolve(this.physics);
    if (this.physicsPromise) return this.physicsPromise;
    if (this.disposed) return Promise.resolve(null);

    this.callbacks.onPhysicsLoading?.(true);
    const task = this.loadPhysicsWorldInternal()
      .then((world) => {
        if (this.disposed) {
          world?.dispose();
          return null;
        }
        if (world) {
          this.physics = world;
          this.player?.attachPhysics(world);
        }
        return world;
      })
      .catch((error) => {
        console.error('[WorldEngine] 物理世界初始化失败:', error);
        this.physicsPromise = null;
        return null;
      })
      .finally(() => {
        if (!this.disposed) {
          this.callbacks.onPhysicsLoading?.(false);
        }
      });

    this.physicsPromise = task;
    return task;
  }

  private async loadPhysicsWorldInternal(): Promise<PhysicsWorld | null> {
    const colliderMeta = this.manifest?.collider;

    // 1. 优先尝试 Rapier 二进制快照（<15ms 瞬时恢复物理世界）
    if (colliderMeta?.snapshotUrl) {
      try {
        const snapUrl = resolveAssetUrl(`assets/${colliderMeta.snapshotUrl}`);
        const buffer = await fetchBinaryWithTimeout(snapUrl, {
          timeoutMs: 12000,
          retries: 1,
          signal: this.initAbortController.signal,
        });
        if (this.disposed) return null;
        return await PhysicsWorld.createFromSnapshot(new Uint8Array(buffer));
      } catch (error) {
        if (this.disposed) return null;
        console.warn('[WorldEngine] 物理快照恢复失败，自动回退 GLB 分帧构建:', error);
      }
    }

    // 2. 回退：加载优化后的单份碰撞 GLB（或旧双份碰撞 GLB）并按 4ms 预算分帧构建
    const [physics, colliderRoot] = await Promise.all([
      this.withRetry('初始化物理引擎', () => PhysicsWorld.create()),
      colliderMeta?.glbUrl
        ? this.withRetry('加载校园碰撞网格', () =>
            this.loadGltf(
              resolveAssetUrl(`assets/${colliderMeta.glbUrl}`),
              undefined,
              colliderMeta.bytes,
            ),
          )
        : (this.ensureDracoLoader(), this.loadCampusColliders(() => {})),
    ]);

    if (this.disposed) {
      disposeObjectTree(colliderRoot);
      physics.dispose();
      return null;
    }

    await physics.addStaticTrimeshesAsync(colliderRoot, 4);
    disposeObjectTree(colliderRoot);
    if (!this.streamingTilesActive) {
      this.releaseDracoLoader();
    }
    return physics;
  }

  // ---------------------------------------------------------------- 旧版回退加载流程

  private async loadCampusColliders(
    onProgress: (fraction: number, loadedBytes: number, totalBytes: number) => void,
  ): Promise<THREE.Object3D> {
    const baseEst = DOWNLOAD_SIZE_ESTIMATES[COLLIDER_ASSET] ?? 0;
    const academiesEst = DOWNLOAD_SIZE_ESTIMATES[ACADEMIES_COLLIDER_ASSET] ?? 0;
    let baseLoaded = 0;
    let baseTotal = baseEst;
    let academiesLoaded = 0;
    let academiesTotal = academiesEst;
    const reportCombined = () => {
      const loaded = baseLoaded + academiesLoaded;
      const total = Math.max(baseTotal + academiesTotal, loaded);
      onProgress(total > 0 ? loaded / total : 0, loaded, total);
    };

    const base = await this.withRetry('加载基础物理碰撞包', () =>
      this.loadGltf(COLLIDER_ASSET, (_fraction, loadedBytes, totalBytes) => {
        baseLoaded = loadedBytes;
        baseTotal = Math.max(totalBytes, loadedBytes);
        reportCombined();
      }),
    );
    if (this.disposed) {
      disposeObjectTree(base);
      throw new Error('已取消');
    }
    baseLoaded = Math.max(baseLoaded, baseTotal);
    reportCombined();

    const academies = await this.withRetry('加载学堂物理碰撞包', () =>
      this.loadGltf(ACADEMIES_COLLIDER_ASSET, (_fraction, loadedBytes, totalBytes) => {
        academiesLoaded = loadedBytes;
        academiesTotal = Math.max(totalBytes, loadedBytes);
        reportCombined();
      }),
    );
    if (this.disposed) {
      disposeObjectTree(base);
      disposeObjectTree(academies);
      throw new Error('已取消');
    }
    academiesLoaded = Math.max(academiesLoaded, academiesTotal);
    reportCombined();

    replaceLegacyAcademies(base, academies);
    return base;
  }

  private async loadLegacyBackgroundZones(): Promise<void> {
    const order: ZoneId[] = ['zone_02_campus_modern', 'zone_03_foliage'];
    for (let i = 0; i < order.length; i += 1) {
      const zone = order[i];
      if (this.disposed) return;
      this.callbacks.onZoneStatus?.(zone, 'loading');
      this.callbacks.onBackgroundProgress?.(
        Math.round((i / order.length) * 100),
        zone === 'zone_02_campus_modern' ? '正在加载现代教学区…' : '正在加载校园植被…',
        i,
        order.length,
      );
      try {
        const root = await this.withRetry(`加载分区 ${zone}`, () => this.loadGltf(ZONE_ASSETS[zone]));
        if (this.disposed) {
          disposeObjectTree(root);
          return;
        }
        if (zone === 'zone_02_campus_modern') {
          try {
            const academies = await this.withRetry('加载教学楼修订', () => this.loadGltf(ACADEMIES_ASSET));
            if (this.disposed) {
              disposeObjectTree(academies);
              disposeObjectTree(root);
              return;
            }
            replaceLegacyAcademies(root, academies);
          } catch (academiesError) {
            disposeObjectTree(root);
            throw academiesError;
          }
        }
        const merged = await mergeStaticMeshes(root, { yieldEvery: 12 });
        if (this.disposed) {
          disposeObjectTree(merged.group);
          return;
        }
        await this.compileSceneAsync(merged.group, this.scene);
        if (this.disposed) {
          disposeObjectTree(merged.group);
          return;
        }
        this.adoptLegacyZone(merged.group, zone, { castShadow: zone !== 'zone_03_foliage' || !this.isMobile });
        this.callbacks.onZoneStatus?.(zone, 'ready');
        this.callbacks.onBackgroundProgress?.(
          Math.round(((i + 1) / order.length) * 100),
          i + 1 >= order.length ? '全校模型已就绪' : '正在加载校园植被…',
          i + 1,
          order.length,
        );
      } catch (error) {
        console.error(`[WorldEngine] 分区 ${zone} 加载失败`, error);
        this.callbacks.onZoneStatus?.(zone, 'error');
      }
    }
    this.releaseDracoLoader();
  }

  /** 把传统模式合并后的分区网格加入场景，并登记自发光材质与阴影更新 */
  private adoptLegacyZone(
    group: THREE.Group,
    zone: ZoneId,
    { castShadow = true }: { castShadow?: boolean } = {},
  ): void {
    this.scene.add(group);
    group.traverse((object) => {
      if (object.matrixAutoUpdate) object.updateMatrix();
      object.matrixAutoUpdate = false;
    });
    group.updateMatrixWorld(true);

    const worldBox = new THREE.Box3();
    group.traverse((object) => {
      object.matrixWorldAutoUpdate = false;
      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh) return;
      const geometry = mesh.geometry;
      if (!geometry.boundingBox) geometry.computeBoundingBox();
      if (!geometry.boundingSphere) geometry.computeBoundingSphere();
      const box = geometry.boundingBox;
      if (box) worldBox.copy(box).applyMatrix4(mesh.matrixWorld);

      // 6.5 km 远景背景平板不参与阴影
      if (box && worldBox.max.x - worldBox.min.x > 1500) {
        mesh.castShadow = false;
        mesh.receiveShadow = false;
      } else {
        mesh.castShadow = castShadow;
        if (zone !== 'zone_03_foliage' && box) {
          this.pickableEntries.push({
            mesh,
            worldBox: worldBox.clone(),
            zone,
            lakeLandmarkId: detectLakeLandmarkId(mesh.material),
            ownsGeometry: false,
          });
        }
      }

      let isWaterMesh = false;
      if (Array.isArray(mesh.material)) {
        for (const material of mesh.material) {
          if (this.water.register(material)) isWaterMesh = true;
        }
      } else {
        if (this.water.register(mesh.material)) isWaterMesh = true;
      }
      if (isWaterMesh) {
        mesh.castShadow = false;
        mesh.receiveShadow = false;
      }
    });

    this.registerEmissiveMaterials(group);
    this.applyEmissiveBoost(this.envCurrent.emissiveBoost);
    this.requestShadowUpdate(true);
  }

  private getSharedMaterialsSet(): Set<THREE.Material> {
    const set = new Set<THREE.Material>();
    if (this.paletteMaterial) set.add(this.paletteMaterial.material);
    set.add(this.pickProxyMaterial);
    return set;
  }

  private detachMaterialReferences(
    root: THREE.Object3D,
    skipMaterials?: ReadonlySet<THREE.Material>,
  ): void {
    const removedUuids = new Set<string>();
    root.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh) return;
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const mat of mats) {
        if (!mat || skipMaterials?.has(mat)) continue;
        this.water.unregister(mat);
        removedUuids.add(mat.uuid);
      }
    });
    if (removedUuids.size > 0 && this.emissiveEntries.length > 0) {
      for (let i = this.emissiveEntries.length - 1; i >= 0; i -= 1) {
        if (removedUuids.has(this.emissiveEntries[i].material.uuid)) {
          this.emissiveEntries.splice(i, 1);
        }
      }
    }
  }

  private getSharedTexturesSet(): Set<THREE.Texture> {
    const set = new Set<THREE.Texture>();
    if (this.paletteMaterial) set.add(this.paletteMaterial.texture);
    const waterTex = this.water.getRippleTexture();
    if (waterTex) set.add(waterTex);
    return set;
  }

  // ---------------------------------------------------------------- 画布轻点与极速拾取

  private readonly handleTapStart = (event: PointerEvent): void => {
    this.tapStart = null;
    if (!this.ready || !this.callbacks.onLandmarkSelect || !event.isPrimary || event.button !== 0) return;
    this.tapStart = { id: event.pointerId, x: event.clientX, y: event.clientY, time: event.timeStamp };
  };

  private readonly handleTapMove = (event: PointerEvent): void => {
    const start = this.tapStart;
    if (start?.id === event.pointerId &&
        Math.hypot(event.clientX - start.x, event.clientY - start.y) >= TAP_DISTANCE) {
      this.tapStart = null;
    }
  };

  private readonly cancelTap = (event: PointerEvent): void => {
    if (this.tapStart?.id === event.pointerId) this.tapStart = null;
  };

  private readonly handleTapEnd = (event: PointerEvent): void => {
    const start = this.tapStart;
    if (!start || start.id !== event.pointerId) return;
    this.tapStart = null;
    if (event.button !== 0 || event.timeStamp - start.time >= TAP_DURATION ||
        Math.hypot(event.clientX - start.x, event.clientY - start.y) >= TAP_DISTANCE) return;

    // 步行模式拖拽视角或指针锁定期间不穿透弹出地标卡片
    if (this.player?.getMode() === 'walk' && this.player.wasDragOrCaptured()) return;

    const landmark = this.pickLandmark(event.clientX, event.clientY);
    if (landmark) this.callbacks.onLandmarkSelect?.(landmark);
  };

  private pickLandmark(clientX: number, clientY: number): Landmark | undefined {
    if (!this.data || this.pickableEntries.length === 0) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0 ||
        clientX < rect.left || clientX >= rect.right || clientY < rect.top || clientY >= rect.bottom) return;

    this.pointerNdc.set(
      ((clientX - rect.left) / rect.width) * 2 - 1,
      1 - ((clientY - rect.top) / rect.height) * 2,
    );
    this.raycaster.setFromCamera(this.pointerNdc, this.camera);
    const ray = this.raycaster.ray;

    // 先用预计算的 AABB 粗筛并按近→远排序，命中更近三角面后立即提前剪枝（<0.5ms）
    const candidates: { entry: PickableEntry; boxDistSq: number }[] = [];
    for (let i = 0; i < this.pickableEntries.length; i += 1) {
      const entry = this.pickableEntries[i];
      if (!ray.intersectBox(entry.worldBox, this.tmpBoxHit)) continue;
      const boxDistSq = entry.worldBox.containsPoint(ray.origin)
        ? 0
        : ray.origin.distanceToSquared(this.tmpBoxHit);
      candidates.push({ entry, boxDistSq });
    }
    if (candidates.length === 0) return;
    candidates.sort((a, b) => a.boxDistSq - b.boxDistSq);

    let bestHit: THREE.Intersection | null = null;
    let bestEntry: PickableEntry | null = null;
    let bestDistSq = Infinity;

    for (let i = 0; i < candidates.length; i += 1) {
      const { entry, boxDistSq } = candidates[i];
      if (boxDistSq > bestDistSq) break;
      const hit = this.raycaster.intersectObject(entry.mesh, false)[0];
      if (hit && hit.distance * hit.distance < bestDistSq) {
        bestHit = hit;
        bestEntry = entry;
        bestDistSq = hit.distance * hit.distance;
      }
    }

    if (!bestHit || !bestEntry) return;

    if (bestEntry.lakeLandmarkId) {
      const lakeLandmark = this.data.landmarks.find((item) => item.id === bestEntry!.lakeLandmarkId);
      if (lakeLandmark) return lakeLandmark;
    }

    const zone = bestEntry.zone;
    let nearest: Landmark | undefined;
    let nearestDistance = LANDMARK_PICK_RADIUS_SQUARED;
    for (const landmark of this.data.landmarks) {
      const sameZone = zone !== undefined && landmark.zone === zone;
      if (!sameZone && nearest && zone !== undefined && nearest.zone === zone) continue;
      const distance = bestHit.point.distanceToSquared(this.tmpVector.fromArray(landmark.position));
      if (distance <= LANDMARK_PICK_RADIUS_SQUARED &&
          (!nearest || (sameZone && nearest.zone !== zone) || distance < nearestDistance)) {
        nearest = landmark;
        nearestDistance = distance;
      }
    }
    return nearest;
  }

  // ---------------------------------------------------------------- 光影

  private registerEmissiveMaterials(root: THREE.Object3D): void {
    const seen = new Set<string>(this.emissiveEntries.map((e) => e.material.uuid));
    const paletteMatUuid = this.paletteMaterial?.material.uuid;

    root.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh) return;
      const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const material of materials) {
        const standard = material as THREE.MeshStandardMaterial;
        if (!standard?.isMeshStandardMaterial) continue;
        if (standard.uuid === paletteMatUuid || seen.has(standard.uuid)) continue;
        seen.add(standard.uuid);

        const name = standard.name || '';
        const hasEmissive =
          standard.emissive.r + standard.emissive.g + standard.emissive.b > 0.002;
        const isLamp = name.includes('灯');
        const isGlass = name.includes('玻璃');
        const isTail = name.includes('尾灯');
        if (!hasEmissive && !isLamp && !isGlass && !isTail) continue;

        this.emissiveEntries.push({
          material: standard,
          baseIntensity: standard.emissiveIntensity,
          hadEmissive: hasEmissive,
          kind: isTail ? 'tail' : isLamp ? 'lamp' : isGlass ? 'glass' : 'other',
        });
      }
    });
  }

  private applyEmissiveBoost(boost: number): void {
    this.paletteMaterial?.setEmissiveBoost(boost);
    for (const entry of this.emissiveEntries) {
      const { material } = entry;
      if (entry.hadEmissive) {
        material.emissiveIntensity = entry.baseIntensity * (1 + boost * 2.6);
        continue;
      }
      if (entry.kind === 'lamp') {
        material.emissive.setRGB(1.0, 0.74, 0.42);
        material.emissiveIntensity = boost * 2.2;
      } else if (entry.kind === 'tail') {
        material.emissive.setRGB(1.0, 0.12, 0.08);
        material.emissiveIntensity = boost * 1.6;
      } else {
        material.emissive.setRGB(1.0, 0.82, 0.55);
        material.emissiveIntensity = boost * 0.2;
      }
    }
  }

  private applyEnvironment(): void {
    const env = this.envCurrent;

    this.fog.color.copy(env.fogColor);
    this.fog.density = env.fogDensity;

    this.sun.color.copy(env.sunColor);
    this.sun.intensity = env.sunIntensity;

    this.hemi.color.copy(env.hemiSky);
    this.hemi.groundColor.copy(env.hemiGround);
    this.hemi.intensity = env.hemiIntensity;

    this.renderer.toneMappingExposure = env.exposure;
    this.applyEmissiveBoost(env.emissiveBoost);
    this.applySunTransform();
  }

  private applySunTransform(): void {
    const center = this.data ? this.data.world_bounds.center : [0, 0, 0];
    const target = this.sun.target.position;
    target.set(center[0], center[1], center[2]);
    this.sun.position
      .copy(target)
      .addScaledVector(this.envCurrent.sunDir, 900);
    this.sun.target.updateMatrixWorld();
    this.sun.updateMatrixWorld();
  }

  private requestShadowUpdate(force = false): void {
    this.shadowDirty = true;
    if (force) this.shadowForce = true;
  }

  private updateEnvironment(dt: number): void {
    if (this.envT >= 1) return;
    this.envT = Math.min(1, this.envT + dt / ENV_TRANSITION_SECONDS);
    lerpEnvState(this.envFrom, this.envTo, easeInOutCubic(this.envT), this.envCurrent);
    this.applyEnvironment();
    this.requestShadowUpdate(this.envT >= 1);
  }

  setTimeOfDay(key: TimeOfDayKey): void {
    if (key === this.timeOfDay && this.envT >= 1) return;
    this.timeOfDay = key;
    this.ambientAudio?.setTimeOfDay(key);
    copyEnvState(this.envCurrent, this.envFrom);
    presetToState(TIME_OF_DAY_PRESETS[key], this.envTo);
    this.envT = 0;
    this.requestShadowUpdate();
  }

  getTimeOfDay(): TimeOfDayKey {
    return this.timeOfDay;
  }

  // ---------------------------------------------------------------- 主循环与稳定性防护

  private applyInitialOrbitView(): void {
    if (!this.player || !this.data) return;
    const spawn = this.data.spawn_point;
    const position = new THREE.Vector3(
      spawn.position[0],
      spawn.position[1] + 12,
      spawn.position[2] + 30,
    );
    const target = new THREE.Vector3(spawn.target[0], spawn.target[1], spawn.target[2] - 12);
    this.player.setOrbitView(position, target);
  }

  private startLoop(): void {
    this.lastTime = performance.now();
    this.labelViewport = this.renderer.domElement.getBoundingClientRect();
    this.resizeObserver = new ResizeObserver(() => this.handleResize());
    this.resizeObserver.observe(this.container);
    window.addEventListener('resize', this.handleResize);
    if (!document.hidden && !this.contextLost) {
      this.rafId = requestAnimationFrame(this.loop);
    }
  }

  private readonly handleResize = (): void => {
    if (this.disposed) return;
    const width = this.container.clientWidth;
    const height = this.container.clientHeight;
    if (width <= 0 || height <= 0) return;
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height, false);
    this.labelViewport = this.renderer.domElement.getBoundingClientRect();
    this.labelProjectionDirty = true;
    this.adaptCooldown = Math.max(this.adaptCooldown, 3);
  };

  private readonly handleVisibilityChange = (): void => {
    if (this.disposed || !this.ready) return;
    if (document.hidden) {
      if (this.rafId) {
        cancelAnimationFrame(this.rafId);
        this.rafId = 0;
      }
      return;
    }
    // 切回前台时清零帧率统计与滞回计时，杜绝后台大 rawDt 触发误降 DPR 或 0 FPS 闪烁
    this.lastTime = performance.now();
    this.fpsFrames = 0;
    this.fpsTime = 0;
    this.lowFpsStreak = 0;
    this.highFpsStreak = 0;
    this.adaptCooldown = Math.max(this.adaptCooldown, 4);
    if (!this.contextLost && !this.rafId) {
      this.rafId = requestAnimationFrame(this.loop);
    }
  };

  private readonly handleContextLost = (event: Event): void => {
    event.preventDefault();
    if (this.disposed) return;
    this.contextLost = true;
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = 0;
    }
    this.callbacks.onContextLost?.(true);
  };

  private readonly handleContextRestored = (): void => {
    if (this.disposed) return;
    this.contextLost = false;
    this.lastTime = performance.now();
    this.fpsFrames = 0;
    this.fpsTime = 0;
    this.lowFpsStreak = 0;
    this.adaptCooldown = 4;
    this.requestShadowUpdate(true);
    this.callbacks.onContextLost?.(false);
    if (this.ready && !document.hidden && !this.rafId) {
      this.rafId = requestAnimationFrame(this.loop);
    }
  };

  private readonly loop = (): void => {
    if (this.disposed || this.contextLost || document.hidden) {
      this.rafId = 0;
      return;
    }
    this.rafId = requestAnimationFrame(this.loop);

    // 若上一帧刚执行过高清截图临时升 DPR，在本帧开始前恢复正常像素比
    if (this.screenshotRestoreDpr !== null) {
      const restore = this.screenshotRestoreDpr;
      this.screenshotRestoreDpr = null;
      this.renderer.setPixelRatio(restore);
    }

    const now = performance.now();
    const rawDt = Math.max(0, (now - this.lastTime) / 1000);
    this.lastTime = now;
    const dt = Math.min(rawDt, 0.05);
    this.elapsed += dt;

    this.flushPendingTileMounts();
    this.updateEnvironment(dt);

    if (this.player) {
      this.player.update(dt);
      // 非步行模式（orbit / tour）不步进物理世界，零 WASM 物理空转
      if (this.player.getMode() === 'walk' && this.physics?.ready) {
        this.physics.step(dt);
      }
      this.player.syncCamera();
    }

    if (this.renderer.shadowMap.enabled && this.shadowDirty) {
      this.shadowCooldown -= rawDt;
      if (this.shadowForce || this.shadowCooldown <= 0) {
        this.applySunTransform();
        this.renderer.shadowMap.needsUpdate = true;
        this.shadowDirty = false;
        this.shadowForce = false;
        // 时段过渡期间与流式加载期间降低阴影更新频率，过渡结束补 1 次全精度更新
        this.shadowCooldown = this.envT < 1 ? 0.5 : this.streamingTilesActive ? 0.8 : 0.25;
      }
    }

    if (this.qualityPreset !== 'smooth') {
      const accentTarget = this.getAccentTarget();
      if (this.particles) {
        this.particles.setCameraPosition(this.camera.position);
        this.particles.setPixelRatio(this.pixelRatio);
        this.particles.update(dt, this.timeOfDay, accentTarget);
      }
      this.nightAccents?.update(dt, accentTarget);
      this.water.update(dt);
    }
    this.landmarkBeacon?.update(dt);

    this.sky.update(this.envCurrent, this.elapsed, this.camera.position, this.pixelRatio);
    this.renderer.render(this.scene, this.camera);

    this.notifyFrameListeners();

    this.fpsFrames += 1;
    this.fpsTime += rawDt;
    if (this.adaptCooldown > 0) this.adaptCooldown = Math.max(0, this.adaptCooldown - rawDt);
    if (this.fpsTime >= 0.5) {
      const fps = this.fpsFrames / this.fpsTime;
      this.callbacks.onFps?.(Math.round(fps));
      this.adaptQuality(fps);
      this.fpsFrames = 0;
      this.fpsTime = 0;
    }
  };

  private notifyFrameListeners(): void {
    if (this.frameListeners.size === 0) return;
    const { position, quaternion, projectionMatrix } = this.camera;
    const moved =
      this.labelProjectionDirty ||
      position.distanceToSquared(this.lastFramePosition) >= FRAME_MOVE_THRESHOLD_SQUARED ||
      Math.abs(quaternion.dot(this.lastFrameRotation)) < FRAME_ROTATION_THRESHOLD ||
      !projectionMatrix.equals(this.lastFrameProjection);

    if (moved) {
      this.lastFramePosition.copy(position);
      this.lastFrameRotation.copy(quaternion);
      this.lastFrameProjection.copy(projectionMatrix);
    }

    for (const listener of this.frameListeners) {
      listener(moved);
    }
  }

  /** 每半秒采样一次：增加冷却与滞回保护，避免后台流式加载或切前台抖动无故降 DPR 糊画面 */
  private adaptQuality(fps: number): void {
    if (this.adaptCooldown > 0 || this.streamingTilesActive) {
      this.lowFpsStreak = 0;
      return;
    }
    this.lowFpsStreak = fps < 22 ? this.lowFpsStreak + 1 : 0;
    this.highFpsStreak = fps >= 50 ? this.highFpsStreak + 1 : 0;

    const minPixelRatio = Math.min(this.maxPixelRatio, this.isMobile ? 0.9 : 1);
    let next = this.pixelRatio;
    if (this.lowFpsStreak >= 6) {
      next = Math.max(minPixelRatio, Number((next - 0.15).toFixed(2)));
      this.lowFpsStreak = 0;
    } else if (this.highFpsStreak >= 12) {
      next = Math.min(this.maxPixelRatio, Number((next + 0.15).toFixed(2)));
      this.highFpsStreak = 0;
    }
    if (next !== this.pixelRatio) {
      this.pixelRatio = next;
      this.renderer.setPixelRatio(next);
      this.adaptCooldown = 4;
    }
  }

  // ---------------------------------------------------------------- 对外接口

  getLandmarks(): Landmark[] {
    return this.data ? this.data.landmarks : [];
  }

  getData(): LandmarksData | null {
    return this.data;
  }

  getManifest(): AssetsManifest | null {
    return this.manifest;
  }

  isReady(): boolean {
    return this.ready;
  }

  /** 订阅每帧渲染完成事件（供 2D 标签与小地图与 WebGL 严格帧同步） */
  addFrameListener(cb: (moved: boolean) => void): () => void {
    this.frameListeners.add(cb);
    return () => {
      this.frameListeners.delete(cb);
    };
  }

  setMode(mode: PlayerMode): void {
    this.player?.setMode(mode);
  }

  setWalkSpeedMultiplier(multiplier: number): void {
    this.walkSpeedMultiplier = multiplier;
    this.player?.setWalkSpeedMultiplier(multiplier);
  }

  setQualityPreset(preset: QualityPreset): void {
    if (this.qualityPreset === preset || this.disposed) return;
    this.qualityPreset = preset;
    if (!this.sun) return;

    this.maxPixelRatio = this.getMaxPixelRatio();
    this.pixelRatio = this.maxPixelRatio;
    this.lowFpsStreak = 0;
    this.highFpsStreak = 0;
    this.adaptCooldown = 4;
    this.renderer.setPixelRatio(this.pixelRatio);
    this.configureShadows();
    this.configureEffects();
  }

  setSelectedLandmark(landmark: Landmark | null): void {
    if (!landmark) {
      this.landmarkBeacon?.hide();
      return;
    }
    const [x, y, z] = landmark.position;
    // 短射线从地标基点上方找地面，避开屋顶；物理未就绪时回退高度场；水面地标沿用清单标高
    let ground: number | null | undefined = y;
    if (landmark.category !== 'lake') {
      if (this.physics?.ready) {
        ground = this.physics.raycastGroundY(x, z, y + 0.5, 3);
      } else if (this.heightfield) {
        ground = this.heightfield.sampleGroundY(x, z);
      }
    }
    this.landmarkBeacon?.show(x, ground ?? y, z, landmark.camera_target[1] - y);
  }

  flyToLandmark(landmark: Landmark): void {
    this.player?.flyToLandmark(landmark);
  }

  walkToLandmark(landmark: Landmark): void {
    this.player?.walkToLandmark(landmark);
  }

  resetToGate(): void {
    this.player?.resetToGate();
  }

  setVirtualInput(action: VirtualAction, active: boolean): void {
    this.player?.setVirtualInput(action, active);
  }

  /** 开启 / 关闭程序化环境音（默认关闭，由用户点击按钮触发） */
  setAudioEnabled(enabled: boolean): void {
    this.ambientAudio?.setEnabled(enabled);
  }

  /** 手动敲一声翠亨钟 */
  playChime(): void {
    this.ambientAudio?.playChime();
  }

  /** 虚拟摇杆模拟量：x 右为正，y 前为正，sprint 外圈疾跑 */
  setVirtualMove(x: number, y: number, sprint: boolean): void {
    this.player?.setVirtualMove(x, y, sprint);
  }

  /** 触控跳跃 */
  triggerJump(): void {
    this.player?.triggerJump();
  }

  /** 视角回正（面向牌坊中轴） */
  resetView(): void {
    this.player?.resetView();
  }

  /** 当前玩家 / 相机位姿（小地图用） */
  getPose(): Pose2D | null {
    return this.player ? this.player.getPose() : null;
  }

  /**
   * 同步按目标 DPR 渲染一帧并直接返回 WebGL Canvas 供明信片 2D Canvas 直绘（零 PNG 编解码中转）。
   * 像素比会在下一帧主循环开始前自动恢复，确保调用方同步 drawImage 读到高清像素。
   */
  renderForScreenshot(maxDpr = this.isMobile ? 1.5 : 2): HTMLCanvasElement {
    const previous = this.screenshotRestoreDpr ?? this.pixelRatio;
    const target = Math.min(Math.max(previous, maxDpr), 2);
    if (target !== this.renderer.getPixelRatio()) {
      this.screenshotRestoreDpr = previous;
      this.renderer.setPixelRatio(target);
    }
    this.renderer.render(this.scene, this.camera);
    return this.renderer.domElement;
  }

  /** 兼容接口：同步渲染一帧并导出 PNG DataURL */
  captureScreenshot(): string {
    const previous = this.screenshotRestoreDpr ?? this.pixelRatio;
    const target = Math.min(Math.max(previous, this.isMobile ? 1.5 : 2), 2);
    this.screenshotRestoreDpr = null;
    if (target !== previous) {
      this.renderer.setPixelRatio(target);
    }
    this.renderer.render(this.scene, this.camera);
    const dataUrl = this.renderer.domElement.toDataURL('image/png');
    if (target !== previous) {
      this.renderer.setPixelRatio(previous);
      this.renderer.render(this.scene, this.camera);
    }
    return dataUrl;
  }

  /** 视角和视口未明显变化时返回 null。界面配置变化时可直接读取上次结果。 */
  getProjectedLandmarks(includeCached = false): ProjectedLandmark[] | null {
    if (!this.data || !this.labelViewport) return this.projected;
    const { position, quaternion, projectionMatrix } = this.camera;
    if (!this.labelProjectionDirty &&
        position.distanceToSquared(this.lastLabelPosition) < LABEL_MOVE_THRESHOLD_SQUARED &&
        Math.abs(quaternion.dot(this.lastLabelRotation)) >= LABEL_ROTATION_THRESHOLD &&
        projectionMatrix.equals(this.lastLabelProjection)) {
      return includeCached ? this.projected : null;
    }

    const { left, top, width, height } = this.labelViewport;
    this.labelProjectionDirty = false;
    this.lastLabelPosition.copy(position);
    this.lastLabelRotation.copy(quaternion);
    this.lastLabelProjection.copy(projectionMatrix);
    this.camera.updateMatrixWorld();

    const landmarks = this.data.landmarks;
    for (let i = 0; i < landmarks.length; i += 1) {
      const item = this.projected[i];
      const anchor = landmarks[i].position;
      this.tmpVector.set(
        anchor[0],
        anchor[1] + LABEL_HEIGHT,
        anchor[2],
      );
      item.distance = position.distanceTo(this.tmpVector);
      this.tmpVector.project(this.camera);
      item.x = left + (this.tmpVector.x * 0.5 + 0.5) * width;
      item.y = top + (-this.tmpVector.y * 0.5 + 0.5) * height;
      item.visible = this.tmpVector.z > -1 && this.tmpVector.z < 1;
    }

    return this.projected;
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.ready = false;
    this.streamingTilesActive = false;
    this.initAbortController.abort();

    if (this.physicsWarmupTimer !== null) {
      window.clearTimeout(this.physicsWarmupTimer);
      this.physicsWarmupTimer = null;
    }
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = 0;
    }

    window.removeEventListener('resize', this.handleResize);
    document.removeEventListener('visibilitychange', this.handleVisibilityChange);
    this.resizeObserver?.disconnect();
    this.resizeObserver = null;

    const canvas = this.renderer?.domElement;
    if (canvas) {
      canvas.removeEventListener('pointerdown', this.handleTapStart);
      canvas.removeEventListener('pointermove', this.handleTapMove);
      canvas.removeEventListener('pointerup', this.handleTapEnd);
      canvas.removeEventListener('pointercancel', this.cancelTap);
      canvas.removeEventListener('pointerleave', this.cancelTap);
      canvas.removeEventListener('lostpointercapture', this.cancelTap);
      canvas.removeEventListener('webglcontextlost', this.handleContextLost);
      canvas.removeEventListener('webglcontextrestored', this.handleContextRestored);
    }

    this.tapStart = null;
    this.frameListeners.clear();
    this.emissiveEntries.length = 0;

    const sharedMats = this.getSharedMaterialsSet();
    const sharedTexs = this.getSharedTexturesSet();

    for (const pending of this.pendingTileMounts) {
      disposeObjectTree(pending.group, sharedMats, sharedTexs);
    }
    this.pendingTileMounts.length = 0;
    this.shellNodes.clear();

    for (const entry of this.pickableEntries) {
      if (entry.ownsGeometry) {
        entry.mesh.geometry.dispose();
      }
    }
    this.pickableEntries.length = 0;
    this.pickProxyMaterial.dispose();

    this.player?.dispose();
    this.player = null;
    this.physics?.dispose();
    this.physics = null;
    this.physicsPromise = null;
    this.heightfield = null;

    this.sky?.dispose();
    this.ambientAudio?.dispose();
    this.ambientAudio = null;
    this.particles?.dispose();
    this.particles = null;
    this.nightAccents?.dispose();
    this.nightAccents = null;
    this.landmarkBeacon?.dispose();
    this.landmarkBeacon = null;
    this.water.dispose();
    this.sun?.dispose();
    this.releaseDracoLoader();

    disposeObjectTree(this.scene, sharedMats, sharedTexs);

    this.paletteMaterial?.dispose();
    this.paletteMaterial = null;

    this.renderer?.dispose();
    canvas?.remove();
  }
}
