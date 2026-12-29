# 翠亨校园网页开发与模型说明

[在线体验](https://blog.fffcx.com/project/3d-jizhong/) · [项目首页](../README.md)

## 运行与部署

使用 Node.js 22.12 或更新版本。在 `web_app/` 下运行。

```bash
npm ci
npm run dev
```

```bash
npm run typecheck
npm run build
```

Vite 将生产文件写入 `dist/`。构建时会同步 Draco 解码器。将 `dist/` 作为完整静态目录提供服务，保留 `index.html`、`assets/` 和 `draco/` 的相对位置。站点支持根路径和子路径部署，子路径入口以斜杠结尾。模型或地图资产发布时，网页通过 [`CAMPUS_ASSET_REVISION`](src/engine/assetUrl.ts) 统一区分资源版本。

## 漫游

桌面可用键盘步行，手机可用屏幕摇杆与触控视角。模式包括鸟瞰、步行、自动巡游。场景设置提供时段、画质、环境音和步行速度。步速默认 1 倍，支持在 0.5 至 2 倍之间按 0.05 倍调整。

## 发布资源

[地标文件](public/assets/landmarks.json)保存 66 个地标、8 个巡游关键帧、入口点和校园边界。浏览器场景采用 Three.js 的右手坐标系，Y 轴向上。

| 资源 | 用途 |
| --- | --- |
| [可视模型](public/assets/zones/) | 文保中轴、现代校区、植被、高一和高二学堂等四份分区模型 |
| [碰撞模型](public/assets/colliders/) | 校园地面与主体建筑、修订学堂和局部场地两份 Rapier 碰撞模型 |
| [小地图](public/assets/minimap_bg.png) | 校园俯视底图 |
| [等高线](public/assets/terrain_contours.json) | 5 米间隔的可选地形图层，源自约 30 米高程格网 |

## 模型校核与重建入口

- [校准校园比例](scripts/calibrate-campus-survey.py)、[校界裁切](scripts/clip-campus-boundary.py)与[重铺校道](scripts/revise-campus-roads.py)同步处理可视模型和碰撞。平面比例以第 31 版校园定位图、早期定向图和后续校友标注核对。
- [西南坡地](scripts/grade-southwest-campus.py)和[云顶路球场台地](scripts/regrade-yunding-courts.py)结合已知场坪、校道与高程格网恢复坡地和接道。第三饭堂与高三理科楼的模型地坪高差约 30.2 米。
- [庆龄广场](scripts/relocate-qingling-square.py)、[双池与附房](scripts/complete-swimming-complex.py)、[庆龄堂正面](scripts/refine-qingling-gym-facade.py)和[升旗台配套用房](scripts/add-flag-court-service-building.py)分别处理本版重点片区。
- [学堂资产导出](scripts/export-v50-academies.py)、[牌坊连廊](scripts/connect-heritage-gate.py)和[地标更新](scripts/update-photo-landmarks.py)记录既有片区的生成入口。高二学堂以三跑楼梯连接一至三层。逸仙湖畔图书馆、书香园、香山书房、旧艺术馆和天象馆亦结合实拍校正。

更新模型时，应同步核对地标、碰撞模型和小地图。具体脚本参数记录在各脚本入口中。坐标定位以确认图为准，楼层构件、局部高程和台阶尺寸结合现有资料估算。

## 重点片区

- 旧校区中轴的前排两堂与牌坊正面齐线，中排两堂居于台地两侧，后排中轴是逸仙堂。牌坊与前排教学楼由两侧廊道相连。
- 高一学堂的中庭留空。高二学堂大堂朝状元桥，院侧保留带护栏的连续走廊。高三理科楼和文科楼按轮廓分别建为四层和三层，场坪用缓坡相接。
- 逸仙湖边的图书馆按一座连续建筑建模，包含弧形主体、横窗和临水楼梯塔。新科学馆位于兰溪湖西北侧陆地，入口坡道接状元桥北端。网球场附近主路保留分段台阶。
- 书香园保留月洞门、雕像院、廊亭和石拱桥，香山书房装有分格玻璃。天象馆正门朝转盘，旧艺术馆沿街可见弧形砖墙和玻璃门厅。

## 历史基础导出与上游来源

校园核心三维底模来自 [Candy-985/modeling](https://github.com/Candy-985/modeling)，浏览器漫游引擎与基础网页模型由本仓库 [Sulflower314/3d-jizhong](https://github.com/Sulflower314/3d-jizhong) 维护，当前地标文件记录的基础 Web 底稿提交为 `1547bd89`，后续校园比例校准、等高线与场馆修订由社区贡献者 [@weizexin](https://github.com/weizexin)（PR #1）合入。站内署名位于「设置 → 模型与资料来源」。

历史基础导出以 `upstream_ref/中山纪念中学_漫游版.blend` 作为输入，由 [Blender 导出脚本](../blender_pipeline/export_upstream_web.py) 生成基础 Web 资产；[历史验收脚本](../blender_pipeline/qa/verify_web_export.py) 与[历史导出报告](public/assets/export_report.json) 对应该基础版本。**注意**：直接重新运行历史基础导出脚本会覆盖 `public/assets/` 中原有的四份 GLB、地标文件与小地图底图（`minimap_bg.png`），而保留新版修订资产导致坐标系不一致；仅启动或构建网页时，请直接使用仓库内现成的发布资源。
