import type { McpTransportType } from '../api/mcp'

export type HeaderRow = { id: number; key: string; value: string; savedKey?: string }
export type HeaderError = { index: number; field: 'key' | 'value'; message: string }

export type McpDraft = {
  name: string
  description: string
  transportType: McpTransportType
  endpointUrl: string
  headerRows: HeaderRow[]
  clearAuthHeaders: boolean
  timeoutSeconds: string
  enabled: boolean
  configJson: string
  configError?: string
}

export const EMPTY_DRAFT: McpDraft = {
  name: '',
  description: '',
  transportType: 'STREAMABLE_HTTP',
  endpointUrl: '',
  headerRows: [],
  clearAuthHeaders: false,
  timeoutSeconds: '30',
  enabled: true,
  configJson: '',
}

type JsonObject = Record<string, unknown>

function field(server: JsonObject, ...names: string[]) {
  const matches = names.filter(key => Object.hasOwn(server, key))
  if (matches.length > 1) throw new Error(names.join('、') + ' 只能指定一个。')
  return matches[0] ?? names[0]
}

function isObject(value: unknown): value is JsonObject {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function parseJson(raw: string, label: string): unknown {
  try {
    return JSON.parse(raw)
  } catch {
    // 浏览器的解析异常可能包含粘贴的密钥片段。
    throw new Error(label + ' 格式有误，请检查双引号、逗号和括号。')
  }
}

function headerRowsOf(headers: unknown): HeaderRow[] {
  if (headers === undefined) return []
  if (!isObject(headers)) throw new Error('请求头必须是 JSON 对象。')
  return Object.entries(headers).map(([key, value], id) => {
    if (!key.trim() || typeof value !== 'string') {
      throw new Error('请求头名称不能为空，值必须是字符串。')
    }
    if (/[\r\n]/.test(key + value)) throw new Error('请求头不能包含换行符。')
    return { id, key: key.trim(), value }
  })
}

export function isSavedHeader(row: HeaderRow) {
  return row.savedKey?.toLowerCase() === row.key.trim().toLowerCase()
}

export function resolveAuthHeaders({ headerRows, clearAuthHeaders }: McpDraft, savedKeys?: string[]): {
  headerChanges?: Record<string, string | null>
  headers?: Record<string, string>
  error?: HeaderError
} {
  if (clearAuthHeaders) return {}
  const names = new Set<string>()
  const entries: [string, string][] = []
  for (const [index, row] of headerRows.entries()) {
    const key = row.key.trim()
    if (!row.savedKey && !key && !row.value.trim()) continue
    if (!key) return { error: { index, field: 'key', message: '请填写请求头名称。' } }
    if (!/^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/.test(key)) {
      return { error: { index, field: 'key', message: '请求头名称不能包含空格或非法字符。' } }
    }
    if (names.has(key.toLowerCase())) {
      return { error: { index, field: 'key', message: '请求头名称重复，名称不区分大小写。' } }
    }
    names.add(key.toLowerCase())
    if (!row.value && isSavedHeader(row)) continue
    if (!row.value.trim()) {
      const message = row.savedKey ? '修改名称后请重新填写请求头值。' : '请填写请求头值。'
      return { error: { index, field: 'value', message } }
    }
    entries.push([key, row.value])
  }
  if (savedKeys) {
    const removed = savedKeys.filter(key => !names.has(key.toLowerCase())).map(key => [key, null] as const)
    if (!entries.length && !removed.length) return {}
    return { headerChanges: Object.fromEntries([...entries, ...removed]) }
  }
  return entries.length ? { headers: Object.fromEntries(entries) } : {}
}

function unpack(raw: string) {
  const root = parseJson(raw, 'JSON')
  if (!isObject(root)) throw new Error('请粘贴一个 MCP 服务配置对象。')
  const wrapper = field(root, 'mcpServers', 'servers')
  if (!(wrapper in root)) return { root, wrapper: null, name: root.name ?? '', server: root }
  const servers = root[wrapper]
  if (!isObject(servers) || Object.keys(servers).length !== 1) {
    throw new Error('一次只能创建一个服务，请在 ' + wrapper + ' 中保留一项。')
  }
  const [[name, server]] = Object.entries(servers)
  if (!isObject(server)) throw new Error('服务配置必须是 JSON 对象。')
  return { root, wrapper, name, server }
}

function configFields(server: JsonObject) {
  return {
    url: field(server, 'url', 'serverUrl', 'endpointUrl'),
    type: field(server, 'type', 'transport', 'transportType'),
    headers: field(server, 'headers', 'authHeaders'),
    enabled: field(server, 'enabled', 'disabled'),
  }
}

function transportOf(type: unknown, url: string): McpTransportType {
  if (type === undefined) return /\/sse\/?$/i.test(url.split(/[?#]/)[0]) ? 'SSE' : 'STREAMABLE_HTTP'
  const value = typeof type === 'string' ? type.toLowerCase().replace(/[-_ ]/g, '') : ''
  if (value === 'sse') return 'SSE'
  if (value === 'http' || value === 'streamablehttp') return 'STREAMABLE_HTTP'
  throw new Error('仅支持 Streamable HTTP 和 SSE 远程服务。')
}

export function changeConfig(previous: McpDraft, configJson: string): McpDraft {
  if (!configJson.trim()) return EMPTY_DRAFT
  try {
    const { name, server } = unpack(configJson)
    if ('command' in server || server.type === 'stdio') {
      throw new Error('暂不支持本地 stdio 命令，请粘贴含 url 的远程配置。')
    }
    const fields = configFields(server)
    const url = server[fields.url]
    if (typeof url !== 'string' || !/^https?:\/\//i.test(url.trim()) || !URL.canParse(url)) {
      throw new Error('请提供以 http:// 或 https:// 开头的 url。')
    }
    const { description = '', timeoutSeconds = Number(EMPTY_DRAFT.timeoutSeconds) } = server
    const flag = server[fields.enabled]
    if (typeof name !== 'string' || typeof description !== 'string' ||
        (flag !== undefined && typeof flag !== 'boolean')) {
      throw new Error('名称和说明应为字符串，启用状态应为布尔值。')
    }
    if (typeof timeoutSeconds !== 'number' || !Number.isInteger(timeoutSeconds) ||
        timeoutSeconds < 3 || timeoutSeconds > 300) {
      throw new Error('timeoutSeconds 应为 3 到 300 之间的整数。')
    }
    const headers = server[fields.headers]
    return {
      ...EMPTY_DRAFT,
      configJson,
      name,
      description,
      transportType: transportOf(server[fields.type], url.trim()),
      endpointUrl: url.trim(),
      headerRows: headerRowsOf(headers),
      timeoutSeconds: String(timeoutSeconds),
      enabled: fields.enabled === 'disabled' ? !flag : flag ?? true,
    }
  } catch (error) {
    return { ...previous, configJson, configError: error instanceof Error ? error.message : '配置解析失败。' }
  }
}

// 只在表单侧修改时重新序列化，避免 JSON 输入过程中移动光标。
export function changeForm(draft: McpDraft): McpDraft {
  if (draft.configError) return draft
  const { headers, error } = resolveAuthHeaders(draft)
  if (error) return draft
  const { root, wrapper, server } = draft.configJson
    ? unpack(draft.configJson)
    : { root: {}, wrapper: 'mcpServers', server: {} as JsonObject }
  const fields = configFields(server)
  server[fields.url] = draft.endpointUrl
  server[fields.type] = fields.type === 'transportType' ? draft.transportType
    : draft.transportType === 'SSE' ? 'sse' : 'http'
  server[fields.headers] = headers
  server.description = draft.description || undefined
  server.timeoutSeconds = draft.timeoutSeconds && ('timeoutSeconds' in server || draft.timeoutSeconds !== EMPTY_DRAFT.timeoutSeconds)
    ? Number(draft.timeoutSeconds) : undefined
  if (fields.enabled === 'disabled') server.disabled = !draft.enabled
  else if ('enabled' in server || !draft.enabled) server.enabled = draft.enabled
  if (!wrapper) server.name = draft.name
  const config = wrapper ? { ...root, [wrapper]: { [draft.name]: server } } : server
  return { ...draft, configJson: JSON.stringify(config, null, 2) }
}
