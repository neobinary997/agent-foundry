import { useCallback, useState } from 'react'
import { Select as BaseSelect } from '@base-ui/react/select'
import { Check, ChevronDown } from 'lucide-react'

type SelectProps = {
  options: readonly { value: string; label: string; disabled?: boolean }[]
  value: string
  onValueChange: (value: string) => void
  placeholder?: string
  disabled?: boolean
  required?: boolean
  'aria-label'?: string
}

export function Select({ options, value, onValueChange, placeholder, disabled, required, 'aria-label': label }: SelectProps) {
  // A modal dialog makes portals under document.body inert. Keep the menu in its top layer.
  const [container, setContainer] = useState<HTMLDialogElement>()
  const attach = useCallback((node: HTMLButtonElement | null) => {
    if (node) setContainer(node.closest('dialog') ?? undefined)
  }, [])
  const selected = options.find((item) => item.value === value)

  return (
    <BaseSelect.Root<string> value={selected?.value ?? null} items={options}
      disabled={disabled || !options.length} required={required} modal={false}
      onValueChange={(next) => { if (next !== null) onValueChange(next) }}>
      <BaseSelect.Trigger ref={attach} className='su-select' data-empty={!selected} aria-label={label} title={selected?.label}>
        <BaseSelect.Value>{selected?.label ?? placeholder ?? '请选择'}</BaseSelect.Value>
        <BaseSelect.Icon><ChevronDown size={15} aria-hidden='true' /></BaseSelect.Icon>
      </BaseSelect.Trigger>
      <BaseSelect.Portal container={container}>
        <BaseSelect.Positioner className='su-select-positioner' positionMethod='fixed'
          align='start' sideOffset={5} collisionPadding={8} alignItemWithTrigger={false}>
          <BaseSelect.Popup className='su-select-popup'>
            <BaseSelect.List className='su-select-list'>
              {options.map((item) => (
                <BaseSelect.Item key={item.value} value={item.value} disabled={item.disabled} className='su-select-item'>
                  <BaseSelect.ItemText>{item.label}</BaseSelect.ItemText>
                  <BaseSelect.ItemIndicator><Check size={15} aria-hidden='true' /></BaseSelect.ItemIndicator>
                </BaseSelect.Item>
              ))}
            </BaseSelect.List>
          </BaseSelect.Popup>
        </BaseSelect.Positioner>
      </BaseSelect.Portal>
    </BaseSelect.Root>
  )
}
