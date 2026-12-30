import { defineConfig } from '@playwright/test'

// 连着真的后端跑：数据在 e2e/.tmp，后端每次启动先清掉上次的；图片和模型现场生成。先 npm run build，再 npm run test:e2e
const port = Number(process.env.E2E_PORT ?? 8399)
const python = process.env.E2E_PYTHON ?? 'python'

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true, // 每条测试用自己的项目，互不影响
  workers: 3,
  timeout: 40_000,
  expect: { timeout: 10_000 },
  reporter: 'list',
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1440, height: 900 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: {
    command: `"${python}" -X utf8 -m tests.e2e_server ${port} ../frontend/e2e/.tmp`,
    cwd: '../backend',
    url: `http://127.0.0.1:${port}/api/health`,
    // 绝不能连到别的服务上：那上面可能是真的数据
    reuseExistingServer: false,
    timeout: 30_000,
  },
})
