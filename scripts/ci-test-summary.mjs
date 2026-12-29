// 读取 Maven Surefire 或 Node --test-reporter=junit 的 XML 报告，输出 Markdown 汇总到 GITHUB_STEP_SUMMARY。
import { appendFileSync, existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { basename, join, relative } from 'node:path'

const [title, ...targets] = process.argv.slice(2)
if (!title || targets.length === 0) {
  console.error('用法：node scripts/ci-test-summary.mjs <标题> <XML文件或目录> [...]')
  process.exit(2)
}

function collectXmlFiles(paths) {
  const files = []
  for (const raw of paths) {
    if (!existsSync(raw)) continue
    const stat = statSync(raw)
    if (stat.isFile()) {
      if (raw.endsWith('.xml')) files.push(raw)
    } else if (stat.isDirectory()) {
      for (const entry of readdirSync(raw).sort()) {
        const full = join(raw, entry)
        if (statSync(full).isFile() && entry.endsWith('.xml')) {
          files.push(full)
        }
      }
    }
  }
  return files
}

function decodeXml(text) {
  if (!text) return ''
  return text
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, '$1')
    .replace(/&#x([0-9a-fA-F]+);/g, (_, hex) => String.fromCodePoint(parseInt(hex, 16)))
    .replace(/&#([0-9]+);/g, (_, dec) => String.fromCodePoint(parseInt(dec, 10)))
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&')
}

function parseAttrs(raw) {
  const attrs = {}
  const pattern = /([A-Za-z_][\w:.-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')/g
  let match
  while ((match = pattern.exec(raw)) !== null) {
    attrs[match[1]] = decodeXml(match[2] ?? match[3] ?? '')
  }
  return attrs
}

function stripNoise(xml) {
  return xml
    .replace(/<properties\b[^>]*>[\s\S]*?<\/properties>/g, '')
    .replace(/<system-out\b[^>]*>[\s\S]*?<\/system-out>/g, '')
    .replace(/<system-err\b[^>]*>[\s\S]*?<\/system-err>/g, '')
}

function extractTag(body, tagName) {
  const paired = new RegExp(`<${tagName}\\b([^>]*)>([\\s\\S]*?)<\\/${tagName}>`)
  const selfClosing = new RegExp(`<${tagName}\\b([^>]*?)\\/>`)
  const m1 = body.match(paired)
  if (m1) {
    return { attrs: parseAttrs(m1[1]), text: decodeXml(m1[2]).trim() }
  }
  const m2 = body.match(selfClosing)
  if (m2) {
    return { attrs: parseAttrs(m2[1]), text: '' }
  }
  return null
}

function parseXmlFile(filePath) {
  const raw = readFileSync(filePath, 'utf8')
  const cleaned = stripNoise(raw)
  const cases = []
  const casePattern = /<testcase\b([^>]*?)(?:\/>|>([\s\S]*?)<\/testcase>)/g
  let match
  while ((match = casePattern.exec(cleaned)) !== null) {
    const attrs = parseAttrs(match[1])
    const body = match[2] ?? ''
    const failure = extractTag(body, 'failure')
    const error = extractTag(body, 'error')
    const skipped = extractTag(body, 'skipped')
    const status = error ? 'error' : failure ? 'failure' : skipped ? 'skipped' : 'passed'
    const detail = error ?? failure ?? skipped
    const suite = attrs.file
      ? relative(process.cwd(), attrs.file)
      : attrs.classname || basename(filePath, '.xml')
    cases.push({
      suite,
      name: attrs.name || '(unnamed)',
      time: Number.parseFloat(attrs.time || '0') || 0,
      status,
      message: detail?.attrs?.message || detail?.attrs?.type || '',
      body: detail?.text || '',
    })
  }

  // 解析总耗时：优先读 testsuite 的 time 或 Node 注释中的 duration_ms
  let durationSec = 0
  const suiteTags = [...cleaned.matchAll(/<testsuite\b([^>]*)>/g)]
  if (suiteTags.length > 0) {
    for (const tag of suiteTags) {
      const attrs = parseAttrs(tag[1])
      durationSec += Number.parseFloat(attrs.time || '0') || 0
    }
  } else {
    const durationMs = raw.match(/<!--\s*duration_ms\s+([0-9.]+)\s*-->/)
    if (durationMs) {
      durationSec = (Number.parseFloat(durationMs[1]) || 0) / 1000
    } else {
      durationSec = cases.reduce((sum, item) => sum + item.time, 0)
    }
  }

  return { cases, durationSec }
}

function escapeMd(text) {
  return String(text ?? '')
    .replace(/\|/g, '\\|')
    .replace(/\r?\n/g, ' ')
    .trim()
}

function escapeHtml(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/\r?\n/g, ' ')
    .trim()
}

function formatDuration(sec) {
  if (sec < 1) return `${Math.round(sec * 1000)} ms`
  return `${sec.toFixed(2)} s`
}

const xmlFiles = collectXmlFiles(targets)
const lines = []

if (xmlFiles.length === 0) {
  lines.push(`## ⚠️ ${title}`)
  lines.push('')
  lines.push('未生成 JUnit 测试报告（可能尚未执行到测试阶段或前置构建失败）。')
  lines.push('')
} else {
  let total = 0
  let passed = 0
  let failed = 0
  let errors = 0
  let skipped = 0
  let durationSec = 0
  const problems = []
  const skippedCases = []

  for (const file of xmlFiles) {
    const result = parseXmlFile(file)
    durationSec += result.durationSec
    for (const item of result.cases) {
      total += 1
      if (item.status === 'passed') passed += 1
      else if (item.status === 'failure') {
        failed += 1
        problems.push(item)
      } else if (item.status === 'error') {
        errors += 1
        problems.push(item)
      } else if (item.status === 'skipped') {
        skipped += 1
        skippedCases.push(item)
      }
    }
  }

  const ok = failed === 0 && errors === 0 && total > 0
  const icon = ok ? '✅' : '❌'
  lines.push(`## ${icon} ${title}`)
  lines.push('')
  lines.push('| 总数 | 通过 | 失败 | 错误 | 跳过 | 耗时 |')
  lines.push('| ---: | ---: | ---: | ---: | ---: | ---: |')
  lines.push(`| ${total} | ${passed} | ${failed} | ${errors} | ${skipped} | ${formatDuration(durationSec)} |`)
  lines.push('')

  if (problems.length > 0) {
    lines.push('### 失败与错误明细')
    lines.push('')
    for (const item of problems.slice(0, 20)) {
      const label = `${escapeHtml(item.suite)} :: ${escapeHtml(item.name)}`
      lines.push(`<details><summary><code>${label}</code></summary>`)
      lines.push('')
      const snippet = [item.message, item.body].filter(Boolean).join('\n').slice(0, 1500)
      lines.push('````text')
      lines.push(snippet || '(无详细报错信息)')
      lines.push('````')
      lines.push('')
      lines.push('</details>')
      lines.push('')
    }
    if (problems.length > 20) {
      lines.push(`其余 ${problems.length - 20} 条失败用例请查看完整任务日志。`)
      lines.push('')
    }
  }

  if (skippedCases.length > 0) {
    const bySuite = new Map()
    for (const item of skippedCases) {
      const key = `${item.suite}${item.message ? ` (${item.message})` : ''}`
      bySuite.set(key, (bySuite.get(key) ?? 0) + 1)
    }
    lines.push('<details><summary>跳过的用例分布</summary>')
    lines.push('')
    for (const [key, count] of bySuite.entries()) {
      lines.push(`- \`${escapeMd(key)}\`: ${count}`)
    }
    lines.push('')
    lines.push('</details>')
    lines.push('')
  }

  console.log(`${title}: total=${total} passed=${passed} failed=${failed} errors=${errors} skipped=${skipped} (${formatDuration(durationSec)})`)
}

const markdown = lines.join('\n')
const summaryPath = process.env.GITHUB_STEP_SUMMARY
if (summaryPath) {
  appendFileSync(summaryPath, markdown + '\n', 'utf8')
} else if (xmlFiles.length === 0) {
  console.log(markdown)
}
