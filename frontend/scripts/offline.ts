import { createHash } from 'node:crypto'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { Plugin } from 'vite'

// Only build outputs enter the allowlist. No runtime request can add a URL.
export function offlineShell(): Plugin {
  return {
    name: 'resilinet-offline-shell',
    apply: 'build',
    writeBundle(options, bundle) {
      const dir=options.dir!
      const extra=['assets/icon-192.png','assets/icon-512.png'].filter(file=>existsSync(join(dir,file)))
      const files=['index.html','mark.svg','manifest.webmanifest',...extra,
        ...Object.keys(bundle).filter(name=>/^assets\/.+\.(js|css|woff2)$/.test(name)).sort()]
      const worker=readFileSync('scripts/worker.js','utf8')
      const hash=createHash('sha256').update(worker)
      for(const file of files) hash.update(file).update(readFileSync(join(dir,file)))
      const source=worker.replace('__REVISION__',hash.digest('hex').slice(0,20))
        .replace('__STATIC_PATHS__',JSON.stringify(files.map(file=>'/'+file)))
      writeFileSync(join(dir,'sw.js'),source)
    }
  }
}
