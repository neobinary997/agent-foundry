import { useId, useState } from 'react'
import { NumberField } from '@base-ui/react/number-field'
import { Popover } from '@base-ui/react/popover'
import { CalendarDays, Clock3 } from 'lucide-react'
import { DayPicker } from 'react-day-picker'
import { zhCN } from 'react-day-picker/locale'
import './date-time-picker.css'

type DateTimeProps = { label: string; value: string; onChange: (value: string) => void }

const units = ['小时', '分钟', '秒']
const twoDigits = (n: number) => String(n).padStart(2, '0')
const timeOf = (date: Date) => [date.getHours(), date.getMinutes(), date.getSeconds()]

export function localDateTime(day: Date, time: (number | null)[]) {
  const [hour, minute, second] = time
  if (hour == null || minute == null || second == null) return ''
  const date = [String(day.getFullYear()).padStart(4, '0'), twoDigits(day.getMonth() + 1), twoDigits(day.getDate())]
  const value = date.join('-') + 'T' + [hour, minute, second].map(twoDigits).join(':')
  // 夏令时切换时，Date 会自动跳过不存在的本地时刻。避免悄悄改变筛选边界。
  const parsed = new Date(value)
  return parsed.getDate() === day.getDate() && timeOf(parsed).every((part, index) => part === time[index]) ? value : ''
}

function CalendarPanel({ label, value, onChange }: DateTimeProps) {
  const [day, setDay] = useState(() => value ? new Date(value) : new Date())
  const [time, setTime] = useState<(number | null)[]>(() => value ? timeOf(day) : [0, 0, 0])
  const next = localDateTime(day, time)

  return (
    <Popover.Popup className='su-calendar' aria-label={label} initialFocus={false}>
      <DayPicker mode='single' required locale={zhCN} navLayout='around' showOutsideDays fixedWeeks
        defaultMonth={day} selected={day} onSelect={setDay} autoFocus />
      <div className='su-calendar-time'>
        <Clock3 size={15} aria-hidden='true' />
        {units.map((unit, index) => (
          <NumberField.Root key={unit} min={0} max={index === 0 ? 23 : 59} smallStep={1}
            format={{ minimumIntegerDigits: 2, maximumFractionDigits: 0 }}
            value={time[index]} onValueChange={(n) => setTime((parts) => parts.map((part, i) => i === index ? n : part))}>
            <NumberField.Input inputMode='numeric' aria-label={unit} onFocus={(event) => event.target.select()} />
          </NumberField.Root>
        ))}
      </div>
      {!next && <p role='alert'>请填写有效的本地时间</p>}
      <div className='su-calendar-actions'>
        <Popover.Close className='af-link-btn' onClick={() => onChange('')}>清空</Popover.Close>
        <Popover.Close onClick={() => {
          const now = new Date()
          onChange(localDateTime(now, timeOf(now)))
        }}>此刻</Popover.Close>
        <Popover.Close className='su-primary' disabled={!next} onClick={() => onChange(next)}>确定</Popover.Close>
      </div>
    </Popover.Popup>
  )
}

export function DateTimePicker(props: DateTimeProps) {
  const id = useId()
  return (
    <div className='su-date-time'>
      <label htmlFor={id}>{props.label}</label>
      <Popover.Root>
        <Popover.Trigger id={id} aria-describedby={id + '-value'} data-empty={!props.value}>
          <CalendarDays size={15} aria-hidden='true' />
          <span id={id + '-value'}>{props.value ? props.value.replace('T', ' ') : '选择日期和时间'}</span>
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Positioner className='su-calendar-positioner' align='start' sideOffset={6} collisionPadding={8}>
            <CalendarPanel {...props} />
          </Popover.Positioner>
        </Popover.Portal>
      </Popover.Root>
    </div>
  )
}
