import { existsSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { extname, join, resolve } from 'node:path';
import { brotliCompressSync, constants as zlibConstants, gzipSync } from 'node:zlib';
import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';

const COMPRESS_EXTS = new Set(['.js', '.css', '.json', '.glb', '.wasm', '.bin', '.snap']);
const MIN_COMPRESS_BYTES = 1024;

function walkFiles(dir: string, out: string[] = []): string[] {
  if (!existsSync(dir)) return out;
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      walkFiles(full, out);
    } else if (entry.isFile()) {
      out.push(full);
    }
  }
  return out;
}

/**
 * 生产构建收尾插件（零外部依赖）：
 * 1. 当 dist/assets/assets-manifest.json 与 dist/assets/optimized/ 就绪时，
 *    自动移除 dist/assets/ 下未被现网 manifest 引用的旧 zones/ 与 colliders/ 目录，保持 dist 轻量；
 * 2. 预生成 .br / .gz 静态压缩副本，供 Nginx / CDN 零 CPU 直出。
 */
function optimizeDistDeliveryPlugin(): Plugin {
  return {
    name: 'jz-optimize-dist-delivery',
    apply: 'build',
    closeBundle() {
      const distDir = resolve(process.cwd(), 'dist');
      const assetsDir = join(distDir, 'assets');
      const manifestPath = join(assetsDir, 'assets-manifest.json');
      const optimizedDir = join(assetsDir, 'optimized');

      if (existsSync(manifestPath) && existsSync(optimizedDir)) {
        try {
          const rawManifest = readFileSync(manifestPath, 'utf8');
          const legacyDirs = ['zones', 'colliders'];
          for (const dirName of legacyDirs) {
            if (!rawManifest.includes(`${dirName}/`)) {
              const target = join(assetsDir, dirName);
              if (existsSync(target)) {
                rmSync(target, { recursive: true, force: true });
              }
            }
          }
        } catch (error) {
          console.warn('[jz-optimize-dist-delivery] 清理旧资产目录失败（已跳过）', error);
        }
      }

      const files = walkFiles(distDir);
      for (const file of files) {
        const ext = extname(file).toLowerCase();
        if (!COMPRESS_EXTS.has(ext)) continue;
        const size = statSync(file).size;
        if (size < MIN_COMPRESS_BYTES) continue;

        const buffer = readFileSync(file);
        const gz = gzipSync(buffer, { level: 9 });
        if (gz.length < buffer.length) {
          writeFileSync(`${file}.gz`, gz);
        }

        const brQuality = size > 1_000_000 ? 5 : 11;
        const br = brotliCompressSync(buffer, {
          params: {
            [zlibConstants.BROTLI_PARAM_QUALITY]: brQuality,
            [zlibConstants.BROTLI_PARAM_SIZE_HINT]: size,
          },
        });
        if (br.length < buffer.length) {
          writeFileSync(`${file}.br`, br);
        }
      }
    },
  };
}

export default defineConfig({
  base: './',
  plugins: [react(), optimizeDistDeliveryPlugin()],
  server: {
    // 监听所有网卡，方便手机连同一 Wi-Fi 通过局域网 IP 真机访问
    host: true,
    port: 5173,
    strictPort: false,
  },
  preview: {
    host: '127.0.0.1',
    port: 4173,
    strictPort: false,
  },
  build: {
    target: 'es2020',
    chunkSizeWarningLimit: 2500,
    assetsInlineLimit: 0,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined;
          if (id.includes('@dimforge/rapier3d-compat')) return 'rapier';
          if (id.includes('/three/') || id.includes('\\three\\')) return 'three';
          if (id.includes('lucide-react')) return 'icons';
          if (
            id.includes('/react/') ||
            id.includes('\\react\\') ||
            id.includes('/react-dom/') ||
            id.includes('\\react-dom\\') ||
            id.includes('/scheduler/') ||
            id.includes('\\scheduler\\') ||
            id.includes('/zustand/') ||
            id.includes('\\zustand\\')
          ) {
            return 'react-vendor';
          }
          return undefined;
        },
      },
    },
  },
});
