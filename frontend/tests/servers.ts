import { preview, createServer } from 'vite'

// In-process servers avoid leaving npm and Vite subprocesses behind on Windows.
export default async function setup() {
  const port = Number(process.env.PLAYWRIGHT_PORT || 4173)
  const apiPort = Number(process.env.PLAYWRIGHT_API_PORT || port + 1)
  const common = { host: '127.0.0.1', strictPort: true }
  const built = await preview({ preview: { ...common, port } })
  const api = await createServer({
    server: { ...common, port: apiPort },
    cacheDir: 'node_modules/.vite-api-test',
    define: { 'import.meta.env.VITE_API_BASE_URL': JSON.stringify('/service') },
  })
  await api.listen()
  return async () => {
    await Promise.all([api.close(), built.close()])
  }
}
