import { useState, type FormEvent } from 'react'
import { Bot, Eye, EyeOff, Moon, Sun } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Hint } from '@/components/saas-ui/hint'
import { login } from '../api/auth'
import { ApiError } from '../api/client'
import { getCurrentTheme, toggleTheme, type ThemeMode } from '../utils/theme'

export function LoginPage() {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [theme, setTheme] = useState<ThemeMode>(getCurrentTheme)

  const themeLabel = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await login(username.trim(), password)
      setPassword('')
    } catch (err) {
      setError(err instanceof ApiError && err.code === 'INVALID_CREDENTIALS'
        ? '账号或密码错误'
        : err instanceof ApiError && err.code === 'CSRF_INVALID'
          ? '认证令牌已刷新，请重新登录'
          : err instanceof Error ? err.message : '登录失败')
    } finally {
      setBusy(false)
    }
  }

  function handleToggleTheme() {
    setTheme(toggleTheme())
  }

  return (
    <div className='af-login-page'>
      <Card className='af-login-card'>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '0.5rem',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <Bot size={20} aria-hidden='true' />
            <strong style={{ fontSize: '1.0625rem', letterSpacing: '-0.02em' }}>
              AgentFoundry
            </strong>
          </div>
          <Hint text={themeLabel}>
            <Button variant='ghost' size='icon'
              type='button'
              aria-label={themeLabel}
              onClick={handleToggleTheme}
            >
              {theme === 'dark' ? (
                <Sun size={15} aria-hidden='true' />
              ) : (
                <Moon size={15} aria-hidden='true' />
              )}
            </Button>
          </Hint>
        </div>

        <h1 style={{ fontSize: '1.125rem', fontWeight: 600 }}>登录控制台</h1>

        <form onSubmit={handleSubmit} style={{ display: 'grid', gap: '0.875rem' }}>
          <Label style={{ display: 'grid', gap: '0.375rem' }}>
            <span>账号</span>
            <Input type='text' value={username} onChange={(event) => setUsername(event.target.value)}
              autoComplete='username' required autoFocus />
          </Label>
          <div style={{ display: 'grid', gap: '0.375rem' }}>
            <Label htmlFor='login-password'>密码</Label>
            <span style={{ display: 'flex', gap: '0.375rem' }}>
              <Input id='login-password' type={visible ? 'text' : 'password'} value={password}
                onChange={(event) => setPassword(event.target.value)} autoComplete='current-password' required
                style={{ flex: 1, minWidth: 0 }} />
              <Button variant='ghost' size='icon' type='button' aria-label={visible ? '隐藏密码' : '显示密码'}
                onClick={() => setVisible(!visible)}>
                {visible ? <EyeOff size={16} /> : <Eye size={16} />}
              </Button>
            </span>
          </div>
          {error && <Alert variant='destructive'>{error}</Alert>}
          <Button type='submit' disabled={busy} style={{ width: '100%' }}>
            {busy ? '登录中…' : '登录'}
          </Button>
        </form>
      </Card>
    </div>
  )
}
