import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router'
import { Bot, Moon, Sun } from 'lucide-react'
import { getPlaceholderOperator, setPlaceholderLogin } from '../utils/auth'
import { getCurrentTheme, toggleTheme, type ThemeMode } from '../utils/theme'

export function LoginPage() {
  const navigate = useNavigate()
  const [operator, setOperator] = useState(getPlaceholderOperator)
  const [theme, setTheme] = useState<ThemeMode>(getCurrentTheme)

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setPlaceholderLogin(operator)
    navigate('/providers', { replace: true })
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

        <div>
          <h1 style={{ margin: '0 0 0.25rem', fontSize: '1.125rem', fontWeight: 600 }}>
            多 Agent 控制面控制台
          </h1>
          <p className='af-muted' style={{ margin: 0 }}>
            一期企业内部免鉴权模式，点击登录即可直接进入后台管理模型厂商、具体模型与 Agent 配置。
          </p>
        </div>

        <form onSubmit={handleSubmit} style={{ display: 'grid', gap: '0.875rem' }}>
          <label style={{ display: 'grid', gap: '0.375rem' }}>
            <span>管理员标识（仅本地展示）</span>
            <input
              type='text'
              value={operator}
              onChange={(event) => setOperator(event.target.value)}
              placeholder='Admin'
              maxLength={32}
              autoFocus
            />
          </label>
          <button type='submit' className='su-primary' style={{ width: '100%' }}>
            登录进入管理后台
          </button>
        </form>
      </div>
    </div>
  )
}
