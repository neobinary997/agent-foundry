import { useCallback, useState } from 'react'
import { LockKeyhole, Wrench } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Identity, ManagementList } from '../components/management-list'
import { McpConfigEditor } from '../components/mcp-config-editor'
import { McpHeaderFields } from '../components/mcp-header-fields'
import { McpToolsDialog } from '../components/mcp-tools-dialog'
import { Select } from '../components/saas-ui/select'
import { FieldGroup, FormDialog, SwitchField } from '../components/saas-ui/form-dialog'
import { ListFilter } from '../components/saas-ui/list-controls'
import { useCollection } from '../hooks/use-collection'
import { useEditor } from '../hooks/use-editor'
import { useListQuery } from '../hooks/use-list-query'
import { changeConfig, changeForm, EMPTY_DRAFT, resolveAuthHeaders, type McpDraft } from '../utils/mcp-config'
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

function toDraft(item: McpServerView): McpDraft {
  return {
    ...EMPTY_DRAFT,
    name: item.name,
    description: item.description ?? '',
    transportType: item.transportType,
    endpointUrl: item.endpointUrl,
    headerRows: item.authHeaderKeys.map((key, id) => ({ id, key, savedKey: key, value: '' })),
    timeoutSeconds: String(item.timeoutSeconds),
    enabled: item.enabled,
  }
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
  const [toolsTarget, setToolsTarget] = useState<McpServerView | null>(null)
  const { draft, editing } = editor
  const { headers: authHeaders, headerChanges, error: headerError } = resolveAuthHeaders(draft, editing?.authHeaderKeys)
  const blocked = Boolean(draft.configError || headerError)
  const unreadable = editing?.hasAuthHeaders && !editing.authHeaderKeys.length
  const count = draft.headerRows.filter(row => row.key.trim()).length
  const headerSummary = draft.clearAuthHeaders ? '保存后清空'
    : unreadable ? '无法读取' : headerError ? `请检查第 ${headerError.index + 1} 项`
    : count ? `已配置 ${count} 项` : editing?.hasAuthHeaders ? '保存后清空' : '未配置'

  function setDraft(next: McpDraft) {
    editor.setError(null)
    editor.setDraft(editing ? next : changeForm(next))
  }

  function setConfig(text: string) {
    editor.setError(null)
    editor.setDraft(changeConfig(draft, text))
  }

  const latestToolsTarget = toolsTarget
    ? (data.rows.find((row) => row.id === toolsTarget.id) ?? toolsTarget)
    : null

  function save() {
    if (blocked) return
    const name = draft.name.trim()
    const endpointUrl = draft.endpointUrl.trim()
    if (!name) return editor.setError('请填写 MCP 服务名称')
    if (!endpointUrl) return editor.setError('请填写远程端点 URL')
    const timeoutSeconds = Number(draft.timeoutSeconds)
    if (!Number.isInteger(timeoutSeconds) || timeoutSeconds < 3 || timeoutSeconds > 300) {
      return editor.setError('工具调用超时需在 3 ~ 300 秒之间')
    }

    const payload = {
      name,
      description: draft.description.trim() || null,
      transportType: draft.transportType,
      endpointUrl,
      authHeaders,
      headerChanges,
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
        subtitle='接入远程 Streamable HTTP / SSE MCP 服务，同步工具 Schema 并授权给 Agent 调用。'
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
            cell: (item) => <Identity tone='amber' icon={<Wrench className='size-4' />} name={item.name} note={item.description} detail={item.endpointUrl} />,
          },
          {
            id: 'transport',
            label: '传输模式',
            width: '15%',
            cell: (item) => (
              <Badge variant='secondary' className='af-badge'>
                {item.transportType === 'STREAMABLE_HTTP' ? 'Streamable HTTP' : 'HTTP + SSE'}
              </Badge>
            ),
          },
          {
            id: 'auth',
            label: '请求头',
            width: '15%',
            cell: (item) => (
              <span className='af-credentials'>
                <LockKeyhole size={13} aria-hidden='true' />
                {item.authHeaderKeys.join(', ') || (item.hasAuthHeaders ? '无法读取' : '无请求头')}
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
                  <Badge variant='secondary' className={badge.cls}>
                    <span className='af-dot' aria-hidden='true' />{badge.text}
                  </Badge>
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
          <Button variant='link' type='button' className='af-link-btn' onClick={() => setToolsTarget(item)}>
            工具
          </Button>
        )}
        notice={editor.notice}
        setNotice={editor.setNotice}
      />

      <FormDialog size='large'
        {...editor.dialog}
        title={editing ? `编辑 MCP 服务 · ${editing.name}` : '新建 MCP 服务'}
        labels={{ cancel: '取消', save: editing ? '保存修改' : '创建服务', saving: '保存中...' }}
        onSave={save}
        saveDisabled={blocked}
      >
        {!editing && (
          <McpConfigEditor
            draft={draft}
            headerError={headerError}
            onChange={setConfig}
            onFileError={(configError) => editor.setDraft({ ...draft, configError })}
            onRestore={() => setDraft({ ...draft, configJson: '', configError: undefined })}
          />
        )}
        <FieldGroup title='基本信息'>
          <div className='su-field-pair'>
            <Label>
              <span>服务名称 *</span>
              <Input
                required
                maxLength={64}
                placeholder='例如 crm-mcp'
                value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })}
              />
            </Label>
            <Label>
              <span>传输模式 *</span>
              <Select value={draft.transportType} options={transports}
                onValueChange={(transportType) => setDraft({ ...draft, transportType: transportType as McpTransportType })} />
            </Label>
          </div>
          <Label>
            <span>功能说明 <small>选填</small></span>
            <Input
              maxLength={255}
              placeholder='例如，内部工单与客户信息只读查询工具'
              value={draft.description}
              onChange={(event) => setDraft({ ...draft, description: event.target.value })}
            />
          </Label>
        </FieldGroup>

        <FieldGroup title='远程连接配置'>
          <Label>
            <span>Endpoint URL *</span>
            <Input
              type='url'
              required
              maxLength={512}
              placeholder={draft.transportType === 'STREAMABLE_HTTP' ? 'https://mcp.internal.com/mcp' : 'https://mcp.internal.com/sse'}
              value={draft.endpointUrl}
              onChange={(event) => setDraft({ ...draft, endpointUrl: event.target.value })}
            />
            <small>{/[?&](key|token|api[_-]?key|access_token)=/i.test(draft.endpointUrl)
              ? '注意：URL 中的密钥会明文保存并显示在列表中。'
              : '支持包含路径前缀与查询参数的完整 http:// 或 https:// 端点地址。'}</small>
          </Label>
          <Label>
            <span>单次工具超时（秒） *</span>
            <Input
              type='number'
              required
              min={3}
              max={300}
              value={draft.timeoutSeconds}
              onChange={(event) => setDraft({ ...draft, timeoutSeconds: event.target.value })}
            />
          </Label>
        </FieldGroup>

        <FieldGroup title='请求头' summary={headerSummary}>
          <McpHeaderFields
            rows={draft.headerRows}
            error={headerError}
            disabled={draft.clearAuthHeaders || Boolean(unreadable)}
            onChange={headerRows => setDraft({ ...draft, headerRows })}
          />
          <small>{unreadable ? '无法读取已保存的请求头，请检查加密配置。'
            : editing?.hasAuthHeaders ? '已保存的值已隐藏，留空则保持不变。改名后需重新填写值。'
            : editing ? '请求头将加密存储。' : '请求头将加密存储。新填的值会在顶部 JSON 中明文显示。'}</small>
          {editing?.hasAuthHeaders && (
            <SwitchField
              label='清空已保存的请求头'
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
      </FormDialog>

      {latestToolsTarget && (
        <McpToolsDialog
          key={latestToolsTarget.id}
          server={latestToolsTarget}
          onSynced={data.reload}
          onClose={() => setToolsTarget(null)}
        />
      )}
    </>
  )
}
