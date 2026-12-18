import {execFileSync} from 'node:child_process'
import {existsSync} from 'node:fs'
import {fileURLToPath} from 'node:url'

const origin = process.env.VITE_API_URL
if (!origin || new URL(origin).protocol !== 'https:' || new URL(origin).origin !== origin) {
  throw Error('Укажите VITE_API_URL=https://ваш-домен без / в конце')
}
const cwd = fileURLToPath(new URL('.', import.meta.url))
const cap = fileURLToPath(new URL('../../node_modules/@capacitor/cli/bin/capacitor', import.meta.url))
const command = existsSync(new URL('android/', import.meta.url)) ? 'sync' : 'add'
execFileSync(process.execPath, [cap, command, 'android'], {cwd, stdio: 'inherit'})
