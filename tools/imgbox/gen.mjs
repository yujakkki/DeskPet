#!/usr/bin/env node
/**
 * imgbox — 通过 65535 中转站生成图片（gpt-image 系列 / gemini image / grok-imagine）
 *
 * 用法：
 *   node gen.mjs -p "提示词" [-m gpt-image-2] [-n 1] [-s 1024x1024] [-q high] [-o 输出目录]
 *   node gen.mjs -p "改成水彩风格" -r ./ref.png          # 带参考图（走 /images/edits）
 *   node gen.mjs --models                               # 列出可用图像模型
 *
 * 配置：本文件同目录的 config.json，结构 { "base": "...", "key": "sk-..." }
 * 也可用环境变量 IMG_BASE / IMG_KEY / IMG_CONF 覆盖。
 * 归档：--category/--name 会把图复制进项目 assets/<category>/，联网上传已移除。
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const CONF_PATH =
  process.env.IMG_CONF ||
  path.join(path.dirname(fileURLToPath(import.meta.url)), 'config.json')

function loadConf() {
  let c = {}
  try { c = JSON.parse(fs.readFileSync(CONF_PATH, 'utf8')) } catch {}
  return {
    base: (process.env.IMG_BASE || c.base || 'https://api.65536.space/v1').replace(/\/+$/, ''),
    key: process.env.IMG_KEY || c.key || '',
    model: c.model || 'gpt-image-2',
    outDir: c.outDir || path.join(process.cwd(), 'preview', 'imgbox'),
  }
}

const IMAGE_HINT = /image|imagine|flux|dall|banana|seedream|qwen-image|kolors/i

function parseArgs(argv) {
  const a = { prompt: '', n: 1, size: '1024x1024', quality: '', model: null, out: null, refs: [], api: 'auto', listModels: false, quiet: false, timeout: 300000, category: '', name: '', note: '', tags: [], noUpload: false }
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i]
    const v = argv[i + 1]
    if (k === '-p' || k === '--prompt') { a.prompt = v; i++ }
    else if (k === '-n' || k === '--n') { a.n = Math.max(1, parseInt(v) || 1); i++ }
    else if (k === '-s' || k === '--size') { a.size = v; i++ }
    else if (k === '-q' || k === '--quality') { a.quality = v; i++ }
    else if (k === '-m' || k === '--model') { a.model = v; i++ }
    else if (k === '-o' || k === '--out') { a.out = v; i++ }
    else if (k === '-r' || k === '--ref') { a.refs.push(v); i++ }
    else if (k === '--api') { a.api = v; i++ }
    else if (k === '--models' || k === '--list-models') { a.listModels = true }
    else if (k === '--quiet') { a.quiet = true }
    else if (k === '--timeout') { a.timeout = parseInt(v) * 1000; i++ }
    else if (k === '--category') { a.category = v; i++ }
    else if (k === '--name') { a.name = v; i++ }
    else if (k === '--note') { a.note = v; i++ }
    else if (k === '--tags') { a.tags = String(v).split(',').map((s) => s.trim()).filter(Boolean); i++ }
    else if (k === '--no-upload') { a.noUpload = true }
    else if (!a.prompt && !k.startsWith('-')) { a.prompt = k }
  }
  return a
}

function die(msg) {
  console.error('ERROR: ' + msg)
  process.exit(1)
}

async function req(url, opts) {
  const res = await fetch(url, opts)
  const text = await res.text()
  let json = null
  try { json = JSON.parse(text) } catch {}
  if (!res.ok) {
    const detail = json?.error?.message || json?.message || text.slice(0, 600)
    die(`HTTP ${res.status} @ ${url}\n${detail}`)
  }
  return json
}

async function listModels(conf) {
  const j = await req(conf.base + '/models', { headers: { Authorization: `Bearer ${conf.key}` } })
  const all = (j.data || []).map((m) => m.id)
  const imgs = all.filter((id) => IMAGE_HINT.test(id))
  console.log('图像模型：')
  imgs.forEach((id) => console.log('  ' + id))
  console.log(`\n共 ${all.length} 个模型 / ${imgs.length} 个图像模型`)
}

function extFromMime(mime, fallback = 'png') {
  if (!mime) return fallback
  if (mime.includes('jpeg')) return 'jpg'
  if (mime.includes('webp')) return 'webp'
  return 'png'
}

async function saveB64(b64, dir, stamp, idx) {
  const buf = Buffer.from(b64, 'base64')
  const file = path.join(dir, `${stamp}_${idx}.png`)
  fs.writeFileSync(file, buf)
  return file
}

async function saveUrl(url, dir, stamp, idx) {
  const res = await fetch(url)
  if (!res.ok) die(`下载图片失败 HTTP ${res.status}`)
  const mime = res.headers.get('content-type') || ''
  const buf = Buffer.from(await res.arrayBuffer())
  const file = path.join(dir, `${stamp}_${idx}.${extFromMime(mime)}`)
  fs.writeFileSync(file, buf)
  return file
}

/** 从各种响应形态里抽出图片 */
function extractImages(j) {
  const out = []
  const data = j?.data || j?.output || j?.images || []
  for (const item of Array.isArray(data) ? data : []) {
    if (item.b64_json) out.push({ b64: item.b64_json })
    else if (item.url) out.push({ url: item.url })
    else if (item.image_url) out.push({ url: item.image_url })
  }
  if (j?.b64_json) out.push({ b64: j.b64_json })
  if (j?.url) out.push({ url: j.url })
  return out
}

/** 出图后归档进项目资产库：assets/<category>/<name>.png，纯本地复制 */
function archiveToProject(files, a) {
  if (!a.name) return []
  const base = path.resolve(process.cwd(), 'assets', a.category || 'generated')
  fs.mkdirSync(base, { recursive: true })
  const out = []
  for (let i = 0; i < files.length; i++) {
    const ext = path.extname(files[i])
    let stem = String(a.name).replace(/\.(png|jpg|webp)$/i, '')
    // 保留中文等 Unicode 字母，只把空白和标点压成下划线
    stem = stem.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '_').replace(/^_+|_+$/g, '') || `img_${Date.now()}`
    const name = files.length > 1 ? `${stem}_${i + 1}${ext}` : `${stem}${ext}`
    const dst = path.join(base, name)
    fs.copyFileSync(files[i], dst)
    out.push(dst)
  }
  return out
}

async function generateImages(conf, a) {
  const model = a.model || conf.model
  const body = { model, prompt: a.prompt, n: a.n, size: a.size }
  if (a.quality) body.quality = a.quality
  const j = await req(conf.base + '/images/generations', {
    method: 'POST',
    headers: { Authorization: `Bearer ${conf.key}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(a.timeout),
  })
  return { images: extractImages(j), raw: j }
}

async function editImages(conf, a) {
  const model = a.model || conf.model
  const form = new FormData()
  form.append('model', model)
  form.append('prompt', a.prompt)
  form.append('n', String(a.n))
  form.append('size', a.size)
  if (a.quality) form.append('quality', a.quality)
  for (const r of a.refs) {
    if (!fs.existsSync(r)) die('参考图不存在：' + r)
    const buf = fs.readFileSync(r)
    form.append('image[]', new Blob([buf]), path.basename(r))
  }
  const j = await req(conf.base + '/images/edits', {
    method: 'POST',
    headers: { Authorization: `Bearer ${conf.key}` },
    body: form,
    signal: AbortSignal.timeout(a.timeout),
  })
  return { images: extractImages(j), raw: j }
}

async function main() {
  const a = parseArgs(process.argv.slice(2))
  const conf = loadConf()

  if (!conf.key) {
    die(`未配置 API key。请在 ${CONF_PATH} 写入 {"key":"sk-..."}，或设置环境变量 IMG_KEY`)
  }
  if (a.listModels) return listModels(conf)
  if (!a.prompt) die('缺少提示词。用 -p "..." 传入')

  const dir = a.out || conf.outDir
  fs.mkdirSync(dir, { recursive: true })
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)

  const t0 = Date.now()
  let result
  if (a.refs.length) {
    result = await editImages(conf, a)
  } else {
    try {
      result = await generateImages(conf, a)
    } catch (e) {
      // 部分中转把 gpt-image 只有 chat/responses 通道，这里不自动降级，交给上层换模型
      throw e
    }
  }

  const imgs = result.images
  if (!imgs.length) {
    console.error('未解析到图片，原始响应：')
    console.error(JSON.stringify(result.raw).slice(0, 2000))
    process.exit(2)
  }

  const files = []
  for (let i = 0; i < imgs.length; i++) {
    const item = imgs[i]
    files.push(item.b64 ? await saveB64(item.b64, dir, stamp, i) : await saveUrl(item.url, dir, stamp, i))
  }

  const assetIds = archiveToProject(files, a)
  const secs = ((Date.now() - t0) / 1000).toFixed(1)
  if (a.quiet) {
    console.log(JSON.stringify({ files, assets: assetIds, model: a.model || conf.model, seconds: Number(secs) }))
  } else {
    console.log(`完成 · ${a.model || conf.model} · ${files.length} 张 · ${secs}s`)
    files.forEach((f) => console.log(f))
    assetIds.forEach((id) => console.log('asset: ' + id))
    if (result.raw?.usage) console.log('usage: ' + JSON.stringify(result.raw.usage))
  }
}

main().catch((e) => die(e?.stack || String(e)))
