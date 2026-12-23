import { useId, useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router'
import { Bot, ChevronDown, Cpu, History, LogOut, MessagesSquare, MessageSquareCode, Moon, Server, Sun, Wrench } from 'lucide-react'
import { AppShell } from '../components/saas-ui/app-shell'
import { clearPlaceholderLogin, getPlaceholderOperator } from '../utils/auth'
import { getCurrentTheme, toggleTheme, type ThemeMode } from '../utils/theme'

const CONFIG_NAV_ITEMS = [
  { to: '/providers', label: '模型厂商', icon: Server },
  { to: '/models', label: '模型列表', icon: Cpu },
  { to: '/mcp-servers', label: 'MCP 工具', icon: Wrench },
  { to: '/agents', label: 'Agent 管理', icon: Bot },
  { to: '/channels', label: '渠道管理', icon: MessagesSquare },
] as const

const RUNTIME_NAV_ITEMS = [
  { to: '/playground', label: 'Playground', icon: MessageSquareCode },
  { to: '/runs', label: '运行记录', icon: History },
] as const

export function ConsoleLayout() {
  const navigate = useNavigate()
  const [theme, setTheme] = useState<ThemeMode>(getCurrentTheme)
  const operator = getPlaceholderOperator()
  const menuId = useId()
  const themeLabel = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'

  function handleLogout() {
    clearPlaceholderLogin()
    navigate('/login', { replace: true })
  }

  return (
    <AppShell
      brand={<><span className='su-brand-mark'><Bot size={17} aria-hidden='true' /></span><span>AgentFoundry</span></>}
      labels={{ menu: '主导航', close: '关闭导航', skip: '跳到正文', collapse: '收起侧栏', expand: '展开侧栏' }}
      tools={
        <>
          <button type='button' className='su-icon-button' aria-label={themeLabel} data-tooltip={themeLabel} onClick={() => setTheme(toggleTheme())}>
            {theme === 'dark' ? <Sun size={16} aria-hidden='true' /> : <Moon size={16} aria-hidden='true' />}
          </button>
          <span className='su-header-divider' aria-hidden='true' />
          <div className='su-account'>
            <button type='button' className='su-account-trigger' popoverTarget={menuId} aria-label={operator + '，账户菜单'}>
              <span className='su-avatar' aria-hidden='true'>{operator.slice(0, 1).toUpperCase()}</span>
              <span className='su-account-name'>{operator}</span>
              <ChevronDown size={14} aria-hidden='true' />
            </button>
            <div id={menuId} popover='auto' className='su-account-popover'>
              <button type='button' popoverTarget={menuId} popoverTargetAction='hide' onClick={handleLogout}>
                <LogOut size={16} aria-hidden='true' />退出
              </button>
            </div>
          </div>
        </>
      }
      navigation={
        <>
          <div className='su-nav-label'>配置管理</div>
          {CONFIG_NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} aria-label={label} data-tooltip={label}>
              <Icon size={16} aria-hidden='true' />
              <span data-nav-label=''>{label}</span>
            </NavLink>
          ))}
          <div className='su-nav-label'>调试与观测</div>
          {RUNTIME_NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} aria-label={label} data-tooltip={label}>
              <Icon size={16} aria-hidden='true' />
              <span data-nav-label=''>{label}</span>
            </NavLink>
          ))}
        </>
      }
    >
      <Outlet />
    </AppShell>
  )
}
