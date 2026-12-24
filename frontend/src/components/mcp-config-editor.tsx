import { useRef } from 'react'
import { Braces, FileUp } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import type { HeaderError, McpDraft } from '../utils/mcp-config'

const example = `{
  "mcpServers": {
    "maps": { "url": "https://example.com/mcp" }
  }
}`

type Props = {
  draft: McpDraft
  headerError?: HeaderError
  onChange: (text: string) => void
  onFileError: (message: string) => void
  onRestore: () => void
}

export function McpConfigEditor({ draft, headerError, onChange, onFileError, onRestore }: Props) {
  const fileInput = useRef<HTMLInputElement>(null)
  const error = draft.configError || (headerError ? `请检查第 ${headerError.index + 1} 项请求头，JSON 同步已暂停。` : '')
  const hint = draft.configJson ? '已与表单同步，仅保存下方表单中的字段。'
    : '可粘贴单个远程服务的 JSON，或直接填写下方表单。'

  async function importFile(input: HTMLInputElement) {
    const file = input.files?.[0]
    if (!file) return
    input.value = ''
    if (file.size > 1024 * 1024) return onFileError('请选择不超过 1 MB 的 JSON 文件。')
    let text: string
    try {
      text = await file.text()
    } catch {
      if (input.isConnected) onFileError('文件读取失败，请重试或直接粘贴 JSON。')
      return
    }
    if (!input.isConnected) return
    if (!text.trim()) return onFileError('文件为空，请重新选择。')
    onChange(text)
  }

  return (
    <section className='su-field-group mcp-config'>
      <div className='mcp-config-heading'>
        <h3><Braces size={16} aria-hidden='true' /><Label htmlFor='mcp-config'>JSON 配置</Label></h3>
        {draft.configError && (
          <Button variant='link' type='button' className='af-link-btn' onClick={onRestore}>用表单恢复</Button>
        )}
        <Input hidden type='file' accept='.json,application/json' ref={fileInput}
          onChange={(event) => void importFile(event.currentTarget)} />
        <Button variant='link' type='button' className='af-link-btn' onClick={() => fileInput.current?.click()}>
          <FileUp size={14} aria-hidden='true' />导入文件
        </Button>
      </div>
      <Textarea
        id='mcp-config'
        className='af-mono'
        rows={Math.max(5, draft.configJson.split('\n', 10).length)}
        autoComplete='off'
        autoCapitalize='off'
        spellCheck={false}
        placeholder={example}
        value={draft.configJson}
        onChange={(event) => onChange(event.target.value)}
        aria-invalid={Boolean(error)}
        aria-describedby='mcp-config-status'
      />
      <div id='mcp-config-status' role='status' className='mcp-config-status'>
        {error || hint}
      </div>
    </section>
  )
}
