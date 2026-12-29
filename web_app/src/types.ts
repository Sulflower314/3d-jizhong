/** 与 public/assets/landmarks.json 对应的类型定义（只读，绝不修改该文件） */

export type TimeOfDayKey = 'morning' | 'noon' | 'sunset' | 'night';

export type PlayerMode = 'orbit' | 'walk' | 'tour';
export type QualityPreset = 'smooth' | 'balanced' | 'ultra';

export type ZoneId = 'zone_01_heritage_core' | 'zone_02_campus_modern' | 'zone_03_foliage';

export type ZoneStatus = 'idle' | 'loading' | 'ready' | 'error';

export type Vec3Tuple = [number, number, number];

export interface Landmark {
  id: string;
  name: string;
  category: string;
  zone: string;
  zone_asset: string;
  position: Vec3Tuple;
  camera_pos: Vec3Tuple;
  camera_target: Vec3Tuple;
  walk_pos?: Vec3Tuple;
  description: string;
}

export interface TourKeyframe {
  id: string;
  name: string;
  time: number;
  duration_hint_s: number;
  position: Vec3Tuple;
  target: Vec3Tuple;
  camera_pos: Vec3Tuple;
  camera_target: Vec3Tuple;
  description: string;
}

export interface WorldBounds {
  min: Vec3Tuple;
  max: Vec3Tuple;
  center: Vec3Tuple;
  size: Vec3Tuple;
  campus_outline?: [x: number, z: number][];
  north_direction?: [x: number, z: number];
}

export interface SpawnPoint {
  position: Vec3Tuple;
  target: Vec3Tuple;
  forward: Vec3Tuple;
  height_above_ground_m: number;
}

export interface LandmarksData {
  schema_version: string;
  horizontal_scale?: number;
  world_bounds: WorldBounds;
  spawn_point: SpawnPoint;
  landmarks: Landmark[];
  tour_keyframes: TourKeyframe[];
}

/** 3D → 2D 投影后的地标标签数据（供 FloatingLabels 每帧读取） */
export interface ProjectedLandmark {
  id: string;
  x: number;
  y: number;
  distance: number;
  visible: boolean;
}

/** 玩家/相机位姿（供小地图读取） */
export interface Pose2D {
  x: number;
  y: number;
  z: number;
  yaw: number;
}

export interface PaletteEntry {
  baseColor: [number, number, number];
  roughness: number;
  metalness: number;
  emissive: [number, number, number];
  /** 0=none, 1=lamp/lantern, 2=tail/accent, 3=glass/window */
  emissiveKind: 0 | 1 | 2 | 3;
}

export interface PaletteData {
  version: number;
  count: number;
  entries: PaletteEntry[];
}

export interface HeightfieldMeta {
  /** 相对 assets/ 的路径，如 "optimized/heightfield.<hash>.bin" */
  url: string;
  gridSize: number;
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
  minY: number;
  maxY: number;
}

export interface TileEntry {
  id: string;
  zone: ZoneId;
  url: string;
  bytes: number;
  priority: number;
  bounds: { min: Vec3Tuple; max: Vec3Tuple; center: Vec3Tuple; radius: number };
}

export interface AssetsManifest {
  version: number;
  generatedAt: string;
  palette: { url: string; count: number; bytes: number };
  heightfield: HeightfieldMeta;
  macroShell: { url: string; bytes: number; triangles: number };
  tiles: TileEntry[];
  collider: {
    glbUrl: string;
    bytes: number;
    snapshotUrl?: string;
    snapshotBytes?: number;
    rapierVersion?: string;
  };
  landmarks: { url: string; bytes: number };
  contours: { url: string; bytes: number };
  minimap: { url: string; fallbackUrl: string; width: number; height: number; bytes: number };
}
