import { useEffect, useRef, useState } from 'react'
import { Wrench } from 'lucide-react'
import { DialogFrame, FieldGroup } from './saas-ui/form-dialog'
import { syncMcpServerTools, type McpServerView, type McpSyncResult } from '../api/mcp'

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
  const [result, setResult] = useState<McpSyncResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const controllerRef = useRef<AbortController | null>(null)

  useEffect(() => () => {
    controllerRef.current?.abort()
    controllerRef.current = null
  }, [server.id])

  const tools = result?.success ? result.tools : server.cachedTools

  async function runSync() {
    if (controllerRef.current) return
    setError(null)
    setResult(null)
    const controller = new AbortController()
    controllerRef.current = controller
    setSyncing(true)
    try {
      const data = await syncMcpServerTools(server.id, controller.signal)
      if (!controller.signal.aborted) {
        setResult(data)
        onSynced()
      }
    } catch (cause) {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : '同步工具请求失败')
      }
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null
        setSyncing(false)
      }
    }
  }

  return (
    <DialogFrame size='large'
      open
      title={`工具列表与同步 · ${server.name}`}
      description={<span>{server.transportType} · <span className='af-mono'>{server.endpointUrl}</span></span>}
      saving={syncing}
      labels={{ cancel: '关闭', save: '测试连接并同步工具', saving: '同步中...' }}
      error={error}
      onClose={onClose}
      onSave={() => void runSync()}
    >
      {result && (
        <FieldGroup title='本次同步结果'>
          <div className='af-test-result' role='status'>
            <div>
              <span className={`af-badge ${result.success ? 'af-badge-success' : 'af-badge-danger'}`}>
                <span className='af-dot' aria-hidden='true' />{result.success ? '同步成功' : '同步失败'}
              </span>
            </div>
            <div className='af-test-metrics'>
              <div className='af-test-metric'><span>发现工具数</span><strong>{result.toolsCount}</strong></div>
              <div className='af-test-metric'><span>同步耗时</span><strong>{result.durationMs} ms</strong></div>
            </div>
            {!result.success && result.errorMessage && (
              <div className='af-field-error'>错误信息：{result.errorMessage}</div>
            )}
          </div>
        </FieldGroup>
      )}

      {!result && server.lastError && server.syncStatus === 'FAILED' && (
        <div className='af-alert-box' role='alert'>
          <span>最近一次同步失败：{server.lastError}</span>
        </div>
      )}

      <FieldGroup title={<>已缓存工具 <span className='af-badge'>{tools.length} 个</span></>}>
        {tools.length === 0 ? (
          <div className='af-muted'>暂未同步到任何工具，点击下方「测试连接并同步工具」拉取远程工具列表。</div>
        ) : (
          <div style={{ display: 'grid', gap: '0.625rem' }}>
            {tools.map((tool) => (
              <details key={tool.name} className='af-pg-tool-card'>
                <summary>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.375rem', color: 'var(--foreground)' }}>
                    <Wrench size={14} aria-hidden='true' />
                    <span className='af-mono'>{tool.name}</span>
                  </span>
                  <span className='af-muted'>Schema</span>
                </summary>
                {tool.description && (
                  <div className='af-muted' style={{ marginTop: '0.375rem' }}>{tool.description}</div>
                )}
                <pre className='af-pg-code'>{JSON.stringify(tool.inputSchema ?? {}, null, 2)}</pre>
              </details>
            ))}
          </div>
        )}
      </FieldGroup>
    </DialogFrame>
  )
}
