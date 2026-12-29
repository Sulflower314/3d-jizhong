# 中山纪念中学 · 翠亨校本部 3D 开放世界校园漫游

基于 **Blender 4.5 LTS + Python (`bpy`) 非破坏式脚本建模管线** 与 **Three.js + Rapier3D 浏览器开放世界引擎** 构建的中山纪念中学（翠亨校本部）交互式 3D 校园网站，支持桌面端与移动端触控漫游。

- [在线体验最新版](https://bi1wjd-imini-series.tail467cc3.ts.net:10000/project/3d-jizhong/)

---

## 致谢与底模来源（Attribution）

本项目的三维校园核心底模（`中山纪念中学_漫游版.blend`，含翠亨村旧址三级台地文保中轴群、逸仙堂、中山广场、逸仙湖及主体建筑基础）源自开源项目 **[Candy-985/modeling](https://github.com/Candy-985/modeling)**，特此致谢原作者的开源贡献！

本项目严格采用**非破坏式运行期叠加补景**策略：绝不修改原始 `.blend` 文件，所有 2026 校园更新片区（兰溪湖轮廓重塑、十字状元桥四臂接岸、萧友梅艺术馆展馆与附楼、初中学堂/高一学堂/高二新综合楼阶梯错位、书香园与红柱水亭、宋庆龄体育馆与小球馆、寿屏山盘山步径、西北山地高差广场等）均由 [blender_pipeline/patch_2026_map.py](blender_pipeline/patch_2026_map.py) 在内存中动态生成并导出为 Web 双层解耦资产。

---

## 核心特性

### 1. Blender 非破坏式双层导出与 60 项硬门禁
- **渲染与碰撞彻底解耦**：
  - `zone_01_heritage_core.glb`（文保中轴与核心地形，Draco 压缩 ~18 MB）
  - `zone_02_campus_modern.glb`（现代教学区、兰溪湖与体育场馆，Draco 压缩 ~10.8 MB）
  - `zone_03_foliage.glb`（全校植被林带减面合批，605 万面压至 ~31 万面，~6.3 MB）
  - `campus_collider.glb`（纯结构轻量化 Trimesh 物理碰撞包，剥离植被/灯具/微件，~15.5 万面 / 0.58 MB）
- **自动化硬门禁**：[blender_pipeline/qa/verify_web_export.py](blender_pipeline/qa/verify_web_export.py) 覆盖 60 项校验（源 `.blend` SHA-256 零变动、GLB 体积/面数红线、Draco 编码、PBR 材质、53 地标地面射线与视线检查、8 关键帧巡游轨迹）。

### 2. 浏览器 3D 开放世界（桌面 + 手机触控）
- **三种模式**：1.65 m 人眼步行（Rapier KCC 自动上台阶与防穿墙）、自由鸟瞰轨道视角、8 关键帧自动巡游。
- **移动端深度适配**：左下 360° 虚拟摇杆 + 右半屏自然 FPS 滑屏转向、底部停靠模式切换栏、可搜索/分类的 53 地标抽屉、1:1 正射 2K 小地图实时定位、iOS Safari 串行加载与 Draco 单 Worker 优化。
- **氛围与交互**：晨光 / 正午 / 晚霞 / 星夜 4 档时辰光照、夜景暖光灯效、GPU 凤凰花瓣/萤火虫粒子、动态水波光影、程序化 Web Audio 校园环境音、3D 点击选中建筑与明信片截图导出。

---

## 目录结构

```text
3d-jizhong/
├─ blender_pipeline/
│  ├─ patch_2026_map.py         # 2026 实景补景与兰溪湖/南岸/体育馆/山地脚本
│  ├─ export_upstream_web.py    # 双层解耦 GLB + landmarks.json + 2K 小地图导出管线
│  ├─ qa/verify_web_export.py   # 60 项自动化导出硬门禁校验脚本
│  └─ renders/diff/             # 正射与斜俯视验收渲染图
├─ web_app/                     # Vite 7 + React 18 + TypeScript + Three.js + Rapier3D 前端
│  ├─ src/
│  └─ public/assets/            # 导出的 4 个 Draco GLB、landmarks.json、minimap_bg.png
├─ data/                        # 校园坐标系与结构化元数据
└─ README.md
```

---

## 本地运行与复现

### 1. 直接启动 Web 3D 前端（仓库已含最新导出 GLB）
```bash
cd web_app
npm install
npm run dev
```

### 2. 从头重跑 Blender 补景与导出（可选）
1. 从 [Candy-985/modeling](https://github.com/Candy-985/modeling) 获取 `中山纪念中学_漫游版.blend` 放置于 `upstream_ref/中山纪念中学_漫游版.blend`；
2. 使用 Blender 4.5 LTS 执行非破坏式导出与 60 项验收：
```bash
D:/Blender/blender.exe --background --factory-startup \
  "upstream_ref/中山纪念中学_漫游版.blend" \
  --python-exit-code 1 --python blender_pipeline/export_upstream_web.py

python blender_pipeline/qa/verify_web_export.py
```

