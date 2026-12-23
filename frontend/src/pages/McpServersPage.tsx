import { useCallback, useState } from 'react'
import { LockKeyhole, Wrench } from 'lucide-react'
import { Identity, ManagementList } from '../components/management-list'
import { McpToolsDrawer } from '../components/mcp-tools-drawer'
import { FieldGroup, FormDrawer, SwitchField } from '../components/saas-ui/form-drawer'
import { ListFilter } from '../components/saas-ui/list-controls'
import { useCollection } from '../hooks/use-collection'
import { useEditor } from '../hooks/use-editor'
import { useListQuery } from '../hooks/use-list-query'
import {
  createMcpServer,
  deleteMcpServer,
  listMcpServers,
  toggleMcpServerEnabled,
  updateMcpServer,
  type McpServerView,
  type McpTransportType,
} from '../api/mcp'

const transports = [
  { value: 'STREAMABLE_HTTP', label: 'Streamable HTTP' },
  { value: 'SSE', label: 'HTTP + SSE' },
]

type McpDraft = {
  name: string
  description: string
  transportType: McpTransportType
  endpointUrl: string
  authHeadersJson: string
  clearAuthHeaders: boolean
  timeoutSeconds: string
  enabled: boolean
}

const EMPTY_DRAFT: McpDraft = {
  name: '',
  description: '',
  transportType: 'STREAMABLE_HTTP',
  endpointUrl: '',
  authHeadersJson: '',
  clearAuthHeaders: false,
  timeoutSeconds: '30',
  enabled: true,
}

function toDraft(item: McpServerView): McpDraft {
  return {
    name: item.name,
    description: item.description ?? '',
    transportType: item.transportType,
    endpointUrl: item.endpointUrl,
    authHeadersJson: '',
    clearAuthHeaders: false,
    timeoutSeconds: String(item.timeoutSeconds),
    enabled: item.enabled,
  }
}

function parseAuthHeadersInput(raw: string): Record<string, string> | null {
  const trimmed = raw.trim()
  if (!trimmed) return null
  let parsed: unknown
  try {
    parsed = JSON.parse(trimmed)
  } catch {
    throw new Error('认证请求头必须为合法 JSON 对象，例如 {"Authorization":"Bearer xxx"}')
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('认证请求头必须为键值对 JSON 对象')
  }
  const result: Record<string, string> = {}
  for (const [k, v] of Object.entries(parsed as Record<string, unknown>)) {
    if (typeof v !== 'string') {
      throw new Error(`认证请求头 "${k}" 的值必须为字符串`)
    }
    if (k.trim()) {
      result[k.trim()] = v
    }
  }
  return result
}

function syncBadge(status: string) {
  if (status === 'OK') return { cls: 'af-badge af-badge-success', text: '已同步' }
  if (status === 'FAILED') return { cls: 'af-badge af-badge-danger', text: '同步失败' }
  return { cls: 'af-badge af-badge-warning', text: '待同步' }
}

export function McpServersPage() {
  const query = useListQuery('transportType')
  const { keyword, transportType, enabled } = query.filters
  const data = useCollection(useCallback(
    (signal: AbortSignal) => listMcpServers({ keyword, transportType, enabled }, signal),
    [keyword, transportType, enabled],
  ))
  const editor = useEditor(EMPTY_DRAFT, toDraft, data.reload)
  const { draft, setDraft, editing } = editor
  const [toolsTarget, setToolsTarget] = useState<McpServerView | null>(null)

  const latestToolsTarget = toolsTarget
    ? (data.rows.find((row) => row.id === toolsTarget.id) ?? toolsTarget)
    : null

  function save() {
    const name = draft.name.trim()
    const endpointUrl = draft.endpointUrl.trim()
    if (!name) return editor.setError('请填写 MCP 服务名称')
    if (!endpointUrl) return editor.setError('请填写远程端点 URL')
    const timeoutSeconds = Number(draft.timeoutSeconds)
    if (!Number.isInteger(timeoutSeconds) || timeoutSeconds < 3 || timeoutSeconds > 300) {
      return editor.setError('工具调用超时需在 3 ~ 300 秒之间')
    }
    let authHeaders: Record<string, string> | null
    try {
      authHeaders = draft.clearAuthHeaders ? null : parseAuthHeadersInput(draft.authHeadersJson)
    } catch (error) {
      editor.setError(error instanceof Error ? error.message : '认证请求头格式不正确')
      return
    }

    const payload = {
      name,
      description: draft.description.trim() || null,
      transportType: draft.transportType,
      endpointUrl,
      authHeaders: authHeaders ?? undefined,
      clearAuthHeaders: editing ? draft.clearAuthHeaders : undefined,
      timeoutSeconds,
      enabled: draft.enabled,
    }
    void editor.save(
      () => editing ? updateMcpServer(editing.id, payload) : createMcpServer(payload),
      `已${editing ? '更新' : '创建'} MCP 服务「${name}」`,
    )
  }

  return (
    <>
      <ManagementList
        title='MCP 工具服务'
        noun='MCP 服务'
        name={(item) => item.name}
        data={data}
        query={query}
        searchLabel='搜索 MCP 名称、说明或端点地址'
        filters={
          <ListFilter
            label='传输模式'
            value={transportType}
            options={transports}
            onSelect={(value) => query.setFilter('transportType', value)}
          />
        }
        columns={[
          {
            id: 'name',
            label: '服务名称',
            mobile: 'title',
            cell: (item) => <Identity name={item.name} note={item.description} detail={item.endpointUrl} />,
          },
          {
            id: 'transport',
            label: '传输模式',
            width: '15%',
            cell: (item) => (
              <span className='af-badge'>
                {item.transportType === 'STREAMABLE_HTTP' ? 'Streamable HTTP' : 'HTTP + SSE'}
              </span>
            ),
          },
          {
            id: 'auth',
            label: '认证头',
            width: '15%',
            cell: (item) => (
              <span className='af-credentials'>
                <LockKeyhole size={13} aria-hidden='true' />
                {item.hasAuthHeaders ? item.authHeaderKeys.join(', ') : '无认证头'}
              </span>
            ),
          },
          {
            id: 'tools',
            label: '工具同步',
            width: '18%',
            cell: (item) => {
              const badge = syncBadge(item.syncStatus)
              return (
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.375rem', flexWrap: 'wrap' }}>
                  <span className={badge.cls}>
                    <span className='af-dot' aria-hidden='true' />{badge.text}
                  </span>
                  <span className='af-muted' style={{ display: 'inline-flex', alignItems: 'center', gap: '0.2rem' }}>
                    <Wrench size={12} aria-hidden='true' />{item.toolsCount}
                  </span>
                </div>
              )
            },
          },
        ]}
        emptyHint='添加远程 MCP 服务（Streamable HTTP / SSE），同步工具列表后即可绑定给 Agent 调用。'
        create={() => editor.create()}
        edit={editor.edit}
        toggle={toggleMcpServerEnabled}
        remove={deleteMcpServer}
        deleteHint='此操作不可恢复。若仍有 Agent 绑定该 MCP 服务，请先解除绑定。'
        extraAction={(item) => (
          <button type='button' className='af-link-btn' onClick={() => setToolsTarget(item)}>
            工具
          </button>
        )}
        notice={editor.notice}
        setNotice={editor.setNotice}
      />

      <FormDrawer
        {...editor.drawer}
        title={editing ? `编辑 MCP 服务 · ${editing.name}` : '新建 MCP 服务'}
        labels={{ cancel: '取消', save: editing ? '保存修改' : '创建服务', saving: '保存中...' }}
        onSave={save}
      >
        <FieldGroup title='基本信息'>
          <div className='su-field-pair'>
            <label>
              <span>服务名称 *</span>
              <input
                required
                maxLength={64}
                placeholder='例如 crm-mcp'
                value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })}
              />
            </label>
            <label>
              <span>传输模式 *</span>
              <select
                value={draft.transportType}
                onChange={(event) => setDraft({ ...draft, transportType: event.target.value as McpTransportType })}
              >
                {transports.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </select>
            </label>
          </div>
          <label>
            <span>功能说明 <small>选填</small></span>
            <input
              maxLength={255}
              placeholder='例如，内部工单与客户信息只读查询工具'
              value={draft.description}
              onChange={(event) => setDraft({ ...draft, description: event.target.value })}
            />
          </label>
        </FieldGroup>

        <FieldGroup title='远程连接配置'>
          <label>
            <span>Endpoint URL *</span>
            <input
              type='url'
              required
              maxLength={512}
              placeholder={draft.transportType === 'STREAMABLE_HTTP' ? 'https://mcp.internal.com/mcp' : 'https://mcp.internal.com/sse'}
              value={draft.endpointUrl}
              onChange={(event) => setDraft({ ...draft, endpointUrl: event.target.value })}
            />
            <small>支持包含路径前缀与查询参数的完整 http:// 或 https:// 端点地址。</small>
          </label>
          <label>
            <span>单次工具超时（秒） *</span>
            <input
              type='number'
              required
              min={3}
              max={300}
              value={draft.timeoutSeconds}
              onChange={(event) => setDraft({ ...draft, timeoutSeconds: event.target.value })}
            />
          </label>
        </FieldGroup>

        <FieldGroup
          title='认证请求头'
          summary={editing?.hasAuthHeaders ? `已配置 (${editing.authHeaderKeys.join(', ')})` : '未配置'}
        >
          <label>
            <span>请求头 JSON <small>选填，AES-GCM 加密存储</small></span>
            <textarea
              rows={3}
              disabled={draft.clearAuthHeaders}
              placeholder='{"Authorization": "Bearer your-token"}'
              value={draft.authHeadersJson}
              onChange={(event) => setDraft({ ...draft, authHeadersJson: event.target.value })}
            />
            {editing?.hasAuthHeaders && (
              <small>留空则保持不变，输入新的 JSON 将覆盖已保存的认证请求头。</small>
            )}
          </label>
          {editing?.hasAuthHeaders && (
            <SwitchField
              label='清空已保存的认证请求头'
              checked={draft.clearAuthHeaders}
              onChange={(clearAuthHeaders) => setDraft({ ...draft, clearAuthHeaders })}
            />
          )}
        </FieldGroup>

        <SwitchField
          label='启用 MCP 服务'
          hint='停用后将断开缓存连接，且不再向 Agent 暴露该服务下的工具。'
          checked={draft.enabled}
          onChange={(enabled) => setDraft({ ...draft, enabled })}
        />
      </FormDrawer>

      {latestToolsTarget && (
        <McpToolsDrawer
          key={latestToolsTarget.id}
          server={latestToolsTarget}
          onSynced={data.reload}
          onClose={() => setToolsTarget(null)}
        />
      )}
    </>
  )
}
