import {
  Select as SelectRoot, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select'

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
  // 空字符串也是有效选项（如“暂不绑定”），只有找不到对应选项才展示占位提示。
  const selected = options.find((item) => item.value === value)
  return (
    <SelectRoot<string> value={selected?.value ?? null} items={options}
      disabled={disabled || !options.length} required={required} modal={false}
      onValueChange={(next) => { if (next !== null) onValueChange(next) }}>
      <SelectTrigger className='su-select min-w-0 max-w-full font-normal text-foreground'
        aria-label={label}>
        <SelectValue className={selected ? 'text-foreground' : undefined}>
          {selected?.label ?? placeholder ?? '请选择'}
        </SelectValue>
      </SelectTrigger>
      <SelectContent align='start' alignItemWithTrigger={false}
        className='w-max min-w-(--anchor-width) max-w-[min(var(--available-width),max(24rem,var(--anchor-width)))]'>
        <SelectGroup>
          {options.map((item) => (
            <SelectItem key={item.value} value={item.value} disabled={item.disabled}
              className='min-h-(--su-control) [&>span]:whitespace-normal [&>span]:wrap-anywhere'>
              {item.label}
            </SelectItem>
          ))}
        </SelectGroup>
      </SelectContent>
    </SelectRoot>
  )
}
