import { useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { changePassword, logout } from '../api/auth'
import { useAuth } from '../hooks/use-auth'
import { safeReturnPath } from '../utils/auth'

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
    if (!next.trim() || [...next].length < 15 || new TextEncoder().encode(next).length > 72) {
      setError('新密码至少 15 个字符，不能全为空白，UTF-8 编码不超过 72 字节')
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
      <div className='af-login-card'>
        <h1 style={{ fontSize: '1.125rem', fontWeight: 600 }}>{user?.mustChangePassword ? '请先修改密码' : '修改密码'}</h1>
        <p className='af-muted'>新密码至少 15 个字符，不能全为空白，UTF-8 编码不超过 72 字节。修改成功后需要重新登录。</p>
        <form onSubmit={submit} style={{ display: 'grid', gap: '0.875rem' }}>
          {([
            ['原密码', current, setCurrent, 'current-password'],
            ['新密码', next, setNext, 'new-password'],
            ['确认新密码', confirm, setConfirm, 'new-password'],
          ] as const).map(([label, value, setter, autoComplete]) => (
            <label key={label} style={{ display: 'grid', gap: '0.375rem' }}>
              <span>{label}</span>
              <input type='password' value={value} onChange={(event) => setter(event.target.value)}
                autoComplete={autoComplete} required />
            </label>
          ))}
          {error && <p role='alert'>{error}</p>}
          <button type='submit' className='su-primary' disabled={busy}>{busy ? '提交中…' : '修改密码并重新登录'}</button>
          {user?.mustChangePassword
            ? <button type='button' disabled={busy} onClick={() => void handleLogout()}>退出登录</button>
            : <button type='button' onClick={() => navigate(safeReturnPath(location.state?.returnTo), { replace: true })}>取消</button>}
        </form>
      </div>
    </div>
  )
}
