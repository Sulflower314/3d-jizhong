import type RAPIER from '@dimforge/rapier3d-compat';
import type {
  Collider,
  KinematicCharacterController,
  Ray,
  RigidBody,
  World,
} from '@dimforge/rapier3d-compat';
import * as THREE from 'three';

type RapierModule = typeof RAPIER;

export interface SafeGround {
  x: number;
  y: number;
  z: number;
}

export interface PlayerBody {
  body: RigidBody;
  collider: Collider;
}

/** 角色胶囊参数：总高 1.7 m，配合 1.65 m 眼高 */
export const PLAYER_CAPSULE_RADIUS = 0.3;
export const PLAYER_CAPSULE_HALF_HEIGHT = 0.55;
/** 胶囊中心到脚底的距离 */
export const PLAYER_CENTER_TO_FEET = PLAYER_CAPSULE_HALF_HEIGHT + PLAYER_CAPSULE_RADIUS;

/** 固定物理步长 60Hz，单帧最多追 3 次子步防死亡螺旋 */
const FIXED_DT = 1 / 60;
const MAX_SUBSTEPS = 3;
/** 最大可行走坡度（与 CharacterController 一致为 50°） */
const MIN_WALKABLE_NORMAL_Y = Math.cos(THREE.MathUtils.degToRad(50));
/** 胶囊净空检测四向偏移半径（略小于胶囊半径 0.3m 留出皮肤余量） */
const HEADROOM_PROBE_RADIUS = 0.28;
const HEADROOM_OFFSETS: ReadonlyArray<readonly [number, number]> = [
  [0, 0],
  [HEADROOM_PROBE_RADIUS, 0],
  [-HEADROOM_PROBE_RADIUS, 0],
  [0, HEADROOM_PROBE_RADIUS],
  [0, -HEADROOM_PROBE_RADIUS],
];
const SAFE_GROUND_RADII: ReadonlyArray<number> = [1.5, 3, 5, 8, 12, 18];

let rapierModulePromise: Promise<RapierModule> | null = null;

/** 单例动态加载并初始化 Rapier WASM（彻底移出首屏主 JS 包） */
async function loadRapier(): Promise<RapierModule> {
  if (!rapierModulePromise) {
    rapierModulePromise = import('@dimforge/rapier3d-compat')
      .then(async (mod) => {
        const rapier = mod.default;
        await rapier.init();
        return rapier;
      })
      .catch((error) => {
        rapierModulePromise = null;
        throw error;
      });
  }
  return rapierModulePromise;
}

function yieldFrame(): Promise<void> {
  if (typeof requestAnimationFrame === 'function') {
    return new Promise((resolve) => {
      requestAnimationFrame(() => resolve());
    });
  }
  return new Promise((resolve) => {
    setTimeout(resolve, 0);
  });
}

/**
 * 物理世界：懒加载 Rapier3D，仅消费碰撞包 GLB 或预烘焙快照，
 * 渲染模型绝不进入物理引擎（渲染与物理彻底解耦）。
 */
export class PhysicsWorld {
  readonly world: World;

  private readonly rapier: RapierModule;
  private readonly groundBody: RigidBody;
  private readonly colliderNames = new Map<number, string>();
  private readonly reusableRay: Ray;
  private readonly identityMatrix = new THREE.Matrix4();
  private readonly tmpVertex = new THREE.Vector3();

  private playerBody: RigidBody | null = null;
  private playerCollider: Collider | null = null;
  private accumulator = 0;
  private _ready: boolean;
  private disposed = false;

  get ready(): boolean {
    return this._ready && !this.disposed;
  }

  static async create(): Promise<PhysicsWorld> {
    const rapier = await loadRapier();
    const world = new rapier.World({ x: 0, y: -9.81, z: 0 });
    world.timestep = FIXED_DT;
    const groundBody = world.createRigidBody(rapier.RigidBodyDesc.fixed());
    return new PhysicsWorld(rapier, world, groundBody, false);
  }

  /** 从预烘焙 Rapier 二进制快照瞬间恢复物理世界（失败时抛错供调用方回退 create()） */
  static async createFromSnapshot(bytes: Uint8Array): Promise<PhysicsWorld> {
    if (!bytes || bytes.byteLength === 0) {
      throw new Error('物理快照为空，无法恢复');
    }
    const rapier = await loadRapier();
    let world: World;
    try {
      world = rapier.World.restoreSnapshot(bytes);
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      throw new Error(`物理快照反序列化失败: ${detail}`);
    }

    if (!world || world.colliders.len() === 0) {
      try {
        world?.free();
      } catch {
        // 忽略清理异常
      }
      throw new Error('物理快照校验失败：恢复后的世界不包含静态碰撞体');
    }

    let groundBody: RigidBody | null = null;
    world.forEachRigidBody((body) => {
      if (!groundBody && body.isFixed()) {
        groundBody = body;
      }
    });
    if (!groundBody) {
      groundBody = world.createRigidBody(rapier.RigidBodyDesc.fixed());
    }

    world.timestep = FIXED_DT;
    world.step();
    return new PhysicsWorld(rapier, world, groundBody, true);
  }

  private constructor(
    rapier: RapierModule,
    world: World,
    groundBody: RigidBody,
    ready: boolean,
  ) {
    this.rapier = rapier;
    this.world = world;
    this.groundBody = groundBody;
    this._ready = ready;
    this.reusableRay = new rapier.Ray({ x: 0, y: 0, z: 0 }, { x: 0, y: -1, z: 0 });
  }

  /** 将单个碰撞 Mesh 转换为静态 Trimesh 碰撞体，返回新增三角面数 */
  private addMeshTrimesh(mesh: THREE.Mesh, colliderIndex: number): number {
    const geometry = mesh.geometry;
    const position = geometry?.getAttribute('position');
    if (!position || position.count < 3) return 0;

    const vertexCount = position.count;
    const vertices = new Float32Array(vertexCount * 3);
    const isIdentity = mesh.matrixWorld.equals(this.identityMatrix);
    const vertex = this.tmpVertex;

    for (let i = 0; i < vertexCount; i += 1) {
      const x = position.getX(i);
      const y = position.getY(i);
      const z = position.getZ(i);
      if (isIdentity) {
        vertices[i * 3] = x;
        vertices[i * 3 + 1] = y;
        vertices[i * 3 + 2] = z;
      } else {
        vertex.set(x, y, z).applyMatrix4(mesh.matrixWorld);
        vertices[i * 3] = vertex.x;
        vertices[i * 3 + 1] = vertex.y;
        vertices[i * 3 + 2] = vertex.z;
      }
    }

    let indices: Uint32Array;
    if (geometry.index) {
      const source = geometry.index.array;
      if (source.length < 3) return 0;
      indices = new Uint32Array(source.length);
      for (let i = 0; i < source.length; i += 1) indices[i] = source[i];
    } else {
      indices = new Uint32Array(vertexCount);
      for (let i = 0; i < vertexCount; i += 1) indices[i] = i;
    }

    const desc = this.rapier.ColliderDesc.trimesh(vertices, indices);
    const collider = this.world.createCollider(desc, this.groundBody);
    this.colliderNames.set(collider.handle, mesh.name || `collider_${colliderIndex}`);
    return Math.floor(indices.length / 3);
  }

  /** 同步遍历碰撞包所有 Mesh（应用完整世界矩阵）创建静态 Trimesh 碰撞体（保持向后兼容） */
  addStaticTrimeshes(root: THREE.Object3D): { colliders: number; triangles: number } {
    if (this.disposed) return { colliders: 0, triangles: 0 };
    root.updateMatrixWorld(true);

    let colliders = 0;
    let triangles = 0;

    root.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh) return;
      const addedTris = this.addMeshTrimesh(mesh, colliders);
      if (addedTris > 0) {
        colliders += 1;
        triangles += addedTris;
      }
    });

    // 查询管线在 step 中更新，创建碰撞体后先推进一次，保证射线立即可用
    this.world.timestep = FIXED_DT;
    this.world.step();
    this._ready = true;

    return { colliders, triangles };
  }

  /**
   * 分帧异步构建静态 Trimesh 碰撞体，单帧预算默认 6ms，避免主线程长帧冻结。
   * 返回成功构建的总三角面数。
   */
  async addStaticTrimeshesAsync(root: THREE.Object3D, budgetMs = 6): Promise<number> {
    if (this.disposed) return 0;
    root.updateMatrixWorld(true);

    const meshes: THREE.Mesh[] = [];
    root.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (mesh.isMesh && mesh.geometry?.getAttribute('position')) {
        meshes.push(mesh);
      }
    });

    const budget = Math.max(1, budgetMs);
    let colliders = 0;
    let triangles = 0;
    let sliceStart = performance.now();

    for (let i = 0; i < meshes.length; i += 1) {
      if (this.disposed) return triangles;
      const addedTris = this.addMeshTrimesh(meshes[i], colliders);
      if (addedTris > 0) {
        colliders += 1;
        triangles += addedTris;
      }

      if (i + 1 < meshes.length && performance.now() - sliceStart >= budget) {
        await yieldFrame();
        if (this.disposed) return triangles;
        sliceStart = performance.now();
      }
    }

    if (this.disposed) return triangles;
    this.world.timestep = FIXED_DT;
    this.world.step();
    this._ready = true;
    return triangles;
  }

  /** 创建步行角色控制器：自动上台阶 + 贴地吸附 */
  createCharacterController(): KinematicCharacterController {
    const controller = this.world.createCharacterController(0.02);
    controller.setUp({ x: 0, y: 1, z: 0 });
    controller.enableAutostep(0.32, 0.15, true);
    controller.enableSnapToGround(0.4);
    controller.setMaxSlopeClimbAngle(THREE.MathUtils.degToRad(50));
    controller.setMinSlopeSlideAngle(THREE.MathUtils.degToRad(38));
    controller.setApplyImpulsesToDynamicBodies(false);
    controller.setSlideEnabled(true);
    return controller;
  }

  /** 显式移除角色控制器，防止 WASM 堆泄漏 */
  removeCharacterController(controller: KinematicCharacterController): void {
    if (this.disposed) return;
    try {
      this.world.removeCharacterController(controller);
    } catch {
      // 已随世界释放时忽略
    }
  }

  /** 创建运动学玩家胶囊体（若已存在旧玩家体则先安全移除） */
  createPlayerBody(x: number, y: number, z: number): PlayerBody {
    if (this.playerBody && !this.disposed) {
      try {
        this.world.removeRigidBody(this.playerBody);
      } catch {
        // 忽略重复移除
      }
      this.playerBody = null;
      this.playerCollider = null;
    }

    const bodyDesc = this.rapier.RigidBodyDesc.kinematicPositionBased().setTranslation(x, y, z);
    const body = this.world.createRigidBody(bodyDesc);
    const colliderDesc = this.rapier.ColliderDesc.capsule(
      PLAYER_CAPSULE_HALF_HEIGHT,
      PLAYER_CAPSULE_RADIUS,
    );
    const collider = this.world.createCollider(colliderDesc, body);
    this.playerBody = body;
    this.playerCollider = collider;
    this.world.timestep = FIXED_DT;
    this.world.step();
    return { body, collider };
  }

  private setReusableRay(
    ox: number,
    oy: number,
    oz: number,
    dx: number,
    dy: number,
    dz: number,
  ): Ray {
    this.reusableRay.origin.x = ox;
    this.reusableRay.origin.y = oy;
    this.reusableRay.origin.z = oz;
    this.reusableRay.dir.x = dx;
    this.reusableRay.dir.y = dy;
    this.reusableRay.dir.z = dz;
    return this.reusableRay;
  }

  /**
   * 安全地面高度查询：从 (x, startY, z) 向下投射射线，返回地面 Y（零 Ray 分配）。
   * 未命中返回 null（调用方必须回退到安全高度，避免传送时掉到地底）。
   */
  raycastGroundY(x: number, z: number, startY: number, maxDistance = 600): number | null {
    if (this.disposed) return null;
    const ray = this.setReusableRay(x, startY, z, 0, -1, 0);
    const hit = this.world.castRay(
      ray,
      maxDistance,
      true,
      undefined,
      undefined,
      this.playerCollider ?? undefined,
    );
    if (!hit) return null;
    return startY - hit.timeOfImpact;
  }

  /** 带命中法线坡度校验的地面查询：要求 normal.y >= cos(50°)，过滤陡坡与墙沿 */
  private raycastWalkableGroundY(
    x: number,
    z: number,
    startY: number,
    maxDistance = 600,
  ): number | null {
    if (this.disposed) return null;
    const ray = this.setReusableRay(x, startY, z, 0, -1, 0);
    const hit = this.world.castRayAndGetNormal(
      ray,
      maxDistance,
      true,
      undefined,
      undefined,
      this.playerCollider ?? undefined,
    );
    if (!hit) return null;
    if (hit.normal.y < MIN_WALKABLE_NORMAL_Y) return null;
    return startY - hit.timeOfImpact;
  }

  /**
   * 头顶与胶囊水平净空检查：中心 + 四向 0.28m 偏移射线同时无遮挡，
   * 避免传送落脚点卡进柱子、门框或墙角。
   */
  hasHeadroom(x: number, y: number, z: number, height = 1.75): boolean {
    if (this.disposed) return false;
    const castDistance = Math.max(0.1, height - 0.3);
    const originY = y + 0.3;
    const exclude = this.playerCollider ?? undefined;

    for (let i = 0; i < HEADROOM_OFFSETS.length; i += 1) {
      const [ox, oz] = HEADROOM_OFFSETS[i];
      const ray = this.setReusableRay(x + ox, originY, z + oz, 0, 1, 0);
      const hit = this.world.castRay(ray, castDistance, true, undefined, undefined, exclude);
      if (hit !== null) return false;
    }
    return true;
  }

  /** 仅中心细射线头顶净空检查（用于单面网格法线异常时的温和兜底） */
  private hasCenterHeadroom(x: number, y: number, z: number, height = 1.75): boolean {
    if (this.disposed) return false;
    const ray = this.setReusableRay(x, y + 0.3, z, 0, 1, 0);
    const hit = this.world.castRay(
      ray,
      Math.max(0.1, height - 0.3),
      true,
      undefined,
      undefined,
      this.playerCollider ?? undefined,
    );
    return hit === null;
  }

  /** 在 (x, z) 附近寻找可站立的安全地面（先正下方，再向外环形扩散；校验坡度与胶囊净空） */
  findSafeGround(x: number, z: number, startY: number, height = 1.75): SafeGround | null {
    if (this.disposed) return null;

    const directWalkable = this.raycastWalkableGroundY(x, z, startY);
    if (directWalkable !== null && this.hasHeadroom(x, directWalkable, z, height)) {
      return { x, y: directWalkable, z };
    }

    for (let r = 0; r < SAFE_GROUND_RADII.length; r += 1) {
      const radius = SAFE_GROUND_RADII[r];
      for (let i = 0; i < 8; i += 1) {
        const angle = (i / 8) * Math.PI * 2;
        const px = x + Math.cos(angle) * radius;
        const pz = z + Math.sin(angle) * radius;
        const ground = this.raycastWalkableGroundY(px, pz, startY);
        if (ground === null) continue;
        if (!this.hasHeadroom(px, ground, pz, height)) continue;
        return { x: px, y: ground, z: pz };
      }
    }

    // 极端回退：部分局部单面碰撞体法线可能向下，用基础射线 + 中心净空兜底避免传送失效
    const fallbackDirect = this.raycastGroundY(x, z, startY);
    if (fallbackDirect !== null && this.hasCenterHeadroom(x, fallbackDirect, z, height)) {
      return { x, y: fallbackDirect, z };
    }

    return null;
  }

  getColliderName(handle: number): string | undefined {
    return this.colliderNames.get(handle);
  }

  /** 固定 60Hz 步长累加器（单帧最多追 3 次子步防死亡螺旋） */
  step(dt: number): void {
    if (this.disposed || dt <= 0) return;
    const clampedDt = Math.min(dt, 0.05);
    this.accumulator = Math.min(this.accumulator + clampedDt, FIXED_DT * MAX_SUBSTEPS);
    this.world.timestep = FIXED_DT;

    let substeps = 0;
    while (this.accumulator >= FIXED_DT && substeps < MAX_SUBSTEPS) {
      this.world.step();
      this.accumulator -= FIXED_DT;
      substeps += 1;
    }
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this._ready = false;
    this.playerBody = null;
    this.playerCollider = null;
    this.colliderNames.clear();
    this.world.free();
  }
}
