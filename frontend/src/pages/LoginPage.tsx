import { useState, type FormEvent } from 'react'
import { Eye, EyeOff, Moon, ShieldCheck, Sun } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Hint } from '@/components/saas-ui/hint'
import { BrandMark } from '../components/brand-mark'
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
      setError(
        err instanceof ApiError && err.code === 'INVALID_CREDENTIALS'
          ? '账号或密码错误'
          : err instanceof ApiError && err.code === 'CSRF_INVALID'
            ? '认证令牌已刷新，请重新登录'
            : err instanceof Error
              ? err.message
              : '登录失败',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className='af-login-page'>
      <div className='fixed top-4 right-4 z-10'>
        <Hint text={themeLabel}>
          <Button
            variant='outline'
            size='icon'
            type='button'
            aria-label={themeLabel}
            onClick={() => setTheme(toggleTheme())}
          >
            {theme === 'dark' ? <Sun className='size-4' aria-hidden='true' /> : <Moon className='size-4' aria-hidden='true' />}
          </Button>
        </Hint>
      </div>

      <Card className='af-login-card saas-ui-enter'>
        <div className='flex flex-col gap-3'>
          <div className='flex items-center gap-2.5'>
            <span className='su-brand-mark size-8 rounded-(--radius-control) border border-border bg-(--surface-subtle)'>
              <BrandMark size={19} />
            </span>
            <div className='flex flex-col'>
              <strong className='text-[0.95rem] font-semibold tracking-tight text-foreground'>AgentFoundry</strong>
              <span className='text-[0.72rem] text-muted-foreground'>AI Agent 编排与运行控制台</span>
            </div>
          </div>
          <div className='pt-1'>
            <h1 className='text-lg font-semibold tracking-tight text-foreground'>登录控制台</h1>
            <p className='mt-0.5 text-xs text-muted-foreground'>使用管理员账号登录以管理模型、知识库与智能体。</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className='grid gap-4'>
          <Label className='grid gap-1.5 text-xs font-medium'>
            <span>账号</span>
            <Input
              type='text'
              value={username}
              placeholder='输入管理员账号'
              onChange={(event) => setUsername(event.target.value)}
              autoComplete='username'
              required
              autoFocus
              className='h-9'
            />
          </Label>
          <div className='grid gap-1.5'>
            <Label htmlFor='login-password' className='text-xs font-medium'>
              密码
            </Label>
            <div className='relative flex items-center'>
              <Input
                id='login-password'
                type={visible ? 'text' : 'password'}
                value={password}
                placeholder='输入密码'
                onChange={(event) => setPassword(event.target.value)}
                autoComplete='current-password'
                required
                className='h-9 pr-9'
              />
              <Button
                variant='ghost'
                size='icon-sm'
                type='button'
                aria-label={visible ? '隐藏密码' : '显示密码'}
                onClick={() => setVisible(!visible)}
                className='absolute right-1 text-muted-foreground hover:text-foreground'
              >
                {visible ? <EyeOff className='size-4' /> : <Eye className='size-4' />}
              </Button>
            </div>
          </div>
          {error && (
            <Alert variant='destructive' className='af-alert-box'>
              {error}
            </Alert>
          )}
          <Button type='submit' disabled={busy} className='h-9 w-full font-medium'>
            {busy ? '正在验证登录…' : '登录'}
          </Button>
        </form>

        <div className='flex items-center justify-center gap-1.5 border-t border-border pt-3 text-[0.72rem] text-muted-foreground'>
          <ShieldCheck className='size-3.5' aria-hidden='true' />
          <span>服务端会话隔离与凭据加密保护</span>
        </div>
      </Card>
    </div>
  )
}
