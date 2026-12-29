# 中山纪念中学 3D 校园漫游 · 全量精修交接清单与优化铁律（PR #1 起至 `1c35815`）

> **交接范围**：2026-12-29 从合并 PR #1（`ae75a5f`）起至最新精修提交 `1c35815`（共 8 个提交，已推送 `origin/main`）  
> **资产与缓存版本**：`CAMPUS_ASSET_REVISION = 'campus-staff-highrise-v2'`，`sw.js` 缓存 `jz-campus-v2`  
> **当前构建与回归状态**：`npm run optimize-assets`、`npm run build`（`tsc --noEmit && vite build`）、`node scripts/verify-campus-assets.mjs`（8/8 项全通过，含 4 组 Rapier 真机步行碰撞与 68 个地标落脚点校验）

---

## 一、提交时间线总览（从 PR #1 起）

| 提交哈希 | 时间 | 核心内容 |
| --- | --- | --- |
| `ae75a5f` | 12:29 | 合并校园地图、等高线与建筑校准更新（PR #1） |
| `3115d87` | 12:31 | 修复 PR #1 合并后的文档入口、水面材质与漫游交互问题 |
| `2a89ac4` | 12:56 | 补全山体外壳并清理山内残留、还原男生宿舍三区 B 座精细模型与原版前端风格 |
| `49bdee8` | 13:26 | 摆正男生宿舍三区 A 座并按实拍重建 5 层回字形精细模型与可步入中庭 |
| `f98704b` | 13:29 | 合并新科学馆中庭精修更新并与男生宿舍三区 A 座同步发布 |
| `ea269c1` | 13:33 | 按实拍图重建职工宿舍片区 3 栋 10 层高层红砖住宅楼 |
| `66f86d0` | 18:52 | 修复近期更新审核问题：恢复前端功能与布局、补齐中庭碰撞并同步小地图底图 |
| `1c35815` | 22:42 | 完成全系统性能优化管线（Phase 0 + Phase 1）与翠亨实拍精细化升级（纪中号/浣霞亭可步行、物理楼 1934、特征树木、水面光影及 `AGENTS.md`） |

---

## 二、全量精修与改造成果明细

### 1. PR #1 基础校准与修复（`ae75a5f`、`3115d87`）
- **平面与地形基准校准**：以第 31 版校园定位图与早期定向图校准全校比例，裁切西南校界并重铺校道；接入 5 m 间隔等高线（`web_app/public/assets/terrain_contours.json`）与西南坡地、云顶路球场台地。
- **重点片区重构**：新增 `academies_v50.glb` 与 `academies_v50_collider.glb`（高一/高二/高三学堂、书香园、香山书房、天象馆、旧艺术馆、图书馆、新科学馆、兰溪湖与状元桥、逸仙湖驳岸等）；重定位庆龄广场、校正庆龄堂正立面、补建双泳池与附房及升旗台配套用房。
- **合并后修复**：修正文档入口链接、水面材质识别与漫游交互问题。

### 2. 山体、宿舍群与新科学馆精修（`2a89ac4` ~ `66f86d0`）
- **山体外壳与残留清理**：补全山体外壳地形，清理山体内穿模残留构件。
- **男生宿舍三区 B 座**：按实拍还原精细建筑模型，并同步恢复原版前端界面风格与布局。
- **男生宿舍三区 A 座**（[rebuild-boys-dorm-3a.py](web_app/scripts/rebuild-boys-dorm-3a.py)）：摆正建筑朝向，按实拍重建 5 层回字形精细模型与可步入中庭，补齐中庭可行走碰撞。
- **新科学馆中庭精修**（[refine-science-courtyard.py](web_app/scripts/refine-science-courtyard.py)）：精修新科学馆中庭景观与立面细节，补齐中庭碰撞。
- **职工宿舍高层住宅群**（[v50-northwest-dorms.py](web_app/scripts/v50-northwest-dorms.py)）：按实拍重建 3 栋 10 层高层红砖住宅楼。
- **前端与小地图同步**（`66f86d0`）：修复审核发现的前端功能与布局问题，新增 [render-minimap-bg.py](web_app/scripts/render-minimap-bg.py) 同步重渲染小地图底图。

### 3. Phase 0 + Phase 1 全系统性能优化管线（合入 `1c35815`）

| 核心优化维度 | 改造前基线 | 改造后目标 / 现状 | 真实提升 |
| --- | --- | --- | --- |
| **客户端主线程几何合批**（`mergeUtils`） | 500–3,500 ms（后台 25+ 次锯齿冻结） | **0 ms**（离线调色板预合批淘汰运行时合批） | **100x+ / 彻底消除** |
| **首屏物理阻塞 & 鸟瞰物理 CPU** | 移动端首屏阻塞 1.5–4 s+；鸟瞰每帧空跑 WASM `step` + 41.6 万面射线 | 首屏 **0 ms**；鸟瞰 **0 次 WASM**（32 KB 高度场 O(1) 查表） | **100x+ / 彻底消除** |
| **静态点击地标拾取**（`pickLandmark`） | 80–350 ms（312 万渲染面暴力射线遍历） | **<0.2–0.5 ms**（Tier-0 轻量代理 + AABB 剪枝 + 湖面） | **160x–300x↑** |
| **后台分区合入单帧最大冻结** | 500–2,500 ms（同步 VBO + Shader + 阴影重绘） | **<8 ms**（异步 `compileAsync` + 3–4 ms 分帧上传预算） | **60x–300x↓** |
| **`TopBar` 稳态重渲染 / 切后台功耗** | `TopBar` 每秒 2 次全树重绘；切后台 60fps 空转 + 音频节点泄漏 | **0 次/秒**（瞬态 DOM）；后台 **0 功耗 / 0 节点泄漏** | **100x+ / 彻底消除** |

- **离线资产优化与分块管线**（[optimize-aux-assets.py](web_app/scripts/optimize-aux-assets.py)、[optimize-web-assets.mjs](web_app/scripts/optimize-web-assets.mjs)）：
  - 生成 [assets-manifest.json](web_app/public/assets/assets-manifest.json) 与 `web_app/public/assets/optimized/` 内容哈希产物：纯色 PBR 调色板（`palette.*.json`）、32 KB 地形高度场（`heightfield.*.bin`）、Tier-0 全校宏观壳（`campus_macro_shell.*.glb`，`421,208` 面 / `4.88 MiB`，保留 5 种独立活跃水体）、85 个 120 m 高精分块（`38.63 MiB`，`EXT_meshopt_compression` + INT16 量化）、纯 `POSITION`+`indices` 优化碰撞包（`campus_collider_opt.*.glb`，`274,679` 面 / `1.54 MiB`）、压缩精简版地标/等高线与 `640×1292` RGB WebP 小地图。
- **3D 引擎与首屏架构**（[WorldEngine.ts](web_app/src/engine/WorldEngine.ts)、[PaletteMaterial.ts](web_app/src/engine/PaletteMaterial.ts)、[TerrainHeightfield.ts](web_app/src/engine/TerrainHeightfield.ts)）：
  - 首屏并行拉取 manifest + 调色板 + 高度场 + Tier-0 宏观壳秒出全校；后台流式拉取高精分块，`compileAsync()` 离屏预热、分帧挂载并与旧壳同帧原子切换；GPU 上传后释放 CPU 顶点镜像并销毁闲置 Draco Worker。
  - 关闭 `preserveDrawingBuffer`，明信片走同步 `renderForScreenshot()`；补充 `visibilitychange`、`webglcontextlost`/`restored` 自愈；`pickLandmark` 改走轻量代理 + AABB 剪枝。
- **物理、操控与音频稳定性**（[PhysicsWorld.ts](web_app/src/engine/PhysicsWorld.ts)、[PlayerController.ts](web_app/src/engine/PlayerController.ts)、[AmbientAudio.ts](web_app/src/engine/AmbientAudio.ts)）：
  - Rapier 移出首屏主包、按需动态加载与分帧构建；非步行模式零物理步进，鸟瞰防钻地走 `TerrainHeightfield` O(1) 查表；步行 `1/60 s` 固定步长 + 120 ms 跳跃缓冲 + 100 ms 土狼时间；完善失焦清键与音频后台挂起/精确释放。
- **前端 UI、分包与离线缓存**（[vite.config.ts](web_app/vite.config.ts)、[sw.js](web_app/public/sw.js)、[FpsBadge.tsx](web_app/src/components/FpsBadge.tsx)、[ErrorBoundary.tsx](web_app/src/components/ErrorBoundary.tsx)）：
  - FPS 走非响应式瞬态订阅、`FloatingLabels`/`Minimap` 挂载到 3D 帧循环、`Minimap` 静动双层分离、`useIsMobile` 单源 `useSyncExternalStore`、`React.lazy` 懒加载与 Vite 自动清理旧 `zones/`/`colliders/` 目录 + `.br`/`.gz` 预压缩。

### 4. 翠亨实拍航拍对照精细化升级（合入 `1c35815`）
- **逸仙湖“纪中号”纪念木船**（[refine-academies-lake-library-physics.mjs](web_app/scripts/refine-academies-lake-library-physics.mjs)）：原木古船（船首双菱形装饰、船底支撑、白色船舷矮栏）+ 南岸曲岸石栏（1,758 面）；切开北岸旧湖岸阻挡，实现**可步行登船拍照** + 双侧船舷防掉湖碰撞（`walk_pos = [-214.45, 0.82, -103.60]`）。
- **逸仙湖浣霞亭可步行入亭**（[upgrade-modern-campus.py](web_app/scripts/upgrade-modern-campus.py) + [refine-academies-lake-library-physics.mjs](web_app/scripts/refine-academies-lake-library-physics.mjs)）：补建六角石基座、地面圆形拼花纹样、绿瓦翘角与 `2.6 m` 连岸短石桥；同步切开西岸湖岸挡墙与亭西旧石栏，打通西岸校道直达亭心拍照通路并保留防掉湖护栏（`walk_pos = [-243.14, 0.96, -188.65]`）。
- **物理楼主体 + 屋顶“1934”立体字样**（[refine-academies-lake-library-physics.mjs](web_app/scripts/refine-academies-lake-library-physics.mjs)）：按净空校核避让北侧校道与图书馆南端，补建完整红砖白窗带物理楼、错层女儿墙、天台浅白“1934”立体字片及主体碰撞（3,356 面，`walk_pos = [-164.2622, 0.218, -117.5845]`）。
- **图书馆屋顶退台与绿瓦连廊**（[refine-academies-lake-library-physics.mjs](web_app/scripts/refine-academies-lake-library-physics.mjs)）：补建弧形屋面内缩退台柱廊与临水楼梯塔双坡孔雀绿瓦连廊（1,581 面）。
- **庆龄广场、旧科学馆、庆龄堂、双泳池与红楼屋面**（[upgrade-modern-campus.py](web_app/scripts/upgrade-modern-campus.py)）：
  - 庆龄广场新增 3 层圆形花坛、靠湖造型绿篱、白色群雕剪影；修复 `庆龄广场 · 三面旗` 夜间异常发光（替换自发光 `宫灯 · 朱砂` 为非自发光 `国旗 · 朱红`）；
  - 旧科学馆屋顶补建浅香槟金属天文台半球穹顶（504 面）；
  - 庆龄堂补建入口深色空间钢桁架挑棚与广场引导踏步；大泳池补建西侧 5 层红白看台、东侧明渠与跨渠平桥及泳池防跌落阻挡/池底碰撞；
  - 知难堂、旧科学馆等中景高频红楼补厚屋顶女儿墙压顶与屋顶梯间/遮阳构架；
  - 全图可达性 GC 顺带令 `zone_02_campus_modern.glb` 与 `campus_collider.glb` 体积大幅瘦身。
- **特征树木轻量细化**（[upgrade-feature-foliage.mjs](web_app/scripts/upgrade-feature-foliage.mjs)）：普通树林不增面；零新增材质、零透明贴图新增 20 棵大王椰子（庆龄广场 14 棵 + 逸仙湖畔 6 棵）和 10 棵临水垂柳（3,760 面），清理 9 棵重叠旧树。
- **水面质感、晨曦落日与 SW 缓存隔离**：[WaterSurface.ts](web_app/src/engine/WaterSurface.ts) 精确分流自然湖泊与人工泳池（`Map` + 稳定 `customProgramCacheKey` + 独立 uniform）；[timeOfDay.ts](web_app/src/engine/timeOfDay.ts) 微调晨曦与落日光影；[sw.js](web_app/public/sw.js) 限定仅清理 `jz-campus-` 前缀缓存防误清同源主站缓存。
- **地标、小地图与自动化回归**：更新 [landmarks.json](web_app/public/assets/landmarks.json) 至 68 个地标（全部具备合法地面 `walk_pos`）、重渲染 RGB 小地图底图、清理 `public/assets/` 两个权限异常空目录，并新增 [verify-campus-assets.mjs](web_app/scripts/verify-campus-assets.mjs) 全量校验。

---

## 三、项目开发与优化铁律（交接必读，同步自 [AGENTS.md](AGENTS.md)）

### 一、3D 资产导出与离线优化管线铁律
1. **严禁直接运行历史脚本覆盖现网资产**
   - `blender_pipeline/export_upstream_web.py` 对应早期第 18 版坐标，必须保留 `--allow-legacy-overwrite` 拦截门禁；严禁直接覆盖 `web_app/public/assets/` 破坏第 31 版校准体系。
   - 严禁盲信过时的 `web_app/public/assets/export_report.json` 作为资产指标依据，任何资产排查与验收必须直接解析磁盘 GLB 二进制与 `assets-manifest.json`。
2. **严禁制造 GLB 孤儿僵尸数据与反复有损重压**
   - 任何增量裁剪/替换脚本删除 `nodes` 后，必须执行**全图可达性 GC**（回收未引用的 `meshes` / `accessors` / `bufferViews` / `materials` 并紧缩 BIN），严禁只删节点留死数据。
   - 修改源 GLB、地标或小地图后，必须运行统一优化管线并在保留只读源资产的前提下生成交付产物：
     ```bash
     cd web_app
     npm run optimize-assets   # 依次运行 optimize-aux-assets.py 与 optimize-web-assets.mjs
     npm run build
     node scripts/verify-campus-assets.mjs
     ```
   - 生产渲染资产统一走离线调色板 PBR 预合批 + 120 m 空间分块 + `EXT_meshopt_compression` + 各向同性 `KHR_mesh_quantization`（`half <= 500` 用 INT16 局部位置量化，超大跨度背景板保留 Float32），所有顶点属性 stride 严格保持 **4 字节对齐**（`_MAT_ID` 用 `UNSIGNED_SHORT` 4B、`NORMAL` 用 `SNORM8` 4B），严禁退回数千个碎 Draco primitive 与客户端主线程同步合批。
3. **调色板合批与 Tier-0 全校宏观壳零穿帮红线**
   - **特殊材质必须物理隔离**：调色板仅收编无贴图不透明纯色 PBR（含昼夜自发光类）；活跃湖面（保留原始材质名供 `WaterSurface` 与点击拾取湖泊）、带贴图材质、透明 `BLEND` 材质必须独立保留。
   - **严禁跨 `_MAT_ID` 合并后减面**：生成 `campus_macro_shell` 时必须严格**先按 `matId` 独立分组再简化**，保证每个三角形 3 个顶点 `_MAT_ID` 100% 一致，杜绝片元插值扫过随机调色板引发的红白斜纹与黑块。
   - **严禁一刀切全量加 `LockBorder`**：仅对水平地面/广场/校道（`|ny| > 0.85` 占比 `> 0.6`）启用 `LockBorder` + 紧误差（核心块 `0.004`）防广场黑洞与草地穿插；立体远景构件不加 `LockBorder` 防止宏观壳体积失控暴涨。
   - **核心前景块必须按 AABB 最近点距离判定与排序**：`isCoreTile` 与分块加载 `priority` 必须按**分块 AABB 到出生点 `(0, 1.71, 23)` 的最近点距离**计算，严禁用分块中心点距离；核心前景块禁用二次粗聚类兜底。
4. **碰撞体与辅助资产瘦身红线**
   - 碰撞体 GLB 严禁携带 `NORMAL` 与 `TEXCOORD`（仅导出 `POSITION` + `indices`）。
   - **可通行区白名单零减面**：地面、道路、广场、楼梯、台阶、坡道、桥面、门洞、跑道、球场、台地、连廊、石岸、木船、甲板、亭台、浣霞亭等必须 100% 保留原始面数，严禁对建筑做粗暴凸包封死门洞或抹平台阶。
   - 新增或改动地标必须确保每个地标具备合法地面 `walk_pos`（拒绝仅留高空 `camera_pos` 导致步行误传上屋顶）。
   - 小地图底图无透明像素时严禁输出 RGBA PNG（统一 `640×1292` RGB WebP + PNG 兜底）；前端 `landmarks` 必须剥离 `blender_*` / `survey` / `verification` 离线字段并 minify；`terrain_contours.json` 必须保持紧凑格式。

### 二、首屏架构、3D 渲染引擎与 WebGL 稳定性铁律
1. **首屏秒出完整校园，严禁串行瀑布流与物理阻塞**
   - 默认进入鸟瞰模式，首屏仅并行拉取 `assets-manifest.json` + 调色板 + 32 KB 地形高度场 + Tier-0 全校宏观壳（含活跃水体），严禁在移动端串行等待碰撞包或单区精模才进入画面。
   - 后台高精分块并发流式拉取（移动端 2 路 / 桌面 4 路），离屏 `await renderer.compileAsync()` 预热并按每帧时间片预算（3–4 ms）分批挂载，与对应 `shell_<tileId>` **同帧原子切换**并释放旧壳；高精网格上传 GPU 后释放 JS 堆 CPU 顶点镜像（`BufferAttribute.onUpload`），加载完成后销毁闲置 `dracoLoader` Worker 防止移动端 Safari OOM 闪退。
2. **零免费损耗红线**
   - **严禁将 WebGL `preserveDrawingBuffer` 设为 `true`**：明信片截图必须通过同步 `renderForScreenshot()` 直接以 `renderer.domElement` 绘制到离屏明信片 Canvas。
   - **严禁未做拓扑水密校验就一刀切改 `FrontSide`**：在无离线闭流形+正法线校验保障前，建筑与植被材质保持 `DoubleSide` 防止单面薄片破洞穿帮。
   - **严禁运行期触发同步 Shader 重编译**：`WaterSurface` 必须保留稳定 `customProgramCacheKey` 并用 uniform 切换画质；`NightAccents` 点光不得通过切换 `visible` 改变 `NUM_POINT_LIGHTS`。
   - **严禁对百万级渲染面做暴力射线拾取**：`pickLandmark` 必须走轻量 Tier-0 代理 + AABB 距离剪枝 + 低模湖面（`<0.5 ms`）。
3. **WebGL 生命周期与异常自愈标配**
   - 保持 `document.visibilitychange` 后台暂停渲染循环（恢复可见时重置 `lastTime`、`fpsTime`、`lowFpsStreak` 与降质冷却）。
   - 保持 `webglcontextlost`（`preventDefault()` + 暂停 + 通知 UI）与 `webglcontextrestored` 自愈逻辑。
   - `WorldEngine.init()` 每个 `await` 后必须检查 `this.disposed`；`dispose()` 与分块释放必须递归清理材质所有贴图（保护共享调色板纹理与水波法线纹理不被误释放）。

### 三、物理引擎、操控状态机与音频稳定性铁律
1. **Rapier 彻底移出首屏主包并按需/空闲异步加载**：`PhysicsWorld.ts` 严禁顶层静态 `import RAPIER`（仅用 `import type` + 单例动态 `import()`）；主线程构建碰撞体走分帧让步 `addStaticTrimeshesAsync` 并在完成后立即 `disposeObjectTree(colliderRoot)`。
2. **非步行零物理步进 + 固定步长防穿模**：`orbit`/`tour` 严禁每帧调用 `physics.step(dt)`；鸟瞰防钻地优先走 `TerrainHeightfield.sampleGroundY()` O(1) 查表；步行物理维持 `1/60 s` 固定步长累加器（每帧最多 3 子步）、水平 `world_bounds` 软围栏、120 ms 跳跃缓冲、100 ms 土狼时间与热路径零临时对象分配。
3. **操控防卡死与音频防泄漏爆音**：`PlayerController` 全量监听 `lostpointercapture`/`pointercancel`/`window.blur`/`visibilitychange` 清零所有输入状态；非触控视角拖动限定 `event.button === 0`；键盘事件排除表单/`contentEditable`/修饰组合键/`repeat`；`AmbientAudio` 后台停定时器并 `ctx.suspend()`、入口强校验 `ctx.state === 'running' && !document.hidden`、用 `osc.onended` 精确清理节点并兼容 iOS `'interrupted'` 状态恢复。

### 四、前端 React UI、构建打包与交付验收铁律
1. **禁止高频状态驱动 React 重渲染与布局抖动**：FPS 走非响应式瞬态订阅通道（`<FpsBadge />` 直写 `textContent`）；`FloatingLabels` 与 `Minimap` 挂载到 `engine.addFrameListener` 与 3D 渲染帧同步（禁止 `setInterval` 及帧内读布局属性）；进度条用 `transform: scaleX()`；`Minimap` 静/动双层 Canvas 严格分离；`useIsMobile` 保持模块级单源 `useSyncExternalStore` + rAF 合并。
2. **移动端 GPU 合成器与交付健壮性**：严禁给 68 个浮动标签逐个加 `backdrop-filter: blur`；保持 `vite.config.ts` 分包、`React.lazy` 懒加载、构建 `dist/` 自动剔除未引用旧目录与预生成 `.br`/`.gz`、兼容子路径的 Service Worker（仅清理 `jz-campus-` 前缀缓存）、全局 `ErrorBoundary` + 带超时的 `fetch` + 明信片 `URL.revokeObjectURL` 延迟释放（≥1000 ms）。
3. **工程与发版必检项**：
   - `web_app/package.json` 已声明 `"type": "module"`：Node ESM 脚本加载无 `module.exports` 的浏览器脚本（如 `draco_wasm_wrapper.js`）不可直接 `require()`，须用 `fs.readFileSync` + `new Function` CommonJS 包装读取。
   - **视觉验收必须双态核查**：每次修改资产管线或渲染引擎后，必须在真实浏览器同时核查**首帧宏观壳过渡画面**与**高精替换完成画面**（及桌面/移动端控制台 0 错误、0 失败请求）。

---

## 四、接手常用命令速查

```bash
cd web_app

# 1. 本地预览当前构建
npm run preview

# 2. 修改任意源 GLB / 地标 / 小地图后全量重建与验收
npm run optimize-assets
npm run typecheck
npm run build
node scripts/verify-campus-assets.mjs
```
