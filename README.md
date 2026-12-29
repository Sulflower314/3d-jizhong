# 中山纪念中学翠亨校区 3D 校园漫游

[在线体验](https://blog.fffcx.com/project/3d-jizhong/) · [校园俯视图](web_app/public/assets/minimap_bg.png) · [网页开发与模型说明](web_app/README.md)

在浏览器中鸟瞰翠亨校园、第一人称步行或沿导览路线巡游。网站基于 Three.js 和 Rapier3D，校园资产使用 Blender 建模与导出。桌面和手机均可使用小地图、地标搜索、场景设置和明信片截图。

## 当前模型

- 以第 31 版校园定位图为平面基准，参照早期定向图校准全校比例。西南校界按校友手绘边线校正，校道和地形同步收边。
- 根据等高线、地形格网和现有接道补建西南坡地及云顶路球场台地，补绘男生三区东北侧篮球场，并在升旗台球场旁补上单层器材室与卫生间。
- 庆龄广场的圆形铺装、喷泉和旗杆已移到确认图标注的 32 号位置。庆龄堂正立面按广场视角实拍校正。大小泳池共用地块与庆龄堂同宽，包含两栋单层附房。
- 现版包含 66 个地标和 8 个巡游关键帧。小地图支持显示 5 米间隔的等高线。高程来自约 30 米格网，局部台地、楼梯和附房尺寸结合底图与照片估算。

## 本地运行

使用 Node.js 22.12 或更新版本。在仓库根目录运行以下命令。

```bash
cd web_app
npm ci
npm run dev
```

生产构建可用以下命令检查类型并生成静态文件。

```bash
npm run typecheck
npm run build
```

网页入口与静态资源位于 `web_app/dist/`。发布到子路径时保留目录结构，并以带末尾斜杠的路径访问。在线体验入口为 [blog.fffcx.com/project/3d-jizhong](https://blog.fffcx.com/project/3d-jizhong/)。

## 仓库结构

| 目录 | 内容 |
| --- | --- |
| [web_app/src/](web_app/src/) | React 界面、校园漫游、碰撞、地标和小地图 |
| [web_app/public/assets/](web_app/public/assets/) | 当前可直接运行的四份可视 GLB、两份碰撞 GLB、地标和小地图资源 |
| [web_app/scripts/](web_app/scripts/) | 校园资产修订、定位配准、校道、地形与场馆建模脚本 |
| [blender_pipeline/](blender_pipeline/) | 上游基础模型的 Blender 导出、阶段性场景及历史验收脚本 |
| [data/](data/) | 校园坐标、高程格网和参考资料索引 |

## 来源与致谢

翠亨校园核心三维底模来自 [Candy-985/modeling](https://github.com/Candy-985/modeling)。本仓库（[Sulflower314/3d-jizhong](https://github.com/Sulflower314/3d-jizhong)）在此基础上构建了浏览器漫游引擎、双层解耦网页模型与 Blender 导出流程，并合入了社区贡献者 [@weizexin](https://github.com/weizexin) 结合定位底图、定向图、5 米等高线与校园实拍完成的模型校准与界面重构（PR #1）。地图资料包含 OpenStreetMap 贡献者数据，等高线原始地形格网来源为 AWS Terrain Tiles / Skadi。

直接运行网页使用仓库内的导出资产。重新导出基础模型或修订片区时，需按脚本提供对应的原始 Blender 工程、定位数据和地形资料。相关入口见[网页开发与模型说明](web_app/README.md)。
