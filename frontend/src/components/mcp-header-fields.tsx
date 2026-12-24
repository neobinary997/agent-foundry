import { useRef } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Hint } from '@/components/saas-ui/hint'
import { isSavedHeader, type HeaderError, type HeaderRow } from '../utils/mcp-config'

type Props = {
  rows: HeaderRow[]
  error?: HeaderError
  disabled: boolean
  onChange: (rows: HeaderRow[]) => void
}

export function McpHeaderFields({ rows, error, disabled, onChange }: Props) {
  const addButton = useRef<HTMLButtonElement>(null)

  function update(row: HeaderRow) {
    onChange(rows.map(item => item.id === row.id ? row : item))
  }

  function add() {
    const id = (rows.at(-1)?.id ?? -1) + 1
    onChange([...rows, { id, key: '', value: '' }])
  }

  function remove(id: number) {
    onChange(rows.filter(row => row.id !== id))
    addButton.current?.focus()
  }

  return (
    <fieldset className='mcp-headers' disabled={disabled} aria-label='请求头'>
      {rows.length > 0 && (
        <div className='mcp-header-row' aria-hidden='true'>
          <span>名称 (Key)</span>
          <span>值 (Value)</span>
        </div>
      )}
      {rows.map((row, index) => {
        const issue = error?.index === index ? error : undefined
        const label = `第 ${index + 1} 项请求头`
        return (
          <div className='mcp-header-row' key={row.id}>
            <Input
              aria-label={label + '名称'}
              aria-invalid={issue?.field === 'key'}
              aria-describedby={issue?.field === 'key' ? 'mcp-header-error' : undefined}
              autoFocus={!row.key && !row.value}
              autoComplete='off'
              autoCapitalize='off'
              spellCheck={false}
              placeholder='Authorization'
              value={row.key}
              onChange={event => update({ ...row, key: event.target.value })}
            />
            <Input
              type='password'
              aria-label={label + '值'}
              aria-invalid={issue?.field === 'value'}
              aria-describedby={issue?.field === 'value' ? 'mcp-header-error' : undefined}
              autoComplete='new-password'
              placeholder={isSavedHeader(row) ? '••••••••' : '请输入值'}
              value={row.value}
              onChange={event => update({ ...row, value: event.target.value })}
            />
            <Hint text='删除请求头'>
              <Button variant='ghost' size='icon' type='button' aria-label={'删除' + label} onClick={() => remove(row.id)}>
                <Trash2 size={15} aria-hidden='true' />
              </Button>
            </Hint>
            {issue && <Alert id='mcp-header-error' className='col-span-full' variant='destructive'>{issue.message}</Alert>}
          </div>
        )
      })}
      <Button variant='link' type='button' ref={addButton} className='af-link-btn' onClick={add}>
        <Plus size={15} aria-hidden='true' />添加请求头
      </Button>
    </fieldset>
  )
}
