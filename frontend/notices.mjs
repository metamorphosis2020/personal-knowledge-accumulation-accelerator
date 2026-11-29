import { readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const lock = JSON.parse(readFileSync('package-lock.json', 'utf8'))
const source = Object.entries(lock.packages)
  .filter(([directory, info]) => directory && !info.dev)
const entries = source.map(([directory]) => {
  const { name, version, license } = JSON.parse(readFileSync(join(directory, 'package.json'), 'utf8'))
  const files = readdirSync(directory, { withFileTypes: true })
    .filter(file => file.isFile() && /^(license|licence|copying|notice)([.-].*)?$/i.test(file.name))
  const texts = files.map(file => readFileSync(join(directory, file.name), 'utf8'))
  return [`${name} ${version} (${license || 'see package'})`, ...texts].join('\n\n')
})
writeFileSync('../app/static/build/THIRD_PARTY_NOTICES.txt', entries.join('\n\n' + '-'.repeat(72) + '\n\n'))
