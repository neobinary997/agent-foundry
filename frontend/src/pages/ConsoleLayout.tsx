import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router'
import { BookOpen, Bot, ChevronDown, Cpu, History, LogOut, MessagesSquare, MessageSquareCode, Moon, KeyRound, ScrollText, Sun, Users, Wrench } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel,
  DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Separator } from '@/components/ui/separator'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { AppShell } from '../components/saas-ui/app-shell'
import { logout } from '../api/auth'
import { useAuth } from '../hooks/use-auth'
import { getCurrentTheme, toggleTheme, type ThemeMode } from '../utils/theme'

const CONFIG_NAV_ITEMS = [
  { to: '/providers', label: '模型管理', icon: Cpu },
  { to: '/knowledge-bases', label: '知识库', icon: BookOpen },
  { to: '/mcp-servers', label: 'MCP 工具', icon: Wrench },
  { to: '/agents', label: 'Agent 管理', icon: Bot },
  { to: '/channels', label: '渠道管理', icon: MessagesSquare },
] as const

const RUNTIME_NAV_ITEMS = [
  { to: '/playground', label: 'Playground', icon: MessageSquareCode },
  { to: '/runs', label: '运行记录', icon: History },
] as const

const ADMIN_NAV_ITEMS = [
  { to: '/users', label: '用户管理', icon: Users },
  { to: '/login-logs', label: '登录日志', icon: ScrollText },
] as const

export function ConsoleLayout() {
  const navigate = useNavigate()
  const [theme, setTheme] = useState<ThemeMode>(getCurrentTheme)
  const { user } = useAuth()
  const operator = user?.displayName || user?.username || ''
  const [accountError, setAccountError] = useState<string | null>(null)
  const [loggingOut, setLoggingOut] = useState(false)
  const themeLabel = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'

  async function handleLogout() {
    if (loggingOut) return
    setLoggingOut(true)
    setAccountError(null)
    try {
      await logout()
      navigate('/login', { replace: true })
    } catch (error) {
      setAccountError(error instanceof Error ? error.message : '退出失败')
    } finally {
      setLoggingOut(false)
    }
  }

  return (
    <AppShell
      brand={<><span className='su-brand-mark'><Bot size={17} aria-hidden='true' /></span><span>AgentFoundry</span></>}
      labels={{ menu: '主导航', close: '关闭导航', skip: '跳到正文', collapse: '收起侧栏', expand: '展开侧栏' }}
      tools={
        <>
          <Tooltip>
            <TooltipTrigger render={<Button variant='ghost' size='icon' />} aria-label={themeLabel} onClick={() => setTheme(toggleTheme())}>
              {theme === 'dark' ? <Sun aria-hidden='true' /> : <Moon aria-hidden='true' />}
            </TooltipTrigger>
            <TooltipContent>{themeLabel}</TooltipContent>
          </Tooltip>
          <Separator orientation='vertical' className='my-2' />
          <DropdownMenu>
            <DropdownMenuTrigger render={<Button variant='ghost' className='su-account-trigger' />} aria-label={operator + '，账户菜单'}>
              <Avatar className='size-7' aria-hidden='true'>
                <AvatarFallback className='su-avatar'>{operator.slice(0, 1).toUpperCase()}</AvatarFallback>
              </Avatar>
              <span className='su-account-name'>{operator}</span>
              <ChevronDown aria-hidden='true' />
            </DropdownMenuTrigger>
            <DropdownMenuContent align='end' className='w-48'>
              <DropdownMenuGroup>
                <DropdownMenuLabel className='wrap-anywhere'>{user?.username} · {user?.role === 'SUPER_ADMIN' ? '超级管理员' : '管理员'}</DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem onClick={() => navigate('/change-password', { state: { returnTo: window.location.pathname + window.location.search + window.location.hash } })}>
                  <KeyRound aria-hidden='true' />修改密码
                </DropdownMenuItem>
                <DropdownMenuItem disabled={loggingOut} onClick={() => void handleLogout()}>
                  <LogOut aria-hidden='true' />退出
                </DropdownMenuItem>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>
          {accountError && <Alert className='absolute top-12 right-2 z-10 max-w-xs' variant='destructive'>{accountError}</Alert>}
        </>
      }
      navigation={(collapsed) => (
        <>
          {[
            { title: '配置管理', items: CONFIG_NAV_ITEMS },
            { title: '调试与观测', items: RUNTIME_NAV_ITEMS },
            ...(user?.role === 'SUPER_ADMIN' ? [{ title: '系统管理', items: ADMIN_NAV_ITEMS }] : []),
          ].map(({ title, items }) => (
            <div key={title}>
              <div className='su-nav-label'>{title}</div>
              {items.map(({ to, label, icon: Icon }) => (
                <Tooltip key={to}>
                  <TooltipTrigger disabled={!collapsed} render={<NavLink to={to} />} aria-label={label}>
                    <Icon size={16} aria-hidden='true' />
                    <span data-nav-label=''>{label}</span>
                  </TooltipTrigger>
                  <TooltipContent side='right'>{label}</TooltipContent>
                </Tooltip>
              ))}
            </div>
          ))}
        </>
      )}
    >
      <Outlet />
    </AppShell>
  )
}
