import {execFileSync} from 'node:child_process'
import {existsSync, readFileSync, writeFileSync} from 'node:fs'
import {fileURLToPath} from 'node:url'

const origin = process.env.VITE_API_URL
if (!origin || new URL(origin).protocol !== 'https:' || new URL(origin).origin !== origin) {
  throw Error('Укажите VITE_API_URL=https://ваш-домен без / в конце')
}
const cwd = fileURLToPath(new URL('.', import.meta.url))
const cap = fileURLToPath(new URL('../../node_modules/@capacitor/cli/bin/capacitor', import.meta.url))
const command = existsSync(new URL('android/', import.meta.url)) ? 'sync' : 'add'
execFileSync(process.execPath, [cap, command, 'android'], {cwd, stdio: 'inherit'})

const versionCode = process.env.ANDROID_VERSION_CODE
const versionName = process.env.ANDROID_VERSION_NAME
if (versionCode !== undefined || versionName !== undefined) {
  if (!/^[1-9]\d*$/.test(versionCode || '') || Number(versionCode) > 2100000000) {
    throw Error('ANDROID_VERSION_CODE должен быть целым числом от 1 до 2100000000')
  }
  if (!/^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$/.test(versionName || '')) {
    throw Error('Укажите человекочитаемый ANDROID_VERSION_NAME без пробелов и спецсимволов')
  }
  const buildFile = fileURLToPath(new URL('android/app/build.gradle', import.meta.url))
  let gradle = readFileSync(buildFile, 'utf8')
  const codePattern = /^([ \t]*versionCode[ \t]+)\d+/m
  const namePattern = /^([ \t]*versionName[ \t]+)"[^"]*"/m
  if (!codePattern.test(gradle) || !namePattern.test(gradle)) {
    throw Error('Не удалось найти versionCode/versionName в android/app/build.gradle')
  }
  gradle = gradle.replace(codePattern, (_, prefix) => `${prefix}${versionCode}`)
  gradle = gradle.replace(namePattern, (_, prefix) => `${prefix}${JSON.stringify(versionName)}`)
  writeFileSync(buildFile, gradle)
  console.log(`Android version: ${versionName} (${versionCode})`)
}
