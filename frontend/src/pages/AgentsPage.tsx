import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { Bot, Wrench } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Toggle } from '@/components/ui/toggle'
import { Hint } from '@/components/saas-ui/hint'
import { Identity, ManagementList } from '../components/management-list'
import { KnowledgeOptions, retrievalDefaults, type KnowledgeDraft } from '../components/knowledge-options'
import { Select } from '../components/saas-ui/select'
import { DialogTabPanel, FieldGroup, FormDialog, SwitchField } from '../components/saas-ui/form-dialog'
import { useCollection, useListResult } from '../hooks/use-collection'
import { useListQuery } from '../hooks/use-list-query'
import { useEditor } from '../hooks/use-editor'
import { listModels } from '../api/models'
import { canLowerReasoning, runtimeOptions, withReasoningEffort } from '../utils/agent-runtime'
import { listMcpServers } from '../api/mcp'
import { listSkills } from '../api/skills'
import {
  createAgent,
  deleteAgent,
  getAgentBindingCount,
  knowledgeModeLabels,
  listAgentPage,
  toggleAgentEnabled,
  updateAgent,
  type AgentMcpBindingItem,
  type AgentView,
} from '../api/agents'

type AgentDraft = KnowledgeDraft & {
  name: string
  description: string
  runtimeType: string
  lowReasoningEffort: boolean
  modelId: string
  systemPrompt: string
  temperature: string
  maxTokens: string
  maxSteps: string
  runTimeoutSeconds: string
  toolResultMaxChars: string
  historyWindowSize: string
  enabled: boolean
  mcpBindings: AgentMcpBindingItem[]
  skillIds: number[]
}

function createEmptyDraft(defaultModelId: string): AgentDraft {
  return {
    name: '',
    description: '',
    runtimeType: 'NATIVE',
    lowReasoningEffort: false,
    modelId: defaultModelId,
    systemPrompt: '你是一个专业、严谨的企业内部助手，请清晰简洁地回答用户问题。',
    temperature: '',
    maxTokens: '',
    maxSteps: '10',
    runTimeoutSeconds: '180',
    toolResultMaxChars: '8000',
    historyWindowSize: '20',
    enabled: true,
    mcpBindings: [],
    skillIds: [],
    knowledgeBaseIds: [],
    knowledgeMode: 'AUTO',
    ...retrievalDefaults,
    knowledgeMaxChars: '6000',
  }
}

function toDraft(item: AgentView): AgentDraft {
  return {
    name: item.name,
    description: item.description ?? '',
    runtimeType: item.runtimeType,
    lowReasoningEffort: runtimeOptions(item.runtimeConfigJson)?.reasoningEffort === 'low',
    modelId: item.modelId != null ? String(item.modelId) : '',
    systemPrompt: item.systemPrompt,
    temperature: item.temperature != null ? String(item.temperature) : '',
    maxTokens: item.maxTokens != null ? String(item.maxTokens) : '',
    maxSteps: String(item.maxSteps),
    runTimeoutSeconds: String(item.runTimeoutSeconds),
    toolResultMaxChars: String(item.toolResultMaxChars),
    historyWindowSize: String(item.historyWindowSize),
    enabled: item.enabled,
    knowledgeBaseIds: item.knowledgeBaseIds,
    skillIds: item.skillIds ?? [],
    knowledgeMode: item.knowledgeMode ?? 'AUTO',
    knowledgeTopK: String(item.knowledgeTopK),
    knowledgeMinScore: String(item.knowledgeMinScore),
    knowledgeMaxChars: String(item.knowledgeMaxChars),
    mcpBindings: (item.mcpBindings ?? []).map((b) => ({
      mcpServerId: b.mcpServerId,
      allowedTools: b.allowedTools,
    })),
  }
}

const loadModels = (signal: AbortSignal) => listModels({ modelType: 'CHAT' }, signal)
const loadMcpServers = (signal: AbortSignal) => listMcpServers({}, signal)

export function AgentsPage() {
  const navigate = useNavigate()
  const query = useListQuery()
  const { keyword, enabled } = query.filters
  const { page, pageSize } = query
  const result = useListResult(
    useCallback((signal: AbortSignal) => listAgentPage({ keyword, enabled, page, pageSize }, signal),
      [keyword, enabled, page, pageSize]),
  )
  const data = { ...result, rows: result.data?.items ?? [] }
  const models = useCollection(loadModels)
  const editor = useEditor(createEmptyDraft(''), toDraft, data.reload)
  const editingOpen = editor.dialog.open
  const mcpServers = useCollection(useCallback(
    (signal: AbortSignal) => editingOpen ? loadMcpServers(signal) : Promise.resolve([]),
    [editingOpen],
  ))
  const { draft, setDraft, editing } = editor
  const skills = useCollection(useCallback(
    (signal: AbortSignal) => editingOpen ? listSkills(signal) : Promise.resolve([]),
    [editingOpen],
  ))
  const [activeTab, setActiveTab] = useState('basic')

  useEffect(() => {
    if (editor.dialog.open) setActiveTab('basic')
  }, [editor.dialog.open, editing?.id])

  const preferred = models.rows.find((model) => model.enabled && model.providerEnabled) ?? models.rows[0]
  const boundModel = models.rows.find((model) => String(model.id) === draft.modelId)
  const incompatible = !boundModel?.supportTools && (draft.skillIds.length > 0 ||
    (draft.knowledgeBaseIds.length > 0 && draft.knowledgeMode === 'TOOL'))
  const capabilityCount = draft.knowledgeBaseIds.length + draft.mcpBindings.length + draft.skillIds.length

  function toggleMcpServer(serverId: number) {
    const exists = draft.mcpBindings.some((b) => b.mcpServerId === serverId)
    const nextBindings = exists
      ? draft.mcpBindings.filter((b) => b.mcpServerId !== serverId)
      : [...draft.mcpBindings, { mcpServerId: serverId, allowedTools: null }]
    setDraft({ ...draft, mcpBindings: nextBindings })
  }

  function toggleAllowedTool(serverId: number, toolName: string, allToolNames: string[]) {
    const nextBindings = draft.mcpBindings.map((binding) => {
      if (binding.mcpServerId !== serverId) return binding
      const current = binding.allowedTools ?? allToolNames
      const next = current.includes(toolName) ? current.filter((t) => t !== toolName) : [...current, toolName]
      const normalized = next.length === allToolNames.length ? null : next
      return { ...binding, allowedTools: normalized }
    })
    setDraft({ ...draft, mcpBindings: nextBindings })
  }

  function failOn(tab: string, message: string) {
    setActiveTab(tab)
    editor.setError(message)
  }

  function handleSave() {
    editor.setError(null)
    if (!draft.name.trim()) return failOn('basic', '请填写 Agent 名称')
    const modelId = Number(draft.modelId)
    if (!Number.isInteger(modelId) || modelId <= 0 || boundModel?.modelType !== 'CHAT') {
      return failOn('basic', '请选择一个对话模型')
    }
    if (!draft.systemPrompt.trim()) return failOn('basic', '请填写系统提示词 (System Prompt)')

    let temperature: number | null = null
    if (draft.temperature.trim()) {
      const parsed = Number(draft.temperature)
      if (Number.isNaN(parsed) || parsed < 0 || parsed > 2) return failOn('guardrails', '采样温度需在 0 ~ 2 之间')
      temperature = parsed
    }
    let maxTokens: number | null = null
    if (draft.maxTokens.trim()) {
      const parsed = Number(draft.maxTokens)
      if (!Number.isInteger(parsed) || parsed < 1) return failOn('guardrails', '单次最大输出 Token 必须为正整数')
      maxTokens = parsed
    }
    const maxSteps = Number(draft.maxSteps)
    if (draft.skillIds.length && maxSteps < 2) return failOn('guardrails', '绑定技能时，最大循环步数至少为 2')
    if (!Number.isInteger(maxSteps) || maxSteps < 1 || maxSteps > 30) {
      return failOn('guardrails', '最大循环步数 (max_steps) 必须在 1 ~ 30 之间')
    }
    const runTimeoutSeconds = Number(draft.runTimeoutSeconds)
    if (!Number.isInteger(runTimeoutSeconds) || runTimeoutSeconds < 10 || runTimeoutSeconds > 3600) {
      return failOn('guardrails', '单次总超时需在 10 ~ 3600 秒之间')
    }
    const toolResultMaxChars = Number(draft.toolResultMaxChars)
    if (!Number.isInteger(toolResultMaxChars) || toolResultMaxChars < 500 || toolResultMaxChars > 200000) {
      return failOn('guardrails', '工具结果截断字符数需在 500 ~ 200000 之间')
    }
    const historyWindowSize = Number(draft.historyWindowSize)
    if (!Number.isInteger(historyWindowSize) || historyWindowSize < 1 || historyWindowSize > 200) {
      return failOn('guardrails', '历史消息窗口需在 1 ~ 200 轮之间')
    }

    const knowledge = draft.knowledgeBaseIds.length ? draft : editing ? toDraft(editing) : createEmptyDraft('')
    const options = runtimeOptions(editing?.runtimeConfigJson)
    if (!options) return failOn('basic', '运行时配置格式有误，请先修复原配置，以免覆盖已有设置。')
    const payload = {
      name: draft.name.trim(),
      description: draft.description.trim() || null,
      runtimeType: draft.runtimeType,
      runtimeConfigJson: withReasoningEffort(options, canLowerReasoning(boundModel) && draft.lowReasoningEffort),
      modelId,
      systemPrompt: draft.systemPrompt.trim(),
      temperature,
      maxTokens,
      maxSteps,
      runTimeoutSeconds,
      toolResultMaxChars,
      historyWindowSize,
      enabled: draft.enabled,
      mcpBindings: draft.mcpBindings,
      skillIds: draft.skillIds,
      knowledgeBaseIds: draft.knowledgeBaseIds,
      knowledgeMode: knowledge.knowledgeMode,
      knowledgeTopK: Number(knowledge.knowledgeTopK),
      knowledgeMinScore: Number(knowledge.knowledgeMinScore),
      knowledgeMaxChars: Number(knowledge.knowledgeMaxChars),
    }
    void editor.save(
      () => (editing ? updateAgent(editing.id, payload) : createAgent(payload)),
      `已${editing ? '更新' : '创建'} Agent「${payload.name}」`,
    )
  }

  return (
    <>
      <ManagementList
        title='Agent 管理'
        subtitle='编排智能体的对话模型、系统提示词、知识库、技能与 MCP 工具权限。'
        noun='Agent'
        name={(item) => item.name}
        data={data}
        serverTotal={result.data?.total ?? 0}
        options={models}
        query={query}
        searchLabel='搜索 Agent 名称、描述或模型'
        prerequisite={
          !models.loading && !models.error && !preferred ? (
            <span>
              请先
              <Link className='af-link-btn' to='/providers'>
                配置可用模型
              </Link>
              。
            </span>
          ) : undefined
        }
        emptyHint='创建 Agent，绑定对话模型、知识库、技能和 MCP 工具，并设置系统提示词与运行限制。'
        create={() => editor.create(createEmptyDraft(preferred ? String(preferred.id) : ''))}
        edit={editor.edit}
        toggle={toggleAgentEnabled}
        remove={deleteAgent}
        notice={editor.notice}
        setNotice={editor.setNotice}
        loadBindingCount={getAgentBindingCount}
        deleteHint={(_, count) => {
          if (count === 0) return '当前没有渠道绑定该 Agent。删除不可恢复。'
          const channels = count === undefined ? '所有关联渠道' : `已绑定的 ${count} 个渠道`
          return `删除后将自动解除与${channels}的绑定。渠道配置和连接保留，未绑定期间收到的有效消息按积压规则处理。删除不可恢复。`
        }}
        extraAction={(item) => (
          <Button
            variant='link'
            type='button'
            className='af-link-btn'
            onClick={() => navigate(`/playground?agentId=${item.id}`)}
          >
            调试
          </Button>
        )}
        columns={[
          {
            id: 'name',
            label: 'Agent 名称',
            mobile: 'title',
            cell: (item) => (
              <Identity
                tone='emerald'
                icon={<Bot className='size-4' />}
                name={item.name}
                detail={item.description}
                note={
                  item.knowledgeBaseIds.length
                    ? `${item.knowledgeBaseIds.length} 个知识库 · ${knowledgeModeLabels[item.knowledgeMode ?? 'AUTO']}`
                    : null
                }
              />
            ),
          },
          {
            id: 'model',
            label: '绑定模型',
            width: '22%',
            cell: (item) => (
              <div>
                <Hint text={`${item.providerName ?? ''} / ${item.modelDisplayName ?? item.modelId ?? '-'}`}>
                  <div className='af-truncate font-medium'>
                    {item.providerName ? `${item.providerName} / ` : ''}
                    {item.modelDisplayName ?? `#${item.modelId ?? '-'}`}
                  </div>
                </Hint>
                {item.modelCode && (
                  <Hint text={item.modelCode}>
                    <div className='af-mono af-muted af-truncate'>{item.modelCode}</div>
                  </Hint>
                )}
                {!item.modelAvailable && (
                  <Badge variant='secondary' className='af-badge af-badge-warning mt-1'>
                    模型或厂商已停用
                  </Badge>
                )}
              </div>
            ),
          },
          {
            id: 'mcp',
            label: '技能与 MCP',
            width: '19%',
            cell: (item) => {
              const bindings = item.mcpBindings ?? []
              const skillCount = item.skillIds?.length ?? 0
              if (bindings.length === 0 && !skillCount) {
                return <span className='af-muted'>未绑定</span>
              }
              return (
                <div className='af-capabilities'>
                  {skillCount > 0 && <Badge variant='secondary' className='af-badge'>{skillCount} 个技能</Badge>}
                  {bindings.map((b) => (
                    <Hint
                      key={b.mcpServerId}
                      text={b.allowedTools ? `仅允许 ${b.allowedTools.length} 个工具` : '允许全部工具'}
                    >
                      <Badge variant='secondary' className={`af-badge ${b.mcpServerEnabled ? '' : 'af-badge-warning'}`}>
                        <Wrench size={11} aria-hidden='true' />
                        {b.mcpServerName ?? `#${b.mcpServerId}`}
                      </Badge>
                    </Hint>
                  ))}
                </div>
              )
            },
          },
          {
            id: 'guardrails',
            label: '运行限制',
            width: '17%',
            cell: (item) => (
              <div className='af-mono af-muted text-xs leading-relaxed'>
                <div>
                  {item.maxSteps} 步 · {item.runTimeoutSeconds}s
                </div>
                <div>窗口 {item.historyWindowSize} 轮</div>
              </div>
            ),
          },
        ]}
      />

      <FormDialog
        size='large'
        {...editor.dialog}
        saveDisabled={incompatible}
        title={editing ? `编辑 Agent · ${editing.name}` : '新建 Agent'}
        description={`运行时：${draft.runtimeType}`}
        tabs={[
          { id: 'basic', label: '基础与提示词' },
          { id: 'capabilities', label: '知识库、技能与 MCP', count: capabilityCount },
          { id: 'guardrails', label: '参数与护栏' },
        ]}
        activeTab={activeTab}
        onTabChange={setActiveTab}
        labels={{ cancel: '取消', save: editing ? '保存修改' : '创建 Agent', saving: '保存中…' }}
        onSave={handleSave}
      >
        <DialogTabPanel id='basic' activeTab={activeTab} onReveal={setActiveTab}>
          <FieldGroup
            paired
            title={
              <span className='inline-flex items-center gap-2'>
                <span>基本信息</span>
                <Badge variant='secondary' className='af-badge'>
                  {draft.runtimeType}
                </Badge>
              </span>
            }
          >
            <Label>
              <span>Agent 名称 *</span>
              <Input
                type='text'
                required
                maxLength={64}
                placeholder='例如，研发支持助手'
                value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })}
              />
            </Label>

            <Label>
              <span>
                职责说明 <small>选填</small>
              </span>
              <Input
                type='text'
                maxLength={255}
                placeholder='谁会在什么场景下使用它'
                value={draft.description}
                onChange={(event) => setDraft({ ...draft, description: event.target.value })}
              />
            </Label>
          </FieldGroup>

          <FieldGroup title='模型与提示词'>
            <Label>
              <span>
                对话模型 * {boundModel && <small className='af-mono'>{boundModel.modelCode}</small>}
              </span>
              <Select
                required
                value={draft.modelId}
                placeholder='请选择模型'
                onValueChange={(modelId) => setDraft({ ...draft, modelId, lowReasoningEffort: false })}
                options={models.rows.map((m) => ({
                  value: String(m.id),
                  label:
                    (m.providerName ?? '#' + m.providerId) +
                    ' / ' +
                    m.displayName +
                    (m.id !== boundModel?.id ? ' (' + m.modelCode + ')' : '') +
                    (!m.enabled || !m.providerEnabled ? ' [已停用]' : ''),
                }))}
              />
              {boundModel && (!boundModel.enabled || !boundModel.providerEnabled) && (
                <Badge variant='secondary' className='af-badge af-badge-warning'>
                  所选模型或厂商已停用
                </Badge>
              )}
              {incompatible && (
                <span className='af-field-error' role='alert'>
                  {draft.skillIds.length ? '绑定技能需要支持工具调用的模型，请更换模型或解除技能绑定。' : '请更换支持工具调用的模型，或将知识库改为自动检索。'}
                </span>
              )}
            </Label>

            <Label>
              <span>系统提示词 *</span>
              <Textarea
                rows={6}
                required
                placeholder='定义 Agent 角色、回答风格与业务约束…'
                value={draft.systemPrompt}
                onChange={(event) => setDraft({ ...draft, systemPrompt: event.target.value })}
              />
            </Label>
          </FieldGroup>

          {canLowerReasoning(boundModel) && (
            <SwitchField
              label='低推理强度'
              hint='适合简短问答，可更快显示正文。复杂任务的回答质量可能下降。请确认该模型支持 reasoning_effort=low。'
              checked={draft.lowReasoningEffort}
              onChange={(lowReasoningEffort) => setDraft({ ...draft, lowReasoningEffort })}
            />
          )}
          <SwitchField
            label='启用 Agent'
            hint='保存后从下一次任务开始生效。'
            checked={draft.enabled}
            onChange={(enabled) => setDraft({ ...draft, enabled })}
          />
        </DialogTabPanel>

        <DialogTabPanel id='capabilities' activeTab={activeTab} onReveal={setActiveTab}>
          {editor.dialog.open && (
            <KnowledgeOptions
              agentId={editing?.id}
              draft={draft}
              supportTools={!!boundModel?.supportTools}
              update={(changes) => setDraft({ ...draft, ...changes })}
            />
          )}

          <FieldGroup title='绑定技能' summary={draft.skillIds.length ? `已选 ${draft.skillIds.length} 个技能` : '未绑定'}>
            <span className='af-muted'>需要支持工具调用的模型和至少 2 个循环步数。已停用的技能可保留绑定。</span>
            {skills.loading ? <span role='status'>正在加载技能…</span> : skills.error ? (
              <div role='alert' className='flex items-center gap-2'>
                <span>{skills.error}</span>
                <Button type='button' variant='outline' size='sm' onClick={skills.reload}>重试</Button>
              </div>
            ) : !skills.rows.length ? (
              <span className='af-muted'>暂无技能，可前往 <Link className='af-link-btn' to='/skills'>技能管理</Link> 创建。</span>
            ) : (
              <div className='grid gap-2'>
                {skills.rows.map((skill) => {
                  const checked = draft.skillIds.includes(skill.id)
                  return <Card key={skill.id} className='af-binding-card'>
                    <Label className='flex items-start gap-2'>
                      <Checkbox checked={checked} disabled={!skill.enabled && !checked}
                        onCheckedChange={(value) => setDraft({ ...draft, skillIds: value
                          ? [...draft.skillIds, skill.id] : draft.skillIds.filter((id) => id !== skill.id) })} />
                      <span className='min-w-0 wrap-anywhere'>
                        {skill.name} {!skill.enabled && <Badge variant='secondary'>已停用</Badge>}
                        <span className='af-muted block'>{skill.description}</span>
                      </span>
                    </Label>
                  </Card>
                })}
              </div>
            )}
            {!skills.loading && !skills.error && draft.skillIds.filter(id => !skills.rows.some(skill => skill.id === id)).map(id => (
              <Button key={id} type='button' variant='outline' onClick={() => setDraft({
                ...draft, skillIds: draft.skillIds.filter(value => value !== id),
              })}>移除已失效的技能 #{id}</Button>
            ))}
          </FieldGroup>

          <FieldGroup
            title='绑定 MCP 工具'
            summary={draft.mcpBindings.length === 0 ? '未绑定' : `已选 ${draft.mcpBindings.length} 个 MCP 服务`}
          >
            {mcpServers.loading ? (
              <div className='af-muted' role='status'>正在加载 MCP 服务…</div>
            ) : mcpServers.error ? (
              <div role='alert' className='flex items-center gap-2'>
                <span>{mcpServers.error}</span>
                <Button type='button' variant='outline' size='sm' onClick={mcpServers.reload}>重试</Button>
              </div>
            ) : mcpServers.rows.length === 0 ? (
              <div className='af-muted'>
                暂无可用的 MCP 服务，可先前往{' '}
                <Link className='af-link-btn' to='/mcp-servers'>
                  MCP 工具服务
                </Link>{' '}
                配置并同步工具。
              </div>
            ) : (
              <div className='grid gap-2'>
                {mcpServers.rows.map((server) => {
                  const binding = draft.mcpBindings.find((b) => b.mcpServerId === server.id)
                  const selected = !!binding
                  const allToolNames = server.cachedTools.map((t) => t.name)
                  const activeToolNames = binding?.allowedTools ?? allToolNames
                  return (
                    <Card key={server.id} className='af-binding-card'>
                      <div className='af-binding-head'>
                        <Label>
                          <Checkbox checked={selected} onCheckedChange={() => toggleMcpServer(server.id)} />
                          <span className='font-medium'>{server.name}</span>
                          {!server.enabled && (
                            <Badge variant='secondary' className='af-badge af-badge-warning'>
                              已停用
                            </Badge>
                          )}
                        </Label>
                        <span className='af-muted text-xs'>{server.toolsCount} 个工具</span>
                      </div>
                      {selected && allToolNames.length > 0 && (
                        <div className='af-binding-tools'>
                          {server.cachedTools.map((tool) => {
                            const checked = activeToolNames.includes(tool.name)
                            return (
                              <Toggle
                                key={tool.name}
                                type='button'
                                pressed={checked}
                                className='af-tool-chip'
                                title={
                                  tool.readOnlyHint === true
                                    ? '只读工具：同一步内连续只读工具可并发执行'
                                    : undefined
                                }
                                onPressedChange={() => toggleAllowedTool(server.id, tool.name, allToolNames)}
                              >
                                <span>{tool.name}</span>
                                {tool.readOnlyHint === true && (
                                  <span className='ml-1 text-[0.65rem] text-(--success)'>只读</span>
                                )}
                              </Toggle>
                            )
                          })}
                        </div>
                      )}
                      {selected && allToolNames.length === 0 && (
                        <small>该 MCP 尚未同步工具，请先在 MCP 工具服务页执行同步。</small>
                      )}
                    </Card>
                  )
                })}
              </div>
            )}
          </FieldGroup>
        </DialogTabPanel>

        <DialogTabPanel id='guardrails' activeTab={activeTab} onReveal={setActiveTab}>
          <FieldGroup paired title='生成参数'>
            <Label>
              <span>采样温度（0 ~ 2，可选）</span>
              <Input
                type='number'
                min={0}
                max={2}
                step='any'
                placeholder='留空使用模型默认'
                value={draft.temperature}
                onChange={(event) => setDraft({ ...draft, temperature: event.target.value })}
              />
            </Label>

            <Label>
              <span>最大输出 Token（可选）</span>
              <Input
                type='number'
                min={1}
                placeholder='留空跟随模型默认'
                value={draft.maxTokens}
                onChange={(event) => setDraft({ ...draft, maxTokens: event.target.value })}
              />
            </Label>
          </FieldGroup>

          <FieldGroup paired title='安全与运行护栏'>
            <Label>
              <span>最大循环步数 (1 ~ 30) *</span>
              <Input
                type='number'
                min={1}
                max={30}
                required
                value={draft.maxSteps}
                onChange={(event) => setDraft({ ...draft, maxSteps: event.target.value })}
              />
            </Label>

            <Label>
              <span>单次任务总超时（秒） *</span>
              <Input
                type='number'
                min={10}
                max={3600}
                required
                value={draft.runTimeoutSeconds}
                onChange={(event) => setDraft({ ...draft, runTimeoutSeconds: event.target.value })}
              />
            </Label>

            <Label>
              <span>工具返回值截断字符数 *</span>
              <Input
                type='number'
                min={500}
                max={200000}
                step={1}
                required
                value={draft.toolResultMaxChars}
                onChange={(event) => setDraft({ ...draft, toolResultMaxChars: event.target.value })}
              />
            </Label>

            <Label>
              <span>历史消息窗口轮数 *</span>
              <Input
                type='number'
                min={1}
                max={200}
                required
                value={draft.historyWindowSize}
                onChange={(event) => setDraft({ ...draft, historyWindowSize: event.target.value })}
              />
            </Label>
          </FieldGroup>
        </DialogTabPanel>
      </FormDialog>
    </>
  )
}
