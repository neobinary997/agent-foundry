import { useCallback, useEffect, useRef, useState } from 'react'
import { Wrench } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Spinner } from '@/components/ui/spinner'
import { DialogFrame, FieldGroup } from './saas-ui/form-dialog'
import { cancelOperation, createOperationId } from '../api/client'
import { syncMcpServerTools, type McpServerView, type McpSyncResult, type McpToolDescriptor } from '../api/mcp'

export function McpCachedToolsList({ tools }: { tools: McpToolDescriptor[] }) {
  if (tools.length === 0) {
    return <div className='af-muted'>暂未同步到任何工具，点击下方「测试连接并同步工具」拉取远程工具列表。</div>
  }
  return (
    <div className='grid gap-2'>
      {tools.map((tool) => (
        <Collapsible key={tool.name} className='af-pg-tool-card'>
          <CollapsibleTrigger>
            <span className='inline-flex items-center gap-1.5 text-foreground'>
              <Wrench size={14} aria-hidden='true' />
              <span className='af-mono'>{tool.name}</span>
              {tool.readOnlyHint === true && (
                <Badge
                  variant='secondary'
                  className='af-badge af-badge-success'
                  title='MCP 工具声明为只读，同一步内连续只读工具支持并发执行'
                >
                  只读
                </Badge>
              )}
            </span>
            <span className='af-muted text-xs'>Schema</span>
          </CollapsibleTrigger>
          <CollapsibleContent>
            {tool.description && <div className='af-muted mt-1.5'>{tool.description}</div>}
            <pre className='af-pg-code'>{JSON.stringify(tool.inputSchema ?? {}, null, 2)}</pre>
          </CollapsibleContent>
        </Collapsible>
      ))}
    </div>
  )
}

type ActiveSync = {
  controller: AbortController
  operationId: string
}

export function McpToolsDialog({
  server,
  onSynced,
  onClose,
}: {
  server: McpServerView
  onSynced: () => void
  onClose: () => void
}) {
  const [syncing, setSyncing] = useState(false)
  const [cancelledNotice, setCancelledNotice] = useState(false)
  const [result, setResult] = useState<McpSyncResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const activeSyncRef = useRef<ActiveSync | null>(null)

  const cancelActiveSync = useCallback((showNotice: boolean) => {
    const active = activeSyncRef.current
    if (!active) return
    activeSyncRef.current = null
    setSyncing(false)
    active.controller.abort()
    void cancelOperation(active.operationId)
    if (showNotice) setCancelledNotice(true)
  }, [])

  useEffect(
    () => () => {
      const active = activeSyncRef.current
      if (!active) return
      activeSyncRef.current = null
      active.controller.abort()
      void cancelOperation(active.operationId)
    },
    [server.id],
  )

  const tools = result?.success ? result.tools : server.cachedTools

  function handleClose() {
    cancelActiveSync(false)
    onClose()
  }

  async function runSync() {
    if (activeSyncRef.current) return
    setError(null)
    setResult(null)
    setCancelledNotice(false)
    const controller = new AbortController()
    const operationId = createOperationId()
    const current: ActiveSync = { controller, operationId }
    activeSyncRef.current = current
    setSyncing(true)
    try {
      const data = await syncMcpServerTools(server.id, controller.signal, operationId)
      if (!controller.signal.aborted && activeSyncRef.current === current) {
        setResult(data)
        onSynced()
      }
    } catch (cause) {
      if (!controller.signal.aborted && activeSyncRef.current === current) {
        setError(cause instanceof Error ? cause.message : '同步工具请求失败')
      }
    } finally {
      if (activeSyncRef.current === current) {
        activeSyncRef.current = null
        setSyncing(false)
      }
    }
  }

  return (
    <DialogFrame
      size='large'
      open
      title={`工具列表与同步 · ${server.name}`}
      description={
        <span>
          {server.transportType} · <span className='af-mono'>{server.endpointUrl}</span>
        </span>
      }
      saving={syncing}
      allowCloseWhileBusy
      onCancelOperation={() => cancelActiveSync(true)}
      cancelOperationLabel='取消同步'
      labels={{ cancel: '关闭', save: '测试连接并同步工具', saving: '同步中…' }}
      error={error}
      onClose={handleClose}
      onSave={() => void runSync()}
    >
      {syncing && (
        <div
          role='status'
          className='mb-4 flex items-center gap-2.5 rounded-lg border border-border bg-(--surface-subtle) px-3 py-2.5 text-xs text-muted-foreground'
        >
          <Spinner className='size-3.5 text-(--brand)' aria-hidden='true' />
          <span>正在连接远程 MCP 服务并拉取工具列表，你可以随时点击「取消同步」或关闭弹窗，后台连接会同步中止。</span>
        </div>
      )}

      {!syncing && cancelledNotice && (
        <div
          role='status'
          className='mb-4 rounded-lg border border-border bg-(--surface-subtle) px-3 py-2 text-xs text-muted-foreground'
        >
          已取消本次同步并通知服务端释放连接，原有缓存工具保持不变。
        </div>
      )}

      {result && (
        <FieldGroup title='本次同步结果'>
          <Card className='af-test-result' role='status'>
            <div>
              <Badge variant='secondary' className={`af-badge ${result.success ? 'af-badge-success' : 'af-badge-danger'}`}>
                <span className='af-dot' aria-hidden='true' />
                {result.success ? '同步成功' : '同步失败'}
              </Badge>
            </div>
            <div className='af-test-metrics'>
              <Card className='af-test-metric'>
                <span>发现工具数</span>
                <strong>{result.toolsCount}</strong>
              </Card>
              <Card className='af-test-metric'>
                <span>同步耗时</span>
                <strong>{result.durationMs} ms</strong>
              </Card>
            </div>
            {!result.success && result.errorMessage && <div className='af-field-error'>错误信息：{result.errorMessage}</div>}
          </Card>
        </FieldGroup>
      )}

      {!result && server.lastError && server.syncStatus === 'FAILED' && (
        <Alert variant='destructive' className='af-alert-box mb-4'>
          <span>最近一次同步失败：{server.lastError}</span>
        </Alert>
      )}

      <FieldGroup
        title={
          <span className='inline-flex items-center gap-2'>
            <span>已缓存工具</span>
            <Badge variant='secondary' className='af-badge'>
              {tools.length} 个
            </Badge>
          </span>
        }
      >
        <McpCachedToolsList tools={tools} />
      </FieldGroup>
    </DialogFrame>
  )
}
