# 中山纪念中学翠亨校本部 3D 校园地图

本站提供浏览器内的校园鸟瞰、第一人称步行和自动巡游。地标目录、小地图、时段、画质、环境音和明信片工具支持桌面及移动设备。

## 运行

```bash
npm ci
npm run dev
npm run build
```

构建产物位于 `dist/`，可从静态站点根路径或 `/project/3d-jizhong/` 等子路径提供服务。部署在子路径时，入口地址须带末尾斜杠。部署需保留 `dist/assets/`、`dist/draco/` 与 `dist/index.html` 的相对位置。

## 模型与资料来源

- 核心校园底模来自 [Candy-985/modeling](https://github.com/Candy-985/modeling)。
- 网页模型、地标数据与漫游引擎来自 [Sulflower314/3d-jizhong](https://github.com/Sulflower314/3d-jizhong)，迁移包内的快照为 `0ae177e67562fda22589d3ce25453301c35a4743`。
- 网页使用迁移包提供的上游 Web 导出。继续接入 v50 Blender 工程时，需要重做分区模型、碰撞层与小地图的导出，并核对地标、出生点和巡游机位的坐标对应。

站内署名位于「设置 → 模型与资料来源」。
