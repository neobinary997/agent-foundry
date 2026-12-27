import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Spinner } from '@/components/ui/spinner'
import { Select } from './saas-ui/select'
import { DialogFrame, FieldGroup } from './saas-ui/form-dialog'
import { cancelOperation, createOperationId } from '../api/client'
import { listModels, modelTypes, type ModelType } from '../api/models'
import { useCollection } from '../hooks/use-collection'
import { testProviderConnectivity, type ProviderTestResult, type ProviderView } from '../api/providers'

type ActiveTest = {
  controller: AbortController
  operationId: string
}

export function ProviderTestDialog({ provider, onClose }: { provider: ProviderView; onClose: () => void }) {
  const { rows: models, loading, error: loadError, reload } = useCollection(
    useCallback((signal: AbortSignal) => listModels({ providerId: String(provider.id) }, signal), [provider.id]),
  )
  const [selection, setSelection] = useState('')
  const modelId = selection || String(models[0]?.id ?? '')
  const [customCode, setCustomCode] = useState('')
  const [customType, setCustomType] = useState<ModelType>('CHAT')
  const type = customCode.trim() ? customType : models.find((m) => String(m.id) === modelId)?.modelType
  const [testing, setTesting] = useState(false)
  const [cancelledNotice, setCancelledNotice] = useState(false)
  const [result, setResult] = useState<ProviderTestResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const activeTestRef = useRef<ActiveTest | null>(null)

  const cancelActiveTest = useCallback((showNotice: boolean) => {
    const active = activeTestRef.current
    if (!active) return
    activeTestRef.current = null
    setTesting(false)
    active.controller.abort()
    void cancelOperation(active.operationId)
    if (showNotice) setCancelledNotice(true)
  }, [])

  useEffect(
    () => () => {
      const active = activeTestRef.current
      if (!active) return
      activeTestRef.current = null
      active.controller.abort()
      void cancelOperation(active.operationId)
    },
    [provider.id],
  )

  function clearResult() {
    setResult(null)
    setError(null)
    setCancelledNotice(false)
  }

  function handleClose() {
    cancelActiveTest(false)
    onClose()
  }

  async function runTest() {
    if (activeTestRef.current) return
    clearResult()
    const code = customCode.trim()
    if (!code && !modelId) {
      setError('请先选择一个已挂载模型，或输入测试用的 modelCode')
      return
    }
    const controller = new AbortController()
    const operationId = createOperationId()
    const current: ActiveTest = { controller, operationId }
    activeTestRef.current = current
    setTesting(true)
    try {
      const data = await testProviderConnectivity(
        provider.id,
        code ? { modelCode: code, modelType: customType } : { modelId: Number(modelId) },
        controller.signal,
        operationId,
      )
      if (!controller.signal.aborted && activeTestRef.current === current) setResult(data)
    } catch (cause) {
      if (!controller.signal.aborted && activeTestRef.current === current) {
        setError(cause instanceof Error ? cause.message : '连通性测试请求失败')
      }
    } finally {
      if (activeTestRef.current === current) {
        activeTestRef.current = null
        setTesting(false)
      }
    }
  }

  return (
    <DialogFrame
      size='small'
      open
      title={`连通性测试 · ${provider.name}`}
      description={
        <span>
          {provider.protocol} · <span className='af-mono'>{provider.baseUrl}</span>
        </span>
      }
      saving={testing}
      allowCloseWhileBusy
      onCancelOperation={() => cancelActiveTest(true)}
      cancelOperationLabel='取消测试'
      saveDisabled={!customCode.trim() && (loading || !modelId)}
      labels={{ cancel: '关闭', save: '发起测试', saving: '测试中…' }}
      error={error}
      onClose={handleClose}
      onSave={() => void runTest()}
    >
      <FieldGroup title='测试模型'>
        <Label>
          <span>已配置模型</span>
          <Select
            disabled={loading || models.length === 0 || !!customCode.trim()}
            value={modelId}
            placeholder={loading ? '正在加载模型…' : '暂无可选模型'}
            onValueChange={(value) => {
              setSelection(value)
              clearResult()
            }}
            options={models.map((model) => ({
              value: String(model.id),
              label:
                model.displayName +
                ' · ' +
                (model.modelType === 'EMBEDDING' ? '向量化' : '对话') +
                ' (' +
                model.modelCode +
                ')',
            }))}
          />
        </Label>
        {loadError && (
          <Alert variant='destructive' className='af-alert-box'>
            <span>{loadError}</span>
            <Button variant='outline' size='sm' type='button' onClick={reload}>
              重试
            </Button>
          </Alert>
        )}
        <Label>
          <span>手动指定 modelCode（优先使用）</span>
          <Input
            type='text'
            value={customCode}
            placeholder='例如 gpt-4.1-mini'
            onChange={(event) => {
              setCustomCode(event.target.value)
              clearResult()
            }}
          />
        </Label>
        {!!customCode.trim() && provider.protocol === 'OPENAI' && (
          <Label>
            <span>手动测试的模型类型</span>
            <Select
              value={customType}
              options={modelTypes}
              onValueChange={(value) => {
                setCustomType(value as ModelType)
                clearResult()
              }}
            />
          </Label>
        )}
        <small className='af-muted'>
          {type === 'EMBEDDING' ? '发送简短文本，验证向量维度与响应耗时。' : '发送简短流式请求，验证地址、密钥与首字延迟。'}
        </small>
      </FieldGroup>

      {testing && (
        <div
          role='status'
          className='flex items-center gap-2.5 rounded-lg border border-border bg-(--surface-subtle) px-3 py-2.5 text-xs text-muted-foreground'
        >
          <Spinner className='size-3.5 text-(--brand)' aria-hidden='true' />
          <span>正在测试上游连通性，你可以随时点击「取消测试」或直接关闭弹窗，后台请求会同步中止。</span>
        </div>
      )}

      {!testing && cancelledNotice && (
        <div
          role='status'
          className='rounded-lg border border-border bg-(--surface-subtle) px-3 py-2 text-xs text-muted-foreground'
        >
          已取消本次连通性测试并通知服务端释放连接。
        </div>
      )}

      {result && (
        <FieldGroup title='测试结果'>
          <Card className='af-test-result' role='status'>
            <div className='flex flex-wrap items-center gap-2'>
              <Badge variant='secondary' className={`af-badge ${result.success ? 'af-badge-success' : 'af-badge-danger'}`}>
                <span className='af-dot' aria-hidden='true' />
                {result.success ? '连通成功' : '连通失败'}
              </Badge>
              <span className='af-mono text-xs'>{result.modelCode}</span>
            </div>
            <div className='af-test-metrics'>
              {result.modelType === 'EMBEDDING' ? (
                <Card className='af-test-metric'>
                  <span>实际向量维度</span>
                  <strong>{result.embeddingDimension ?? '—'}</strong>
                </Card>
              ) : (
                <Card className='af-test-metric'>
                  <span>首字延迟 (TTFT)</span>
                  <strong>{result.ttftMs != null ? `${result.ttftMs} ms` : '—'}</strong>
                </Card>
              )}
              <Card className='af-test-metric'>
                <span>总耗时</span>
                <strong>{result.latencyMs} ms</strong>
              </Card>
              <Card className='af-test-metric'>
                <span>Token 用量</span>
                <strong>
                  {result.modelType === 'EMBEDDING'
                    ? result.promptTokens ?? '—'
                    : result.promptTokens != null
                      ? `${result.promptTokens} / ${result.completionTokens ?? 0}`
                      : '—'}
                </strong>
              </Card>
            </div>
            {result.success
              ? result.replyPreview && (
                  <div>
                    <div className='af-field-hint'>模型返回摘要</div>
                    <div className='af-mono'>{result.replyPreview}</div>
                  </div>
                )
              : <div className='af-field-error'>错误信息：{result.errorMessage}</div>}
          </Card>
        </FieldGroup>
      )}
    </DialogFrame>
  )
}
