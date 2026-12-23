import { useCallback, useEffect, useRef, useState } from 'react'
import { DrawerFrame, FieldGroup } from './saas-ui/form-drawer'
import { listModels } from '../api/models'
import { useCollection } from '../hooks/use-collection'
import { testProviderConnectivity, type ProviderTestResult, type ProviderView } from '../api/providers'

export function ProviderTestDrawer({ provider, onClose }: { provider: ProviderView; onClose: () => void }) {
  const { rows: models, loading, error: loadError, reload } = useCollection(useCallback(
    (signal: AbortSignal) => listModels({ providerId: String(provider.id) }, signal),
    [provider.id],
  ))
  const [selection, setSelection] = useState('')
  const modelId = selection || String(models[0]?.id ?? '')
  const [customCode, setCustomCode] = useState('')
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState<ProviderTestResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const testController = useRef<AbortController | null>(null)

  useEffect(() => () => {
    testController.current?.abort()
    testController.current = null
  }, [provider.id])

  function clearResult() {
    setResult(null)
    setError(null)
  }

  async function runTest() {
    if (testController.current) return
    clearResult()
    const code = customCode.trim()
    if (!code && !modelId) {
      setError('请先选择一个已挂载模型，或输入测试用的 modelCode')
      return
    }
    const controller = new AbortController()
    testController.current = controller
    setTesting(true)
    try {
      const data = await testProviderConnectivity(provider.id, code ? { modelCode: code } : { modelId: Number(modelId) }, controller.signal)
      if (!controller.signal.aborted) setResult(data)
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '连通性测试请求失败')
    } finally {
      if (testController.current === controller) {
        testController.current = null
        setTesting(false)
      }
    }
  }

  return (
    <DrawerFrame
      open
      title={`连通性测试 · ${provider.name}`}
      description={<span>{provider.protocol} · <span className='af-mono'>{provider.baseUrl}</span></span>}
      saving={testing}
      saveDisabled={!customCode.trim() && (loading || !modelId)}
      labels={{ cancel: '关闭', save: '发起测试', saving: '测试中...' }}
      error={error}
      onClose={onClose}
      onSave={() => void runTest()}
    >
      <FieldGroup title='测试模型'>
        <label>
          <span>已配置模型</span>
          <select disabled={loading || models.length === 0 || !!customCode.trim()} value={modelId} onChange={(event) => {
            setSelection(event.target.value)
            clearResult()
          }}>
            {loading ? <option value=''>正在加载模型...</option> : models.length === 0 ? (
              <option value=''>暂无可选模型</option>
            ) : models.map((model) => (
              <option key={model.id} value={String(model.id)}>{model.displayName} ({model.modelCode})</option>
            ))}
          </select>
        </label>
        {loadError && (
          <div role='alert' className='af-alert-box'>
            <span>{loadError}</span>
            <button type='button' onClick={reload}>重试</button>
          </div>
        )}
        <label>
          <span>手动指定 modelCode（优先使用）</span>
          <input type='text' value={customCode} placeholder='例如 gpt-4.1-mini' onChange={(event) => {
            setCustomCode(event.target.value)
            clearResult()
          }} />
          <small>发送极简流式请求（max_tokens=16），验证地址、密钥与首字延迟。</small>
        </label>
      </FieldGroup>
      {result && (
        <FieldGroup title='测试结果'>
          <div className='af-test-result' role='status'>
            <div>
              <span className={`af-badge ${result.success ? 'af-badge-success' : 'af-badge-danger'}`}>
                <span className='af-dot' aria-hidden='true' />{result.success ? '连通成功' : '连通失败'}
              </span>{' '}
              <span className='af-mono'>{result.modelCode}</span>
            </div>
            <div className='af-test-metrics'>
              <div className='af-test-metric'><span>首字延迟 (TTFT)</span><strong>{result.ttftMs != null ? `${result.ttftMs} ms` : '—'}</strong></div>
              <div className='af-test-metric'><span>总耗时</span><strong>{result.latencyMs} ms</strong></div>
              <div className='af-test-metric'><span>Token 用量</span><strong>{result.promptTokens != null ? `${result.promptTokens} / ${result.completionTokens ?? 0}` : '—'}</strong></div>
            </div>
            {result.success ? (
              <div><div className='af-field-hint'>模型返回摘要</div><div className='af-mono'>{result.replyPreview}</div></div>
            ) : <div className='af-field-error'>错误信息：{result.errorMessage}</div>}
          </div>
        </FieldGroup>
      )}
    </DrawerFrame>
  )
}
