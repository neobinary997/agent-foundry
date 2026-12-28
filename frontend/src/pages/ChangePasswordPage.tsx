import { useState, type CSSProperties, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { KeyRound } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { changePassword, logout } from '../api/auth'
import { useAuth } from '../hooks/use-auth'
import { safeReturnPath } from '../utils/auth'
import { minimumPasswordLength, passwordError } from '../utils/password'

export function ChangePasswordPage() {
  const { user } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function handleLogout() {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await logout()
      navigate('/login', { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : '退出失败')
    } finally {
      setBusy(false)
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    const message = passwordError(next)
    if (message) {
      setError(message)
      return
    }
    if (next !== confirm || next === current) {
      setError(next !== confirm ? '两次输入的新密码不一致' : '新密码须与原密码不同')
      return
    }
    setBusy(true)
    setError(null)
    try {
      await changePassword(current, next)
      setCurrent('')
      setNext('')
      setConfirm('')
      navigate('/login', { replace: true, state: { returnTo: safeReturnPath(location.state?.returnTo) } })
    } catch (err) {
      setError(err instanceof Error ? err.message : '修改密码失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className='af-login-page'>
      <Card className='af-login-card saas-ui-enter'>
        <div className='flex items-start gap-3'>
          <span
            className='af-icon-badge size-8 rounded-(--radius-control)'
            style={{ '--badge-tone': 'var(--tone-indigo)' } as CSSProperties}
          >
            <KeyRound size={16} aria-hidden='true' />
          </span>
          <div>
            <h1 className='text-lg font-semibold tracking-tight text-foreground'>
              {user?.mustChangePassword ? '请先修改密码' : '修改密码'}
            </h1>
            <p className='mt-0.5 text-xs text-muted-foreground'>
              新密码至少 {minimumPasswordLength} 个字符，修改成功后需要重新登录。
            </p>
          </div>
        </div>

        <form onSubmit={submit} className='grid gap-3.5'>
          {(
            [
              ['原密码', current, setCurrent, 'current-password'],
              ['新密码', next, setNext, 'new-password'],
              ['确认新密码', confirm, setConfirm, 'new-password'],
            ] as const
          ).map(([label, value, setter, autoComplete]) => (
            <Label key={label} className='grid gap-1.5 text-xs font-medium'>
              <span>{label}</span>
              <Input
                type='password'
                value={value}
                onChange={(event) => setter(event.target.value)}
                autoComplete={autoComplete}
                required
                className='h-9'
              />
            </Label>
          ))}
          {error && (
            <Alert variant='destructive' className='af-alert-box'>
              {error}
            </Alert>
          )}
          <div className='mt-1 grid gap-2'>
            <Button type='submit' disabled={busy} className='h-9 w-full font-medium'>
              {busy ? '正在提交…' : '修改密码并重新登录'}
            </Button>
            {user?.mustChangePassword ? (
              <Button variant='outline' type='button' disabled={busy} className='h-9 w-full' onClick={() => void handleLogout()}>
                退出登录
              </Button>
            ) : (
              <Button
                variant='outline'
                type='button'
                className='h-9 w-full'
                onClick={() => navigate(safeReturnPath(location.state?.returnTo), { replace: true })}
              >
                取消
              </Button>
            )}
          </div>
        </form>
      </Card>
    </div>
  )
}
