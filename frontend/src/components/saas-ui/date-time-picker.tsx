import { useId, useState } from 'react'
import { CalendarDays, Clock3 } from 'lucide-react'
import { zhCN } from 'react-day-picker/locale'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Calendar } from '@/components/ui/calendar'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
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

function CalendarPanel({ value, onChange }: Omit<DateTimeProps, 'label'>) {
  const [day, setDay] = useState(() => value ? new Date(value) : new Date())
  const [time, setTime] = useState(() => (value ? timeOf(day) : [0, 0, 0]).map(twoDigits))
  const next = localDateTime(day, time.map((part) => /^\d{1,2}$/.test(part) ? Number(part) : null))

  return (
    <>
      <Calendar mode='single' required locale={zhCN} fixedWeeks className='p-0'
        defaultMonth={day} selected={day} onSelect={setDay} autoFocus />
      <div className='su-calendar-time'>
        <Clock3 size={15} aria-hidden='true' />
        {units.map((unit, index) => (
          <div key={unit}>
            <Input type='number' min={0} max={index === 0 ? 23 : 59} inputMode='numeric' aria-label={unit}
              className='px-0 text-center text-foreground' value={time[index]}
              onFocus={(event) => event.target.select()}
              onChange={(event) => {
                const part = event.target.value
                setTime((parts) => parts.map((current, i) => i === index ? part : current))
              }} />
          </div>
        ))}
      </div>
      {!next && <Alert variant='destructive'>请填写有效的本地时间</Alert>}
      <div className='flex items-center gap-2'>
        <Button type='button' variant='link' className='mr-auto' onClick={() => onChange('')}>清空</Button>
        <Button type='button' variant='outline' onClick={() => {
          const now = new Date()
          onChange(localDateTime(now, timeOf(now)))
        }}>此刻</Button>
        <Button type='button' disabled={!next} onClick={() => onChange(next)}>确定</Button>
      </div>
    </>
  )
}

export function DateTimePicker({ label, value, onChange }: DateTimeProps) {
  const id = useId()
  const [open, setOpen] = useState(false)
  return (
    <div className='su-date-time grid min-w-0 gap-1'>
      <Label htmlFor={id}>{label}</Label>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger id={id} aria-describedby={id + '-value'} data-empty={!value}
          render={<Button type='button' variant='outline'
            className='justify-start font-normal tabular-nums data-[empty=true]:text-muted-foreground' />}>
          <CalendarDays size={15} aria-hidden='true' />
          <span id={id + '-value'}>{value ? value.replace('T', ' ') : '选择日期和时间'}</span>
        </PopoverTrigger>
        <PopoverContent className='su-calendar' align='start' aria-label={label} initialFocus={false}>
          <CalendarPanel value={value} onChange={(next) => { onChange(next); setOpen(false) }} />
        </PopoverContent>
      </Popover>
    </div>
  )
}
