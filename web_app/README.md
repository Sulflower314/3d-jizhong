# 中山纪念中学翠亨校本部 3D 校园地图

本站提供浏览器内的校园鸟瞰、第一人称步行和自动巡游。地标目录、小地图、时段、画质、环境音和明信片工具支持桌面及移动设备。「场景设置」的步行速度滑杆以 0.05 倍为步长，在 0.5–2 倍之间线性调整 WASD 和手机摇杆的步速，默认 1 倍。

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
- 网页以上游 O13 Web 导出为底稿，包含男生宿舍三区精修。高一学堂、高二学堂和新综合教学楼使用 v50 校园工程的模型，补齐红砖、青绿瓦及细部材质。两座学堂正门均有三级台阶。高二正门面向状元桥，办公翼和连廊参照高一的做法。
- 教学楼定位沿用 v50 场景 06 与第 31 版确认定位资料。小地图可开启 5 米间隔的等高线，使用迁移包提供的地形格网，适合查看区域起伏。场坪和桥面高程为网页模型使用的示意值。
- 新科学馆按第 31 版的五个轮廓、兰溪湖边实拍和原有桥端位置重建。旧科学馆和知难堂沿确认图校正位置。主楼旁四座学堂的朝向已在渲染与步行碰撞层同步修正。

站内署名位于「设置 → 模型与资料来源」。

修订资产的重建入口在 `scripts/rotate-heritage-halls.py`、`scripts/align-lake-north.py`、`scripts/export-v50-academies.py` 和 `scripts/export-terrain-contours.py`。
