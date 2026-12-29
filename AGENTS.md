---
description: 中山纪念中学 3D 校园漫游系统（d:\3d-jizhong）工程经验、性能红线与防复发规范
---

# 项目开发与优化铁律（AGENTS.md）

本文档沉淀自本仓库 Phase 0 + Phase 1 全系统百倍级性能与稳定性改造及真机 WebGL 实测排雷经验。**后续任何代码修改、模型修订、脚本编写与发版构建都必须严格遵守，防止已解决的问题回归。**

---

## 一、3D 资产导出与离线优化管线铁律

1. **严禁直接运行历史脚本覆盖现网资产**
   - [blender_pipeline/export_upstream_web.py](blender_pipeline/export_upstream_web.py) 对应早期第 18 版坐标，必须保留 `--allow-legacy-overwrite` 拦截门禁；严禁直接覆盖 `web_app/public/assets/` 破坏第 31 版校准体系。
   - 严禁盲信过时的 `web_app/public/assets/export_report.json` 作为资产指标依据，任何资产排查与验收必须直接解析磁盘 GLB 二进制与 [assets-manifest.json](web_app/public/assets/assets-manifest.json)。

2. **严禁制造 GLB 孤儿僵尸数据与反复有损重压**
   - 任何增量裁剪/替换脚本删除 `nodes` 后，必须执行**全图可达性 GC**（回收未引用的 `meshes` / `accessors` / `bufferViews` / `materials` 并紧缩 BIN），严禁只删节点留死数据（历史曾致 `zone_02` 膨胀 66%、`campus_collider` 膨胀 53.5% 垃圾字节）。
   - 修改源 GLB、地标或小地图后，必须运行统一优化管线并在保留只读源资产的前提下生成交付产物：
     ```bash
     cd web_app
     npm run optimize-assets   # 依次运行 optimize-aux-assets.py 与 optimize-web-assets.mjs
     npm run build
     ```
   - 生产渲染资产统一走离线调色板 PBR 预合批 + 120m 空间分块 + `EXT_meshopt_compression` + 各向同性 `KHR_mesh_quantization`（`half <= 500` 用 INT16 局部位置量化，超大跨度背景板保留 Float32），所有顶点属性 stride 严格保持 **4 字节对齐**（`_MAT_ID` 用 `UNSIGNED_SHORT` 4B、`NORMAL` 用 `SNORM8` 4B），严禁退回数千个碎 Draco primitive 与客户端主线程同步合批。

3. **调色板合批与 Tier-0 全校宏观壳零穿帮红线**
   - **特殊材质必须物理隔离**：调色板仅收编无贴图不透明纯色 PBR（含昼夜自发光类）；活跃湖面（保留原始材质名供 `WaterSurface` 与点击拾取湖泊）、带贴图材质、透明 `BLEND` 材质必须独立保留。
   - **严禁跨 `_MAT_ID` 合并后减面**：生成 `campus_macro_shell` 时必须严格**先按 `matId` 独立分组再简化**，保证每个三角形 3 个顶点 `_MAT_ID` 100% 一致，杜绝片元插值扫过随机调色板引发的红白斜纹与黑块。
   - **严禁一刀切全量加 `LockBorder`**：仅对水平地面/广场/校道（`|ny| > 0.85` 占比 `> 0.6`）启用 `LockBorder` + 紧误差（核心块 `0.004`）防广场黑洞与草地穿插；立体远景构件不加 `LockBorder` 防止树叶/瓦片/雕花使宏观壳体积失控暴涨。
   - **核心前景块必须按 AABB 最近点距离判定与排序**：`isCoreTile` 与分块加载 `priority` 必须按**分块 AABB 到出生点 `(0, 1.71, 23)` 的最近点距离**计算，严禁用分块中心点距离（否则贴身左侧建筑如皓东堂会误判为远景块、触发粗聚类导致外红砖墙塌缩露出内米黄墙）；核心前景块禁用二次粗聚类兜底。

4. **碰撞体与辅助资产瘦身红线**
   - 碰撞体 GLB 严禁携带 `NORMAL` 与 `TEXCOORD`（仅导出 `POSITION` + `indices`）。
   - **可通行区白名单零减面**：地面、道路、广场、楼梯、台阶、坡道、桥面、门洞、跑道、球场、台地、连廊、石岸必须 100% 保留原始面数，严禁对建筑做粗暴凸包封死门洞或抹平台阶。
   - 新增或改动地标必须确保每个地标具备合法地面 `walk_pos`（拒绝仅留 40–60m 高空 `camera_pos` 导致步行误传上屋顶）。
   - 小地图底图无透明像素时严禁输出 RGBA PNG（统一 `640×1292` RGB WebP + PNG 兜底）；前端 `landmarks` 必须剥离 `blender_*` / `survey` / `verification` 离线字段并 minify；`terrain_contours.json` 必须保持紧凑格式（禁止 `indent=2` 膨胀 3 倍）。

---

## 二、首屏架构、3D 渲染引擎与 WebGL 稳定性铁律

1. **首屏秒出完整校园，严禁串行瀑布流与物理阻塞**
   - 默认进入鸟瞰模式，首屏仅并行拉取 `assets-manifest.json` + 调色板 + 32 KB 地形高度场 + Tier-0 全校宏观壳（含活跃水体），严禁在移动端串行等待碰撞包或 16 MB 单区精模才进入画面，杜绝“进场只有中轴线”。
   - 后台高精分块必须并发流式拉取（移动端 2 路 / 桌面 4 路），离屏 `await renderer.compileAsync()` 预热并按每帧时间片预算（3–4ms）分批挂载，与对应 `shell_<tileId>` **同帧原子切换**并释放旧壳；高精网格上传 GPU 后释放 JS 堆 CPU 顶点镜像（`BufferAttribute.onUpload`），加载完成后销毁闲置 `dracoLoader` Worker 防止移动端 Safari OOM 闪退。

2. **零免费损耗红线**
   - **严禁将 WebGL `preserveDrawingBuffer` 设为 `true`**：明信片截图必须通过同步 `renderForScreenshot()` 直接以 `renderer.domElement` 绘制到离屏明信片 Canvas，不得破坏移动端 TBDR GPU 零拷贝 Swapchain 翻转，也避免全分辨率 PNG 中转编解码卡顿。
   - **严禁未做拓扑水密校验就一刀切改 `FrontSide`**：在无离线闭流形+正法线校验保障前，建筑与植被材质保持 `DoubleSide` 防止单面薄片破洞穿帮。
   - **严禁运行期触发同步 Shader 重编译**：`WaterSurface` 必须保留稳定 `customProgramCacheKey` 并用 uniform 切换画质；`NightAccents` 点光不得通过切换 `visible` 改变 `NUM_POINT_LIGHTS` 引发全校同步重编译卡顿。
   - **严禁对百万级渲染面做暴力射线拾取**：`pickLandmark` 必须走轻量 Tier-0 代理 + AABB 距离剪枝 + 低模湖面（`<0.5ms`），既不依赖懒加载的物理碰撞体，也不依赖已释放的 Tier-1 CPU 顶点数组。

3. **WebGL 生命周期与异常自愈标配**
   - 必须保持 `document.visibilitychange` 后台暂停渲染循环（恢复可见时重置 `lastTime`、`fpsTime`、`lowFpsStreak` 与降质冷却，防止后台烧电与切回误降 DPR）。
   - 必须保持 `webglcontextlost`（`preventDefault()` + 暂停 + 通知 UI）与 `webglcontextrestored` 自愈逻辑。
   - `WorldEngine.init()` 每个 `await` 后必须检查 `this.disposed` 防止组件卸载竞态泄漏；`dispose()` 与分块释放必须递归清理材质所有贴图（保护共享调色板纹理与水波法线纹理不被误释放）。

---

## 三、物理引擎、操控状态机与音频稳定性铁律

1. **Rapier 必须彻底移出首屏主包并按需/空闲异步加载**
   - `PhysicsWorld.ts` 严禁顶层静态 `import RAPIER from '@dimforge/rapier3d-compat'`（仅用 `import type` + 单例动态 `import()`）；主线程构建碰撞体必须使用分帧让步 `addStaticTrimeshesAsync` 并在完成后立即 `disposeObjectTree(colliderRoot)`。

2. **非步行零物理步进 + 固定步长防穿模**
   - `orbit` / `tour` 模式下严禁每帧调用 `physics.step(dt)`；鸟瞰防钻地优先走 `TerrainHeightfield.sampleGroundY()` O(1) 查表；若回退射线则必须从 `Math.max(camY + 4, bounds.max[1] + 10)` 向下投射，禁止仅从 `cam.y` 往下射导致穿地后反向失效。
   - 步行物理必须维持 `1/60s` 固定步长累加器（每帧最多 3 子步），防止不同刷新率手感漂移与 20fps 单步 2m 穿透楼板；保持水平 `world_bounds` 软围栏、120ms 跳跃缓冲、100ms 土狼时间与热路径零临时对象/闭包分配。

3. **操控防卡死与音频防泄漏爆音**
   - `PlayerController` 必须全量监听 `lostpointercapture`、`pointercancel`、`window.blur`、`visibilitychange` 并在触发时清零 `keys`、`virtualMove`、`virtualInput`、`jumpQueued`、`dragging`、`lookPointerId`；非触控视角拖动限定 `event.button === 0`；键盘事件排除表单/`contentEditable`/修饰组合键/`repeat`；`dispose()` 显式移除 `CharacterController`。
   - `AmbientAudio` 必须监听 `visibilitychange` 后台停定时器并 `ctx.suspend()`；`triggerBirdCluster` / `triggerBell` / `playFootstep` 入口必须强校验 `ctx.state === 'running' && !document.hidden`；用 `osc.onended` 精确清理节点（禁止墙钟 `setTimeout` 提前截断爆音）；兼容 iOS `'interrupted'` 状态恢复；白天断开虫鸣子图释放 ~50% DSP。

---

## 四、前端 React UI、构建打包与交付验收铁律

1. **禁止高频状态驱动 React 重渲染与布局抖动**
   - FPS 必须走非响应式瞬态订阅通道（`<FpsBadge />` 直写 `textContent`），禁止写入 Zustand 触发整棵 `TopBar` 重渲染。
   - `FloatingLabels` 与 `Minimap` 必须挂载到 `engine.addFrameListener` 与 3D 渲染帧同步，禁止独立 `setInterval(60ms)`；禁止在帧循环或 `touchmove` 中反复读 `offsetWidth` / `getBoundingClientRect`（改用 `ResizeObserver` 或 `touchstart/resize` 缓存）；进度条动效用 `transform: scaleX()` 禁止改 `width`。
   - `Minimap` 静/动双层 Canvas 严格分离，`selectedId` 与玩家位姿严禁触发静态底图/等高线重建。
   - `useIsMobile` 保持模块级单源 `useSyncExternalStore` + rAF 合并（全局唯一监听，输入聚焦期间防软键盘误切视口）。

2. **移动端 GPU 合成器与交付健壮性**
   - 严禁给 66 个浮动标签或移动端密集小药丸逐个加 `backdrop-filter: blur` 压垮移动端 WebGL 合成器。
   - 保持 `vite.config.ts` 拆分 `rapier`/`three`/`react-vendor`/`icons`、`React.lazy` 懒加载非首屏组件、构建 `dist/` 自动剔除未引用的旧 `zones/` 与 `colliders/` 并预生成 `.br`/`.gz`、兼容子路径的 Service Worker（内容哈希资产 Cache-First，manifest/HTML Network-First），以及全局 `ErrorBoundary` + 带超时的 `fetch` 与运行时 Schema 校验。
   - 明信片导出 `URL.revokeObjectURL` 必须延迟释放（>=1000ms），避免移动端下载尚未启动即失效。

3. **工程与发版必检项**
   - `web_app/package.json` 已声明 `"type": "module"`：Node ESM 脚本加载无 `module.exports` 的浏览器脚本（如 `draco_wasm_wrapper.js`）不可直接 `require()`，须用 `fs.readFileSync` + `new Function` CommonJS 包装读取。
   - **视觉验收必须双态核查**：每次修改资产管线或渲染引擎后，必须在真实浏览器同时核查**首帧宏观壳过渡画面**与**高精替换完成画面**（及桌面/移动端控制台 0 错误、0 失败请求），严禁只看最终稳态截图漏掉首帧过渡穿帮。
