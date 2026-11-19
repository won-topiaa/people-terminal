import { defineConfig } from 'vite';

// vite는 토스 SDK를 쓰는 작은 다리(src/bridge.js)만 묶는다 → dist/bridge.js.
// 화면 파일(web/)은 빌드 도구 없는 그대로라 scripts/bundle-web.mjs가 dist/로 복사한다.
export default defineConfig({
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    lib: { entry: 'src/bridge.js', formats: ['iife'], name: 'TossBridgeLib', fileName: () => 'bridge.js' },
  },
  preview: { port: 5174, strictPort: true },
});
