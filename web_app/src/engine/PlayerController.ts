import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { Collider } from '@dimforge/rapier3d-compat';
import type { Landmark, LandmarksData, PlayerMode, Pose2D, TourKeyframe } from '../types';
import { detectMobile } from '../hooks/useIsMobile';
import { PhysicsWorld, PLAYER_CAPSULE_RADIUS, PLAYER_CENTER_TO_FEET } from './PhysicsWorld';
import type { TerrainHeightfield } from './TerrainHeightfield';

export type VirtualAction = 'forward' | 'back' | 'left' | 'right' | 'run' | 'jump';

export interface PlayerControllerCallbacks {
  onModeChange?: (mode: PlayerMode) => void;
  onTourStep?: (index: number, name: string) => void;
  onFootstep?: (sprint: boolean) => void;
}

export interface PlayerControllerOptions {
  heightfield?: TerrainHeightfield | null;
  ensurePhysics?: () => Promise<PhysicsWorld | null>;
}

const EYE_HEIGHT = 1.65;
const WALK_SPEED = 4.4;
const RUN_SPEED = 9.2;
const WALK_STEP_RATE = 1.85;
const RUN_STEP_RATE = 2.45;
const MIN_STEP_SPEED = 0.12;
const JUMP_SPEED = 5.4;
const GRAVITY = 18;
const MAX_WALK_SUBSTEP = 1 / 60;
const MAX_WALK_SUBSTEPS = 3;
const JUMP_BUFFER_SECONDS = 0.12;
const COYOTE_TIME_SECONDS = 0.1;
const TOUR_BLEND_SECONDS = 1.8;
const TOUR_HOLD_SECONDS = 3.5;
const LOOK_SENSITIVITY = 0.0032;
const TOUCH_LOOK_SENSITIVITY = 0.0042;
const DRAG_THRESHOLD_PX = 4;

const MOVEMENT_CODES = new Set([
  'KeyW',
  'KeyA',
  'KeyS',
  'KeyD',
  'ArrowUp',
  'ArrowDown',
  'ArrowLeft',
  'ArrowRight',
  'Space',
]);

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

interface OrbitTween {
  fromPos: THREE.Vector3;
  fromTarget: THREE.Vector3;
  toPos: THREE.Vector3;
  toTarget: THREE.Vector3;
  t: number;
  duration: number;
}

interface TourState {
  phase: 'blend' | 'run' | 'hold';
  t: number;
  index: number;
  fromPos: THREE.Vector3;
  fromTarget: THREE.Vector3;
}

interface WalkPose {
  x: number;
  y: number;
  z: number;
  yaw: number;
  pitch: number;
}

/**
 * 玩家控制器：orbit（鸟瞰沙盘）/ walk（1.65m 第一人称真物理步行）/ tour（关键帧巡游）三模式无缝切换。
 * 支持首屏零 Rapier 启动（配合 TerrainHeightfield O(1) 防钻地）与后台/按需物理世界热挂载。
 */
export class PlayerController {
  private readonly camera: THREE.PerspectiveCamera;
  private readonly domElement: HTMLElement;
  private readonly data: LandmarksData;
  private readonly callbacks: PlayerControllerCallbacks;
  private readonly ensurePhysics?: () => Promise<PhysicsWorld | null>;

  private physics: PhysicsWorld | null;
  private heightfield: TerrainHeightfield | null;
  private readonly controls: OrbitControls;
  private controller: ReturnType<PhysicsWorld['createCharacterController']> | null = null;
  private body: ReturnType<PhysicsWorld['createPlayerBody']>['body'] | null = null;
  private collider: ReturnType<PhysicsWorld['createPlayerBody']>['collider'] | null = null;
  private colliderFilter: ((collider: Collider) => boolean) | undefined = undefined;

  private physicsLoadPromise: Promise<PhysicsWorld | null> | null = null;
  private pendingWalkRequestId = 0;
  private physicsGroundedOnce = false;
  private disposed = false;

  private mode: PlayerMode = 'orbit';
  private walkSpeedMultiplier = 1;
  private yaw = 0;
  private pitch = 0;
  private velY = 0;
  private grounded = false;
  private coyoteTimer = 0;
  private jumpBufferTimer = 0;
  private readonly playerPos = new THREE.Vector3();
  private lastWalk: WalkPose | null = null;
  private readonly lastWalkStorage: WalkPose = { x: 0, y: 0, z: 0, yaw: 0, pitch: 0 };
  private stepPhase = 0;
  private bobOffset = 0;
  private readonly reducedMotion =
    typeof window !== 'undefined' &&
    (window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches ?? false);

  private readonly keys = new Set<string>();
  private readonly virtualInput: Record<VirtualAction, boolean> = {
    forward: false,
    back: false,
    left: false,
    right: false,
    run: false,
    jump: false,
  };

  /** 虚拟摇杆模拟量 + 平滑后的实际输入 */
  private readonly virtualMove = { x: 0, y: 0, sprint: false };
  private smoothMoveX = 0;
  private smoothMoveY = 0;
  private jumpQueued = false;

  private dragging = false;
  private lookPointerId: number | null = null;
  private pointerDownX = 0;
  private pointerDownY = 0;
  private lastPointerX = 0;
  private lastPointerY = 0;
  private pointerMovedBeyondThreshold = false;
  private lastPointerWasDrag = false;

  private orbitTween: OrbitTween | null = null;
  private tour: TourState = {
    phase: 'blend',
    t: 0,
    index: -1,
    fromPos: new THREE.Vector3(),
    fromTarget: new THREE.Vector3(),
  };

  private readonly keyframes: TourKeyframe[];
  private readonly tourDuration: number;
  private readonly positionCurve: THREE.CatmullRomCurve3;
  private readonly targetCurve: THREE.CatmullRomCurve3;

  // 热路径零 GC 复用缓冲对象
  private readonly tmpTarget = new THREE.Vector3();
  private readonly tmpDir = new THREE.Vector3();
  private readonly tmpTourStartPos = new THREE.Vector3();
  private readonly tmpTourStartTarget = new THREE.Vector3();
  private readonly tmpDesired = { x: 0, y: 0, z: 0 };
  private readonly tmpNext = { x: 0, y: 0, z: 0 };
  private readonly lastOrbitGroundCamPos = new THREE.Vector3(NaN, NaN, NaN);
  private lastOrbitGroundY: number | null = null;

  constructor(
    camera: THREE.PerspectiveCamera,
    domElement: HTMLElement,
    physics: PhysicsWorld | null,
    data: LandmarksData,
    callbacks: PlayerControllerCallbacks = {},
    options: PlayerControllerOptions = {},
  ) {
    this.camera = camera;
    this.domElement = domElement;
    this.physics = null;
    this.heightfield = options.heightfield ?? null;
    this.ensurePhysics = options.ensurePhysics;
    this.data = data;
    this.callbacks = callbacks;

    this.camera.rotation.order = 'YXZ';

    this.controls = new OrbitControls(camera, domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.screenSpacePanning = false;
    this.controls.minDistance = 4;
    this.controls.maxDistance = 1300;
    this.controls.minPolarAngle = 0.05;
    // 限制俯仰角，防止相机钻到地面以下
    this.controls.maxPolarAngle = THREE.MathUtils.degToRad(86);
    // 鸟瞰移动端手势：单指旋转、双指捏合缩放 + 平移，并加大阻尼防误触
    this.controls.touches = {
      ONE: THREE.TOUCH.ROTATE,
      TWO: THREE.TOUCH.DOLLY_PAN,
    };
    if (detectMobile()) {
      this.controls.dampingFactor = 0.12;
      this.controls.rotateSpeed = 0.75;
      this.controls.zoomSpeed = 0.85;
      this.controls.panSpeed = 0.85;
    } else {
      this.controls.rotateSpeed = 0.55;
      this.controls.zoomSpeed = 0.9;
      this.controls.panSpeed = 0.9;
    }

    this.keyframes = [...data.tour_keyframes].sort((a, b) => a.time - b.time);
    this.tourDuration =
      this.keyframes.length > 0 ? this.keyframes[this.keyframes.length - 1].time : 0;
    if (this.keyframes.length > 0) {
      this.tmpTourStartPos.fromArray(this.keyframes[0].position);
      this.tmpTourStartTarget.fromArray(this.keyframes[0].target);
    }
    this.positionCurve = new THREE.CatmullRomCurve3(
      this.keyframes.map((k) => new THREE.Vector3(...k.position)),
      false,
      'centripetal',
    );
    this.targetCurve = new THREE.CatmullRomCurve3(
      this.keyframes.map((k) => new THREE.Vector3(...k.target)),
      false,
      'centripetal',
    );

    this.initSpawnPoseWithoutPhysics();
    if (physics) {
      this.attachPhysics(physics);
    }

    this.bindEvents();
  }

  // ---------------------------------------------------------------- 公共 API

  /** 注入或热替换物理世界（供后台预热或按需初始化完成后调用） */
  attachPhysics(physics: PhysicsWorld): void {
    if (this.disposed) return;
    if (this.physics === physics && this.controller && this.body && this.collider) {
      if (physics.ready && !this.physicsGroundedOnce) {
        this.alignInitialSpawnWithPhysics();
      }
      return;
    }

    if (this.physics && this.controller) {
      this.physics.removeCharacterController(this.controller);
    }

    this.physics = physics;
    this.controller = physics.createCharacterController();

    const basePose = this.lastWalk ?? this.lastWalkStorage;
    const centerY = basePose.y + PLAYER_CENTER_TO_FEET + 0.03;
    const player = physics.createPlayerBody(basePose.x, centerY, basePose.z);
    this.body = player.body;
    this.collider = player.collider;

    const playerHandle = player.collider.handle;
    this.colliderFilter = (other: Collider) => other.handle !== playerHandle;
    this.lastOrbitGroundCamPos.set(NaN, NaN, NaN);

    if (physics.ready && !this.physicsGroundedOnce) {
      this.alignInitialSpawnWithPhysics();
    }
  }

  /** 设置或更新 2D 轻量地形高度场（鸟瞰防钻地零 WASM 查表） */
  setHeightfield(hf: TerrainHeightfield | null): void {
    this.heightfield = hf;
    this.lastOrbitGroundCamPos.set(NaN, NaN, NaN);
  }

  /**
   * 指示当前是否处于拖拽/指针捕获态或刚刚完成一次拖拽视角操作。
   * 供画布轻点地标拾取逻辑过滤步行视角拖拽与误触。
   */
  wasDragOrCaptured(): boolean {
    if (this.dragging || this.lookPointerId !== null) return true;
    return this.lastPointerWasDrag;
  }

  getMode(): PlayerMode {
    return this.mode;
  }

  setWalkSpeedMultiplier(multiplier: number): void {
    this.walkSpeedMultiplier = Number.isFinite(multiplier) ? Math.max(0, multiplier) : 1;
  }

  setMode(mode: PlayerMode): void {
    const reqId = ++this.pendingWalkRequestId;

    if (mode === this.mode) return;

    if (mode === 'walk' && !this.hasReadyPhysics()) {
      void this.ensurePhysicsAndRun(reqId, () => {
        this.applyModeTransition('walk', true);
      });
      return;
    }

    this.applyModeTransition(mode, true);
  }

  /** Orbit 模式平滑飞抵；Walk 模式射线定位安全地面后传送 */
  flyToLandmark(landmark: Landmark): void {
    if (this.mode === 'walk') {
      this.teleportNearLandmark(landmark);
      return;
    }
    if (this.mode === 'tour') {
      this.setMode('orbit');
    }

    const toPos = new THREE.Vector3(...landmark.camera_pos);
    const toTarget = new THREE.Vector3(...landmark.camera_target);
    const distance = this.camera.position.distanceTo(toPos);
    this.orbitTween = {
      fromPos: this.camera.position.clone(),
      fromTarget: this.controls.target.clone(),
      toPos,
      toTarget,
      t: 0,
      duration: clamp(distance / 150, 1.0, 2.8),
    };
  }

  /** 切换到步行模式并一次性传送到地标附近（消除先归位再跳转的双重闪烁） */
  walkToLandmark(landmark: Landmark): void {
    const reqId = ++this.pendingWalkRequestId;

    if (!this.hasReadyPhysics()) {
      void this.ensurePhysicsAndRun(reqId, () => {
        this.enterWalkDirectAtLandmark(landmark);
      });
      return;
    }

    this.enterWalkDirectAtLandmark(landmark);
  }

  /** 重置回牌坊：Orbit 飞抵牌坊机位，其余模式回到出生点步行视角 */
  resetToGate(): void {
    if (this.mode === 'orbit') {
      const gate =
        this.data.landmarks.find((item) => item.id === 'gate_paifang') ?? this.data.landmarks[0];
      if (gate) this.flyToLandmark(gate);
      return;
    }

    const reqId = ++this.pendingWalkRequestId;
    if (!this.hasReadyPhysics()) {
      void this.ensurePhysicsAndRun(reqId, () => {
        this.applyModeTransition('walk', false);
        this.respawn(true);
      });
      return;
    }

    if (this.mode !== 'walk') {
      this.applyModeTransition('walk', false);
    }
    this.respawn(true);
  }

  /** 直接设定鸟瞰机位（初始化 / 重置视角用） */
  setOrbitView(position: THREE.Vector3, target: THREE.Vector3): void {
    this.camera.position.copy(position);
    this.controls.target.copy(target);
    this.camera.lookAt(target);
    this.controls.update();
  }

  /** 触控屏虚拟按键（旧版方向键兼容） */
  setVirtualInput(action: VirtualAction, active: boolean): void {
    const wasActive = this.virtualInput[action];
    this.virtualInput[action] = active;
    if (action === 'jump' && active && !wasActive) {
      this.queueJumpInput();
    }
  }

  /** 契约兼容别名：同 setVirtualInput */
  setVirtualAction(action: VirtualAction, active: boolean): void {
    this.setVirtualInput(action, active);
  }

  /**
   * 虚拟摇杆模拟量（左下角 360° 摇杆调用）
   * @param x 横向偏移，右为正 [-1, 1]
   * @param y 纵向偏移，前为正 [-1, 1]
   * @param sprint 推到外圈（magnitude > 0.82）自动疾跑
   */
  setVirtualMove(x: number, y: number, sprint: boolean): void {
    this.virtualMove.x = clamp(x, -1, 1);
    this.virtualMove.y = clamp(y, -1, 1);
    this.virtualMove.sprint = sprint;
    if (x === 0 && y === 0) {
      this.smoothMoveX = 0;
      this.smoothMoveY = 0;
    }
  }

  /** 触控跳跃键：设置 120ms 跳跃缓冲窗口，着地或土狼时间内即刻起跳 */
  triggerJump(): void {
    this.queueJumpInput();
  }

  /** 视角回正：恢复面向中轴牌坊的初始朝向（不改变站立位置） */
  resetView(): void {
    const spawn = this.data.spawn_point;
    this.yaw = Math.atan2(-spawn.forward[0], -spawn.forward[2]);
    this.pitch = Math.asin(clamp(spawn.forward[1], -1, 1));
    if (this.mode === 'walk') {
      this.syncCamera();
    }
  }

  getPose(): Pose2D {
    if (this.mode === 'walk') {
      return { x: this.playerPos.x, y: this.playerPos.y, z: this.playerPos.z, yaw: this.yaw };
    }
    this.camera.getWorldDirection(this.tmpDir);
    return {
      x: this.camera.position.x,
      y: this.camera.position.y,
      z: this.camera.position.z,
      yaw: Math.atan2(-this.tmpDir.x, -this.tmpDir.z),
    };
  }

  /** 契约兼容别名：同 getPose */
  getPose2D(): Pose2D {
    return this.getPose();
  }

  update(dt: number): void {
    if (this.mode === 'orbit') {
      this.updateOrbit(dt);
    } else if (this.mode === 'walk') {
      this.updateWalk(dt);
    } else {
      this.updateTour(dt);
    }
  }

  /** 物理步进之后同步相机（步行模式相机跟随胶囊体） */
  syncCamera(): void {
    if (this.mode !== 'walk') return;
    if (!this.body) {
      this.camera.position.set(
        this.playerPos.x,
        this.playerPos.y + EYE_HEIGHT + this.bobOffset,
        this.playerPos.z,
      );
      this.camera.rotation.set(this.pitch, this.yaw, 0, 'YXZ');
      return;
    }

    const translation = this.body.translation();
    this.playerPos.set(translation.x, translation.y - PLAYER_CENTER_TO_FEET, translation.z);
    this.camera.position.set(
      translation.x,
      translation.y + (EYE_HEIGHT - PLAYER_CENTER_TO_FEET) + this.bobOffset,
      translation.z,
    );
    this.camera.rotation.set(this.pitch, this.yaw, 0, 'YXZ');

    if (this.playerPos.y < this.data.world_bounds.min[1] - 30) {
      // 兜底：万一掉出世界边界，回到出生点
      this.respawn(true);
    }
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.pendingWalkRequestId += 1;
    this.clearAllInputs();
    this.unbindEvents();

    if (this.physics && this.controller) {
      this.physics.removeCharacterController(this.controller);
    }
    this.controller = null;
    this.body = null;
    this.collider = null;
    this.colliderFilter = undefined;
    this.physics = null;
    this.heightfield = null;
    this.controls.dispose();
  }

  // ---------------------------------------------------------------- 物理懒加载协调

  private hasReadyPhysics(): boolean {
    return Boolean(this.physics && this.physics.ready && this.controller && this.body && this.collider);
  }

  private async ensurePhysicsAndRun(reqId: number, onReady: () => void): Promise<void> {
    if (!this.ensurePhysics) {
      // 若已有 physics 实例但尚未 attach，直接挂载后运行
      if (this.physics && this.controller && this.body && this.collider) {
        onReady();
      }
      return;
    }

    if (!this.physicsLoadPromise) {
      this.physicsLoadPromise = this.ensurePhysics()
        .catch(() => null)
        .finally(() => {
          this.physicsLoadPromise = null;
        });
    }

    const loaded = await this.physicsLoadPromise;
    if (this.disposed || reqId !== this.pendingWalkRequestId || !loaded) return;

    this.attachPhysics(loaded);
    if (this.disposed || reqId !== this.pendingWalkRequestId) return;
    onReady();
  }

  private applyModeTransition(mode: PlayerMode, restoreLastWalk: boolean): void {
    const previous = this.mode;
    if (previous === mode) return;

    if (previous === 'walk') {
      this.camera.position.y -= this.bobOffset;
      this.bobOffset = 0;
      this.stepPhase = 0;
    }

    this.mode = mode;
    this.orbitTween = null;
    this.dragging = false;
    this.lookPointerId = null;
    this.jumpQueued = false;
    this.jumpBufferTimer = 0;
    this.coyoteTimer = 0;

    if (mode === 'orbit') {
      this.enterOrbit(previous);
    } else if (mode === 'walk') {
      this.enterWalk(restoreLastWalk);
    } else {
      this.enterTour();
    }

    this.callbacks.onModeChange?.(mode);
  }

  private enterWalkDirectAtLandmark(landmark: Landmark): void {
    if (this.mode !== 'walk') {
      this.applyModeTransition('walk', false);
    }
    this.teleportNearLandmark(landmark);
  }

  // ---------------------------------------------------------------- 模式进入

  private setCameraNear(near: number): void {
    if (this.camera.near === near) return;
    this.camera.near = near;
    this.camera.updateProjectionMatrix();
  }

  private enterOrbit(previous: PlayerMode): void {
    this.controls.enabled = true;
    this.setCameraNear(1);

    if (previous === 'walk' || previous === 'tour') {
      // 从当前视线无缝接管：把 Orbit 目标点放在视线前方
      this.camera.getWorldDirection(this.tmpDir);
      this.tmpTarget.copy(this.camera.position).addScaledVector(this.tmpDir, 60);
      const bounds = this.data.world_bounds;
      this.tmpTarget.x = clamp(this.tmpTarget.x, bounds.min[0], bounds.max[0]);
      this.tmpTarget.z = clamp(this.tmpTarget.z, bounds.min[2], bounds.max[2]);
      this.tmpTarget.y = clamp(this.tmpTarget.y, bounds.min[1], bounds.max[1] + 80);
      this.controls.target.copy(this.tmpTarget);
    }
    this.controls.update();
  }

  private enterWalk(restoreLastWalk: boolean): void {
    this.controls.enabled = false;
    this.setCameraNear(0.3);
    if (!restoreLastWalk) return;

    const pose = this.lastWalk;
    if (pose) {
      this.placePlayer(pose.x, pose.y, pose.z);
      this.yaw = pose.yaw;
      this.pitch = pose.pitch;
      this.syncCamera();
    } else {
      this.respawn(true);
    }
  }

  private enterTour(): void {
    this.controls.enabled = false;
    this.setCameraNear(0.5);
    this.camera.getWorldDirection(this.tmpDir);
    this.tour.phase = 'blend';
    this.tour.t = 0;
    this.tour.index = -1;
    this.tour.fromPos.copy(this.camera.position);
    this.tour.fromTarget.copy(this.camera.position).addScaledVector(this.tmpDir, 60);
  }

  // ---------------------------------------------------------------- 每帧更新

  private sampleOrbitGroundY(camX: number, camY: number, camZ: number): number | null {
    // 1) 首选 2D 地形高度场：O(1) 零 WASM、零穿透反转
    if (this.heightfield) {
      const hfGround = this.heightfield.sampleGroundY(camX, camZ);
      if (hfGround !== null) return hfGround;
    }

    // 2) 回退 Rapier 射线：仅在相机移动且接近可能地形高度时查询，起点始终位于地形之上防穿地失效
    if (!this.physics || !this.physics.ready) return null;

    const boundsMaxY = this.data.world_bounds.max[1];
    if (camY > boundsMaxY + 15) return null;

    const dx = camX - this.lastOrbitGroundCamPos.x;
    const dy = camY - this.lastOrbitGroundCamPos.y;
    const dz = camZ - this.lastOrbitGroundCamPos.z;
    if (dx * dx + dy * dy + dz * dz < 0.0025) {
      return this.lastOrbitGroundY;
    }

    const startY = Math.max(camY + 4, boundsMaxY + 10);
    const ground = this.physics.raycastGroundY(camX, camZ, startY);
    this.lastOrbitGroundCamPos.set(camX, camY, camZ);
    this.lastOrbitGroundY = ground;
    return ground;
  }

  private updateOrbit(dt: number): void {
    const tween = this.orbitTween;
    if (tween) {
      tween.t += dt;
      const k = Math.min(1, tween.t / tween.duration);
      const e = easeInOutCubic(k);
      this.camera.position.lerpVectors(tween.fromPos, tween.toPos, e);
      this.controls.target.lerpVectors(tween.fromTarget, tween.toTarget, e);
      this.camera.lookAt(this.controls.target);
      if (k >= 1) {
        this.orbitTween = null;
        this.controls.update();
      }
    } else {
      this.controls.update();
    }

    const bounds = this.data.world_bounds;
    this.controls.target.x = clamp(this.controls.target.x, bounds.min[0], bounds.max[0]);
    this.controls.target.z = clamp(this.controls.target.z, bounds.min[2], bounds.max[2]);
    this.controls.target.y = clamp(this.controls.target.y, bounds.min[1], bounds.max[1] + 120);

    // 防止相机钻入地形（优先高度场 O(1)，无高度场时使用高起点射线防反向穿透）
    const ground = this.sampleOrbitGroundY(
      this.camera.position.x,
      this.camera.position.y,
      this.camera.position.z,
    );
    if (ground !== null && this.camera.position.y < ground + 0.8) {
      this.camera.position.y = ground + 0.8;
    }
  }

  private updateWalk(dt: number): void {
    if (!this.controller || !this.body || !this.collider || dt <= 0) return;

    // 虚拟摇杆模拟量平滑加减速（帧率无关），与键盘输入自然叠加
    const smooth = 1 - Math.exp(-12 * dt);
    this.smoothMoveX += (this.virtualMove.x - this.smoothMoveX) * smooth;
    this.smoothMoveY += (this.virtualMove.y - this.smoothMoveY) * smooth;

    const forward =
      (this.isActive('KeyW', 'ArrowUp', 'forward') ? 1 : 0) -
      (this.isActive('KeyS', 'ArrowDown', 'back') ? 1 : 0) +
      this.smoothMoveY;
    const strafe =
      (this.isActive('KeyD', 'ArrowRight', 'right') ? 1 : 0) -
      (this.isActive('KeyA', 'ArrowLeft', 'left') ? 1 : 0) +
      this.smoothMoveX;
    const running =
      this.keys.has('ShiftLeft') ||
      this.keys.has('ShiftRight') ||
      this.virtualInput.run ||
      this.virtualMove.sprint;
    const speed = (running ? RUN_SPEED : WALK_SPEED) * this.walkSpeedMultiplier;

    let vx = 0;
    let vz = 0;
    const magnitude = Math.hypot(forward, strafe);
    if (magnitude > 0.001 && speed > 0) {
      const scale = Math.min(1, magnitude) / magnitude;
      const f = forward * scale;
      const s = strafe * scale;
      const sin = Math.sin(this.yaw);
      const cos = Math.cos(this.yaw);
      vx = (-sin * f + cos * s) * speed;
      vz = (-cos * f - sin * s) * speed;
    }

    // 持续按住空格或虚拟跳跃键时刷新 120ms 跳跃缓冲
    if (this.keys.has('Space') || this.virtualInput.jump) {
      this.jumpBufferTimer = JUMP_BUFFER_SECONDS;
    }

    // 固定最大子步拆分（<= 1/60s，最多 3 子步），防止低帧 20fps 单步 2m 穿透同时保证高刷 120Hz 丝滑
    const clampedDt = Math.min(dt, MAX_WALK_SUBSTEP * MAX_WALK_SUBSTEPS);
    const substeps = Math.max(1, Math.min(MAX_WALK_SUBSTEPS, Math.ceil(clampedDt / MAX_WALK_SUBSTEP)));
    const subDt = clampedDt / substeps;

    const bounds = this.data.world_bounds;
    const minX = bounds.min[0] + PLAYER_CAPSULE_RADIUS;
    const maxX = bounds.max[0] - PLAYER_CAPSULE_RADIUS;
    const minZ = bounds.min[2] + PLAYER_CAPSULE_RADIUS;
    const maxZ = bounds.max[2] - PLAYER_CAPSULE_RADIUS;

    let totalMovedX = 0;
    let totalMovedZ = 0;

    for (let s = 0; s < substeps; s += 1) {
      if (this.grounded) {
        this.coyoteTimer = COYOTE_TIME_SECONDS;
      } else if (this.coyoteTimer > 0) {
        this.coyoteTimer = Math.max(0, this.coyoteTimer - subDt);
      }

      if (this.jumpBufferTimer > 0) {
        this.jumpBufferTimer = Math.max(0, this.jumpBufferTimer - subDt);
      }

      const wantsJump = this.jumpBufferTimer > 0 || this.jumpQueued;
      const canJump = this.grounded || this.coyoteTimer > 0;

      if (wantsJump && canJump) {
        this.velY = JUMP_SPEED;
        this.grounded = false;
        this.coyoteTimer = 0;
        this.jumpBufferTimer = 0;
        this.jumpQueued = false;
      } else if (this.grounded) {
        this.velY = -2;
      } else {
        this.velY = Math.max(this.velY - GRAVITY * subDt, -40);
      }

      this.tmpDesired.x = vx * subDt;
      this.tmpDesired.y = this.velY * subDt;
      this.tmpDesired.z = vz * subDt;

      this.controller.computeColliderMovement(
        this.collider,
        this.tmpDesired,
        undefined,
        undefined,
        this.colliderFilter,
      );

      const movement = this.controller.computedMovement();
      const translation = this.body.translation();
      const rawNextX = translation.x + movement.x;
      const rawNextY = translation.y + movement.y;
      const rawNextZ = translation.z + movement.z;

      // 水平软围栏：防止玩家绕过缺口走出地图边界坠入虚空
      const clampedX = clamp(rawNextX, minX, maxX);
      const clampedZ = clamp(rawNextZ, minZ, maxZ);

      this.tmpNext.x = clampedX;
      this.tmpNext.y = rawNextY;
      this.tmpNext.z = clampedZ;

      this.body.setTranslation(this.tmpNext, true);
      this.body.setNextKinematicTranslation(this.tmpNext);
      this.grounded = this.controller.computedGrounded();
      if (this.grounded && this.velY < 0) {
        this.velY = -2;
      }

      totalMovedX += clampedX - translation.x;
      totalMovedZ += clampedZ - translation.z;
    }

    // 单帧内消耗掉旧触发标志，避免空中误点 5 秒后落地自跳
    this.jumpQueued = false;

    const horizSpeed = Math.hypot(vx, vz);
    const moved =
      this.grounded && this.velY <= 0 && horizSpeed > 0.0001
        ? (totalMovedX * vx + totalMovedZ * vz) / horizSpeed
        : 0;
    this.updateStride(clampedDt, moved, speed, running);

    this.lastWalkStorage.x = this.tmpNext.x;
    this.lastWalkStorage.y = this.tmpNext.y - PLAYER_CENTER_TO_FEET;
    this.lastWalkStorage.z = this.tmpNext.z;
    this.lastWalkStorage.yaw = this.yaw;
    this.lastWalkStorage.pitch = this.pitch;
    this.lastWalk = this.lastWalkStorage;
  }

  private updateStride(dt: number, moved: number, speed: number, sprint: boolean): void {
    let target = 0;
    if (dt > 0 && speed > 0 && moved > MIN_STEP_SPEED * dt) {
      // 按移动方向统计实际位移，过滤墙面回推和横向的解穿透位移。
      const pace = Math.min(1, moved / (speed * dt));
      this.stepPhase +=
        (sprint ? RUN_STEP_RATE : WALK_STEP_RATE) * this.walkSpeedMultiplier * pace * dt;
      if (this.stepPhase >= 1) {
        this.stepPhase -= 1;
        this.callbacks.onFootstep?.(sprint);
      }
      if (!this.reducedMotion) {
        const amplitude = (sprint ? 0.022 : 0.016) * pace;
        target = -Math.cos(this.stepPhase * Math.PI * 2) * amplitude;
      }
    } else {
      this.stepPhase = 0;
    }

    this.bobOffset = THREE.MathUtils.damp(this.bobOffset, target, 18, dt);
    if (target === 0 && Math.abs(this.bobOffset) < 0.0001) this.bobOffset = 0;
  }

  private updateTour(dt: number): void {
    if (this.keyframes.length < 2) return;
    const tour = this.tour;
    tour.t += dt;

    if (tour.phase === 'blend') {
      const k = Math.min(1, tour.t / TOUR_BLEND_SECONDS);
      const e = easeInOutCubic(k);
      this.camera.position.lerpVectors(tour.fromPos, this.tmpTourStartPos, e);
      this.tmpTarget.lerpVectors(tour.fromTarget, this.tmpTourStartTarget, e);
      this.camera.lookAt(this.tmpTarget);
      if (k >= 1) {
        tour.phase = 'run';
        tour.t = 0;
        tour.index = -1;
      }
      return;
    }

    if (tour.phase === 'hold') {
      if (tour.t >= TOUR_HOLD_SECONDS) {
        this.camera.getWorldDirection(this.tmpDir);
        tour.phase = 'blend';
        tour.t = 0;
        tour.index = -1;
        tour.fromPos.copy(this.camera.position);
        tour.fromTarget.copy(this.camera.position).addScaledVector(this.tmpDir, 60);
      }
      return;
    }

    const count = this.keyframes.length;
    const time = Math.min(tour.t, this.tourDuration);
    let index = 0;
    while (index < count - 2 && time >= this.keyframes[index + 1].time) {
      index += 1;
    }
    const start = this.keyframes[index].time;
    const end = this.keyframes[index + 1].time;
    const weight = end > start ? (time - start) / (end - start) : 1;
    const u = clamp((index + weight) / (count - 1), 0, 1);

    this.positionCurve.getPoint(u, this.camera.position);
    this.targetCurve.getPoint(u, this.tmpTarget);
    this.camera.lookAt(this.tmpTarget);

    if (tour.index !== index) {
      tour.index = index;
      this.callbacks.onTourStep?.(index, this.keyframes[index].name);
    }

    if (tour.t >= this.tourDuration) {
      tour.phase = 'hold';
      tour.t = 0;
    }
  }

  // ---------------------------------------------------------------- 传送 / 出生

  private initSpawnPoseWithoutPhysics(): void {
    const spawn = this.data.spawn_point;
    const feetY = spawn.position[1] - spawn.height_above_ground_m;
    const x = spawn.position[0];
    const z = spawn.position[2];
    this.yaw = Math.atan2(-spawn.forward[0], -spawn.forward[2]);
    this.pitch = Math.asin(clamp(spawn.forward[1], -1, 1));
    this.playerPos.set(x, feetY, z);
    this.lastWalkStorage.x = x;
    this.lastWalkStorage.y = feetY;
    this.lastWalkStorage.z = z;
    this.lastWalkStorage.yaw = this.yaw;
    this.lastWalkStorage.pitch = this.pitch;
    this.lastWalk = this.lastWalkStorage;
  }

  private alignInitialSpawnWithPhysics(): void {
    if (!this.physics || !this.physics.ready) return;
    this.physicsGroundedOnce = true;
    const spawn = this.data.spawn_point;
    const ground = this.physics.findSafeGround(
      spawn.position[0],
      spawn.position[2],
      spawn.position[1] + 2,
    );
    const feetY = ground ? ground.y : spawn.position[1] - spawn.height_above_ground_m;
    const x = ground ? ground.x : spawn.position[0];
    const z = ground ? ground.z : spawn.position[2];
    this.placePlayer(x, feetY, z);
    this.lastWalkStorage.x = x;
    this.lastWalkStorage.y = feetY;
    this.lastWalkStorage.z = z;
    this.lastWalkStorage.yaw = this.yaw;
    this.lastWalkStorage.pitch = this.pitch;
    this.lastWalk = this.lastWalkStorage;
  }

  private placePlayer(x: number, feetY: number, z: number): void {
    const bounds = this.data.world_bounds;
    const safeX = clamp(x, bounds.min[0] + PLAYER_CAPSULE_RADIUS, bounds.max[0] - PLAYER_CAPSULE_RADIUS);
    const safeZ = clamp(z, bounds.min[2] + PLAYER_CAPSULE_RADIUS, bounds.max[2] - PLAYER_CAPSULE_RADIUS);
    const centerY = feetY + PLAYER_CENTER_TO_FEET + 0.03;

    this.tmpNext.x = safeX;
    this.tmpNext.y = centerY;
    this.tmpNext.z = safeZ;

    if (this.body) {
      this.body.setTranslation(this.tmpNext, true);
      this.body.setNextKinematicTranslation(this.tmpNext);
    }
    this.velY = 0;
    this.grounded = false;
    this.coyoteTimer = 0;
    this.stepPhase = 0;
    this.bobOffset = 0;
    this.playerPos.set(safeX, feetY, safeZ);
  }

  private respawn(notify: boolean): void {
    const spawn = this.data.spawn_point;
    const ground = this.physics?.ready
      ? this.physics.findSafeGround(spawn.position[0], spawn.position[2], spawn.position[1] + 2)
      : null;
    const feetY = ground ? ground.y : spawn.position[1] - spawn.height_above_ground_m;
    const x = ground ? ground.x : spawn.position[0];
    const z = ground ? ground.z : spawn.position[2];
    this.placePlayer(x, feetY, z);
    this.yaw = Math.atan2(-spawn.forward[0], -spawn.forward[2]);
    this.pitch = Math.asin(clamp(spawn.forward[1], -1, 1));
    this.lastWalkStorage.x = x;
    this.lastWalkStorage.y = feetY;
    this.lastWalkStorage.z = z;
    this.lastWalkStorage.yaw = this.yaw;
    this.lastWalkStorage.pitch = this.pitch;
    this.lastWalk = this.lastWalkStorage;
    if (notify) {
      this.syncCamera();
    }
  }

  private teleportNearLandmark(landmark: Landmark): void {
    if (!this.physics || !this.physics.ready) return;

    let ground = null;
    if (landmark.walk_pos) {
      const [wx, wy, wz] = landmark.walk_pos;
      ground = this.physics.findSafeGround(wx, wz, wy + 1.2);
    } else {
      // 无专用 walk_pos 的地标：优先从地标基点低空向下搜索，避免高空 camera_pos(40-60m) 误传上建筑屋顶
      const [lx, ly, lz] = landmark.position;
      ground = this.physics.findSafeGround(lx, lz, ly + 2.5);
      if (!ground) {
        const [cx, cy, cz] = landmark.camera_pos;
        const cappedStartY = Math.min(cy + 0.5, ly + 10);
        ground = this.physics.findSafeGround(cx, cz, cappedStartY);
      }
      if (!ground) {
        const [cx, cy, cz] = landmark.camera_pos;
        ground = this.physics.findSafeGround(cx, cz, cy + 0.5);
      }
    }

    if (!ground) {
      this.respawn(true);
      return;
    }

    this.placePlayer(ground.x, ground.y, ground.z);
    const dx = landmark.position[0] - ground.x;
    const dz = landmark.position[2] - ground.z;
    if (Math.hypot(dx, dz) > 0.5) {
      this.yaw = Math.atan2(-dx, -dz);
    }
    this.pitch = 0.06;
    this.lastWalkStorage.x = ground.x;
    this.lastWalkStorage.y = ground.y;
    this.lastWalkStorage.z = ground.z;
    this.lastWalkStorage.yaw = this.yaw;
    this.lastWalkStorage.pitch = this.pitch;
    this.lastWalk = this.lastWalkStorage;
    this.syncCamera();
  }

  private interruptTour(): void {
    if (this.mode !== 'tour') return;

    const cam = this.camera.position;
    let ground: number | null = this.heightfield
      ? this.heightfield.sampleGroundY(cam.x, cam.z)
      : null;
    if (ground === null && this.physics?.ready) {
      ground = this.physics.raycastGroundY(cam.x, cam.z, cam.y + 0.5);
    }
    const heightAboveGround = ground === null ? Number.POSITIVE_INFINITY : cam.y - ground;

    this.camera.getWorldDirection(this.tmpDir);
    const yaw = Math.atan2(-this.tmpDir.x, -this.tmpDir.z);
    const pitch = Math.asin(clamp(this.tmpDir.y, -1, 1));

    // 贴近地面且物理已就绪：先确认安全地面再一次性接管步行，消除先切模式归位再覆盖的闪烁
    if (ground !== null && heightAboveGround < 3.2 && this.hasReadyPhysics() && this.physics) {
      const safe = this.physics.findSafeGround(cam.x, cam.z, cam.y + 0.5);
      if (safe) {
        this.applyModeTransition('walk', false);
        this.placePlayer(safe.x, safe.y, safe.z);
        this.yaw = yaw;
        this.pitch = pitch;
        this.lastWalkStorage.x = safe.x;
        this.lastWalkStorage.y = safe.y;
        this.lastWalkStorage.z = safe.z;
        this.lastWalkStorage.yaw = yaw;
        this.lastWalkStorage.pitch = pitch;
        this.lastWalk = this.lastWalkStorage;
        this.syncCamera();
        return;
      }
    }

    this.setMode('orbit');
  }

  // ---------------------------------------------------------------- 输入事件与状态保护

  private queueJumpInput(): void {
    this.jumpQueued = true;
    this.jumpBufferTimer = JUMP_BUFFER_SECONDS;
  }

  private clearAllInputs(): void {
    this.keys.clear();
    this.virtualInput.forward = false;
    this.virtualInput.back = false;
    this.virtualInput.left = false;
    this.virtualInput.right = false;
    this.virtualInput.run = false;
    this.virtualInput.jump = false;
    this.virtualMove.x = 0;
    this.virtualMove.y = 0;
    this.virtualMove.sprint = false;
    this.smoothMoveX = 0;
    this.smoothMoveY = 0;
    this.jumpQueued = false;
    this.jumpBufferTimer = 0;
    this.dragging = false;
    this.pointerMovedBeyondThreshold = false;
    this.lastPointerWasDrag = false;
    if (this.lookPointerId !== null) {
      const pid = this.lookPointerId;
      this.lookPointerId = null;
      try {
        if (this.domElement.hasPointerCapture(pid)) {
          this.domElement.releasePointerCapture(pid);
        }
      } catch {
        // 忽略释放异常
      }
    }
  }

  private isActive(codeA: string, codeB: string, virtualAction: VirtualAction): boolean {
    return this.keys.has(codeA) || this.keys.has(codeB) || this.virtualInput[virtualAction];
  }

  private readonly onKeyDown = (event: KeyboardEvent): void => {
    const target = event.target as HTMLElement | null;
    if (
      target &&
      (target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.tagName === 'SELECT' ||
        target.isContentEditable)
    ) {
      return;
    }

    // 组合键（如 Cmd+Tab / Ctrl+W / Alt+Tab）放行并清空移动键，彻底防止粘滞
    if (event.metaKey || event.ctrlKey || event.altKey) {
      this.keys.clear();
      return;
    }

    if (event.repeat) return;

    if (MOVEMENT_CODES.has(event.code)) {
      if (this.mode === 'tour') {
        this.interruptTour();
      }
      if (this.mode === 'walk') {
        event.preventDefault();
      }
    }
    if (event.code === 'Space' && this.mode === 'walk') {
      this.queueJumpInput();
    }
    this.keys.add(event.code);
  };

  private readonly onKeyUp = (event: KeyboardEvent): void => {
    if (event.code === 'MetaLeft' || event.code === 'MetaRight') {
      this.keys.clear();
      return;
    }
    this.keys.delete(event.code);
  };

  private readonly onBlur = (): void => {
    this.clearAllInputs();
  };

  private readonly onVisibilityChange = (): void => {
    if (typeof document !== 'undefined' && document.hidden) {
      this.clearAllInputs();
    }
  };

  private readonly onPointerDown = (event: PointerEvent): void => {
    this.lastPointerWasDrag = false;
    this.pointerMovedBeyondThreshold = false;

    if (this.mode === 'tour') {
      this.interruptTour();
      return;
    }
    if (this.mode === 'orbit') {
      this.orbitTween = null;
      return;
    }
    if (this.mode !== 'walk') return;
    // 鼠标严格限定左键，避免右键弹出上下文菜单吞掉 pointerup 导致视角永久锁死
    if (event.pointerType !== 'touch' && event.button !== 0) return;
    if (this.lookPointerId !== null) return;

    // 触屏只接管右半屏滑动环顾：与左下角摇杆按 pointerId (touch.identifier) 完全隔离
    if (event.pointerType === 'touch' && event.clientX < window.innerWidth * 0.5) return;

    this.dragging = true;
    this.lookPointerId = event.pointerId;
    this.pointerDownX = event.clientX;
    this.pointerDownY = event.clientY;
    this.lastPointerX = event.clientX;
    this.lastPointerY = event.clientY;
    try {
      this.domElement.setPointerCapture(event.pointerId);
    } catch {
      // 某些环境下指针捕获可能失败，忽略即可
    }
  };

  private readonly onPointerMove = (event: PointerEvent): void => {
    if (!this.dragging || this.mode !== 'walk') return;
    if (event.pointerId !== this.lookPointerId) return;
    const dx = event.clientX - this.lastPointerX;
    const dy = event.clientY - this.lastPointerY;
    this.lastPointerX = event.clientX;
    this.lastPointerY = event.clientY;

    if (
      !this.pointerMovedBeyondThreshold &&
      Math.hypot(event.clientX - this.pointerDownX, event.clientY - this.pointerDownY) >=
        DRAG_THRESHOLD_PX
    ) {
      this.pointerMovedBeyondThreshold = true;
      this.lastPointerWasDrag = true;
    }

    // 第一人称 FPS / 手游视角手感：向右滑 → 向右转，向上滑 → 向上看
    const sensitivity = event.pointerType === 'touch' ? TOUCH_LOOK_SENSITIVITY : LOOK_SENSITIVITY;
    this.yaw -= dx * sensitivity;
    this.pitch = clamp(this.pitch - dy * sensitivity, -1.45, 1.45);
  };

  private readonly onPointerUp = (event: PointerEvent): void => {
    if (event.pointerId !== this.lookPointerId) return;
    this.lastPointerWasDrag = this.pointerMovedBeyondThreshold;
    this.dragging = false;
    this.lookPointerId = null;
    this.pointerMovedBeyondThreshold = false;
    try {
      if (this.domElement.hasPointerCapture(event.pointerId)) {
        this.domElement.releasePointerCapture(event.pointerId);
      }
    } catch {
      // ignore
    }
  };

  private readonly onLostPointerCapture = (event: PointerEvent): void => {
    if (event.pointerId !== this.lookPointerId) return;
    this.dragging = false;
    this.lookPointerId = null;
    this.pointerMovedBeyondThreshold = false;
    this.lastPointerWasDrag = true;
  };

  private readonly onWheel = (): void => {
    if (this.mode === 'tour') {
      this.interruptTour();
      return;
    }
    if (this.mode === 'orbit') {
      this.orbitTween = null;
    }
  };

  private bindEvents(): void {
    window.addEventListener('keydown', this.onKeyDown);
    window.addEventListener('keyup', this.onKeyUp);
    window.addEventListener('blur', this.onBlur);
    document.addEventListener('visibilitychange', this.onVisibilityChange);
    this.domElement.addEventListener('pointerdown', this.onPointerDown);
    this.domElement.addEventListener('pointermove', this.onPointerMove);
    this.domElement.addEventListener('pointerup', this.onPointerUp);
    this.domElement.addEventListener('pointercancel', this.onPointerUp);
    this.domElement.addEventListener('lostpointercapture', this.onLostPointerCapture);
    this.domElement.addEventListener('wheel', this.onWheel, { passive: true });
  }

  private unbindEvents(): void {
    window.removeEventListener('keydown', this.onKeyDown);
    window.removeEventListener('keyup', this.onKeyUp);
    window.removeEventListener('blur', this.onBlur);
    document.removeEventListener('visibilitychange', this.onVisibilityChange);
    this.domElement.removeEventListener('pointerdown', this.onPointerDown);
    this.domElement.removeEventListener('pointermove', this.onPointerMove);
    this.domElement.removeEventListener('pointerup', this.onPointerUp);
    this.domElement.removeEventListener('pointercancel', this.onPointerUp);
    this.domElement.removeEventListener('lostpointercapture', this.onLostPointerCapture);
    this.domElement.removeEventListener('wheel', this.onWheel);
  }
}
