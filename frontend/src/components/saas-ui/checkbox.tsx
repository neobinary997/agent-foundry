import { Check } from 'lucide-react'

export function Checkbox({ checked, onChange }: { checked: boolean; onChange: () => void }) {
  return (
    <span className='su-checkbox'>
      <input type='checkbox' checked={checked} onChange={onChange} />
      <Check size={13} strokeWidth={3} aria-hidden='true' />
    </span>
  )
}
