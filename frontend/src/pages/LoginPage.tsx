import { useState, type FormEvent } from 'react'
import { Bot, Eye, EyeOff, Moon, Sun } from 'lucide-react'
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
      <div className='af-login-card'>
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
          <button
            type='button'
            className='af-btn-sm'
            aria-label={theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'}
            title={theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'}
            onClick={handleToggleTheme}
          >
            {theme === 'dark' ? (
              <Sun size={15} aria-hidden='true' />
            ) : (
              <Moon size={15} aria-hidden='true' />
            )}
          </button>
        </div>

        <h1 style={{ fontSize: '1.125rem', fontWeight: 600 }}>登录控制台</h1>

        <form onSubmit={handleSubmit} style={{ display: 'grid', gap: '0.875rem' }}>
          <label style={{ display: 'grid', gap: '0.375rem' }}>
            <span>账号</span>
            <input type='text' value={username} onChange={(event) => setUsername(event.target.value)}
              autoComplete='username' required autoFocus />
          </label>
          <div style={{ display: 'grid', gap: '0.375rem' }}>
            <label htmlFor='login-password'>密码</label>
            <span style={{ display: 'flex', gap: '0.375rem' }}>
              <input id='login-password' type={visible ? 'text' : 'password'} value={password}
                onChange={(event) => setPassword(event.target.value)} autoComplete='current-password' required
                style={{ flex: 1, minWidth: 0 }} />
              <button type='button' className='af-btn-sm' aria-label={visible ? '隐藏密码' : '显示密码'}
                onClick={() => setVisible(!visible)}>
                {visible ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </span>
          </div>
          {error && <p role='alert'>{error}</p>}
          <button type='submit' className='su-primary' disabled={busy} style={{ width: '100%' }}>
            {busy ? '登录中…' : '登录'}
          </button>
        </form>
      </div>
    </div>
  )
}
