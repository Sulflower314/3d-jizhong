import type { HeightfieldMeta } from '../types';

/**
 * 轻量级 2D 校园地形高度场（Uint16 网格，O(1) 零 GC 双线性插值）。
 * 用于鸟瞰模式零 WASM 相机防钻地与地标快速落位，彻底解除首屏对 Rapier 的强依赖。
 *
 * 二进制布局契约（小端序 Uint16Array，长度 gridSize * gridSize）：
 * - 行主序：idx = iz * gridSize + ix（ix=0 -> minX, iz=0 -> minZ）
 * - 0 表示无效/无地面，1..65535 线性映射 [minY, maxY]：
 *   y = minY + ((val - 1) / 65534) * (maxY - minY)
 */
export class TerrainHeightfield {
  readonly meta: HeightfieldMeta;

  private readonly data: Uint16Array;
  private readonly gridSize: number;
  private readonly maxIndex: number;
  private readonly minX: number;
  private readonly maxX: number;
  private readonly minZ: number;
  private readonly maxZ: number;
  private readonly minY: number;
  private readonly invSpanX: number;
  private readonly invSpanZ: number;
  private readonly yScale: number;

  constructor(data: Uint16Array, meta: HeightfieldMeta) {
    const gridSize = meta.gridSize;
    if (!Number.isInteger(gridSize) || gridSize < 2) {
      throw new Error(`TerrainHeightfield gridSize 非法: ${gridSize}`);
    }
    const expected = gridSize * gridSize;
    if (data.length < expected) {
      throw new Error(`TerrainHeightfield 数据长度不足: ${data.length} < ${expected}`);
    }

    this.meta = meta;
    this.data = data;
    this.gridSize = gridSize;
    this.maxIndex = gridSize - 1;
    this.minX = meta.minX;
    this.maxX = meta.maxX;
    this.minZ = meta.minZ;
    this.maxZ = meta.maxZ;
    this.minY = meta.minY;

    const spanX = meta.maxX - meta.minX;
    const spanZ = meta.maxZ - meta.minZ;
    this.invSpanX = spanX > 0 ? this.maxIndex / spanX : 0;
    this.invSpanZ = spanZ > 0 ? this.maxIndex / spanZ : 0;
    this.yScale = (meta.maxY - meta.minY) / 65534;
  }

  static async load(url: string, meta: HeightfieldMeta): Promise<TerrainHeightfield> {
    const response = await fetch(url);
    if (!response.ok) {
      throw new Error(`地形高度场加载失败（HTTP ${response.status}）: ${url}`);
    }
    const buffer = await response.arrayBuffer();
    const expectedCount = meta.gridSize * meta.gridSize;
    if (buffer.byteLength < expectedCount * 2) {
      throw new Error(
        `地形高度场二进制截断: ${buffer.byteLength} B < ${expectedCount * 2} B`,
      );
    }

    // 显式保证小端序读取（绝大多数设备原生小端，走零拷贝视图；大端设备走 DataView 解码）
    const isLittleEndian = new Uint8Array(new Uint16Array([0x00ff]).buffer)[0] === 0xff;
    let data: Uint16Array;
    if (isLittleEndian) {
      data = new Uint16Array(buffer, 0, expectedCount);
    } else {
      const view = new DataView(buffer);
      data = new Uint16Array(expectedCount);
      for (let i = 0; i < expectedCount; i += 1) {
        data[i] = view.getUint16(i * 2, true);
      }
    }

    return new TerrainHeightfield(data, meta);
  }

  /**
   * 零 GC、O(1) 双线性插值查询地面高程 Y。
   * - 越界或周边四个格点全部无效（0）时返回 null；
   * - 部分邻格为 0 时平滑退化为有效邻点的权重归一化平均。
   */
  sampleGroundY(x: number, z: number): number | null {
    if (
      x < this.minX ||
      x > this.maxX ||
      z < this.minZ ||
      z > this.maxZ ||
      this.invSpanX === 0 ||
      this.invSpanZ === 0
    ) {
      return null;
    }

    const fx = (x - this.minX) * this.invSpanX;
    const fz = (z - this.minZ) * this.invSpanZ;
    const ix0 = Math.floor(fx);
    const iz0 = Math.floor(fz);
    const ix1 = ix0 < this.maxIndex ? ix0 + 1 : this.maxIndex;
    const iz1 = iz0 < this.maxIndex ? iz0 + 1 : this.maxIndex;
    const tx = fx - ix0;
    const tz = fz - iz0;

    const row0 = iz0 * this.gridSize;
    const row1 = iz1 * this.gridSize;
    const v00 = this.data[row0 + ix0];
    const v10 = this.data[row0 + ix1];
    const v01 = this.data[row1 + ix0];
    const v11 = this.data[row1 + ix1];

    const omtX = 1 - tx;
    const omtZ = 1 - tz;
    const w00 = omtX * omtZ;
    const w10 = tx * omtZ;
    const w01 = omtX * tz;
    const w11 = tx * tz;

    // 热路径：4 个邻点均有效，直接双线性插值
    if (v00 !== 0 && v10 !== 0 && v01 !== 0 && v11 !== 0) {
      const val = v00 * w00 + v10 * w10 + v01 * w01 + v11 * w11;
      return this.minY + (val - 1) * this.yScale;
    }

    // 边界/缺失退化：仅对有效邻点按双线性权重加权平均
    let weightedSum = 0;
    let weightTotal = 0;
    let fallbackSum = 0;
    let validCount = 0;

    if (v00 !== 0) {
      weightedSum += v00 * w00;
      weightTotal += w00;
      fallbackSum += v00;
      validCount += 1;
    }
    if (v10 !== 0) {
      weightedSum += v10 * w10;
      weightTotal += w10;
      fallbackSum += v10;
      validCount += 1;
    }
    if (v01 !== 0) {
      weightedSum += v01 * w01;
      weightTotal += w01;
      fallbackSum += v01;
      validCount += 1;
    }
    if (v11 !== 0) {
      weightedSum += v11 * w11;
      weightTotal += w11;
      fallbackSum += v11;
      validCount += 1;
    }

    if (validCount === 0) return null;
    const avgVal = weightTotal > 1e-6 ? weightedSum / weightTotal : fallbackSum / validCount;
    return this.minY + (avgVal - 1) * this.yScale;
  }
}
