import { useState, type CSSProperties } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router'
import {
  Activity,
  BookOpen,
  Bot,
  ChevronDown,
  ChevronRight,
  ChevronsUpDown,
  Command,
  Compass,
  Cpu,
  History,
  KeyRound,
  Layers,
  LayoutDashboard,
  LogOut,
  MessageSquareCode,
  MessagesSquare,
  Moon,
  ScrollText,
  Search,
  Shield,
  Sparkles,
  Sun,
  Users,
  Wrench,
} from 'lucide-react'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { AppShell } from '../components/saas-ui/app-shell'
import { BrandMark } from '../components/brand-mark'
import { CommandPalette } from '../components/command-palette'
import { Toaster, toast } from '../components/saas-ui/toast'
import { logout } from '../api/auth'
import { useAuth } from '../hooks/use-auth'
import { getCurrentTheme, toggleTheme, type ThemeMode } from '../utils/theme'

type NavTone = 'indigo' | 'blue' | 'amber' | 'emerald' | 'slate'

type NavItem = {
  to: string
  label: string
  icon: typeof Bot
  tone?: NavTone
  end?: boolean
}

type NavGroup = {
  id: string
  title: string
  icon: typeof Bot
  collapsible?: boolean
  items: readonly NavItem[]
}

const OVERVIEW_NAV_ITEMS: readonly NavItem[] = [
  { to: '/', label: '工作台总览', icon: LayoutDashboard, end: true },
]

const CONFIG_NAV_ITEMS: readonly NavItem[] = [
  { to: '/providers', label: '模型管理', icon: Cpu, tone: 'indigo' },
  { to: '/knowledge-bases', label: '知识库', icon: BookOpen, tone: 'blue' },
  { to: '/skills', label: '技能管理', icon: Sparkles, tone: 'indigo' },
  { to: '/mcp-servers', label: 'MCP 工具', icon: Wrench, tone: 'amber' },
  { to: '/agents', label: 'Agent 管理', icon: Bot, tone: 'emerald' },
  { to: '/channels', label: '渠道管理', icon: MessagesSquare, tone: 'slate' },
]

const RUNTIME_NAV_ITEMS: readonly NavItem[] = [
  { to: '/playground', label: 'Playground', icon: MessageSquareCode },
  { to: '/runs', label: '运行记录', icon: History },
]

const ADMIN_NAV_ITEMS: readonly NavItem[] = [
  { to: '/users', label: '用户管理', icon: Users },
  { to: '/login-logs', label: '登录日志', icon: ScrollText },
]

const ALL_NAV_GROUPS: readonly NavGroup[] = [
  { id: 'overview', title: '概览', icon: Compass, items: OVERVIEW_NAV_ITEMS },
  { id: 'config', title: '配置管理', icon: Layers, collapsible: true, items: CONFIG_NAV_ITEMS },
  { id: 'runtime', title: '调试与观测', icon: Activity, collapsible: true, items: RUNTIME_NAV_ITEMS },
  { id: 'admin', title: '系统管理', icon: Shield, collapsible: true, items: ADMIN_NAV_ITEMS },
]

function resolveRouteMeta(pathname: string): {
  group: string
  groupIcon: typeof Bot
  title: string
  titleIcon: typeof Bot
} {
  for (const group of ALL_NAV_GROUPS) {
    for (const item of group.items) {
      if (item.end ? pathname === item.to : pathname === item.to || pathname.startsWith(item.to + '/')) {
        return {
          group: group.title,
          groupIcon: group.icon,
          title: item.label,
          titleIcon: item.icon,
        }
      }
    }
  }
  return { group: '控制台', groupIcon: Compass, title: 'AgentFoundry', titleIcon: LayoutDashboard }
}

export function ConsoleLayout() {
  const navigate = useNavigate()
  const location = useLocation()
  const [theme, setTheme] = useState<ThemeMode>(getCurrentTheme)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({})
  const { user } = useAuth()
  const operator = user?.displayName || user?.username || ''
  const roleText = user?.role === 'SUPER_ADMIN' ? '超级管理员' : '管理员'
  const [loggingOut, setLoggingOut] = useState(false)
  const themeLabel = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'
  const routeMeta = resolveRouteMeta(location.pathname)
  const GroupIcon = routeMeta.groupIcon
  const TitleIcon = routeMeta.titleIcon

  function handleToggleGroup(groupId: string) {
    setCollapsedGroups((prev) => ({ ...prev, [groupId]: !prev[groupId] }))
  }

  function handleToggleTheme() {
    setTheme(toggleTheme())
  }

  async function handleLogout() {
    if (loggingOut) return
    setLoggingOut(true)
    try {
      await logout()
      navigate('/login', { replace: true })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '退出失败')
    } finally {
      setLoggingOut(false)
    }
  }

  const navGroups = ALL_NAV_GROUPS.filter((group) => group.id !== 'admin' || user?.role === 'SUPER_ADMIN')

  return (
    <>
      <AppShell
        brand={
          <Link to='/' className='su-brand'>
            <span className='su-brand-mark'>
              <BrandMark size={18} />
            </span>
            <span data-brand-text='' className='flex flex-col leading-tight'>
              <span>AgentFoundry</span>
            </span>
          </Link>
        }
        labels={{ menu: '主导航', close: '关闭导航', skip: '跳到正文', collapse: '收起侧栏', expand: '展开侧栏' }}
        sidebarSearch={(collapsed) => (
          <Tooltip>
            <TooltipTrigger
              disabled={!collapsed}
              render={<button type='button' className='su-cmd-trigger' />}
              aria-label='打开命令面板'
              onClick={() => setPaletteOpen(true)}
            >
              <span className='su-nav-icon-plain'>
                <Search className='size-3.5 shrink-0' aria-hidden='true' />
              </span>
              <span data-nav-label=''>快速跳转…</span>
              <kbd className='af-kbd'>⌘K</kbd>
            </TooltipTrigger>
            <TooltipContent side='right'>快速跳转 (⌘K)</TooltipContent>
          </Tooltip>
        )}
        navigation={(collapsed) => (
          <>
            {navGroups.map(({ id, title, collapsible, items }) => {
              const isGroupCollapsed = Boolean(collapsible && !collapsed && collapsedGroups[id])
              return (
                <div key={id} className='su-nav-group'>
                  {collapsible ? (
                    <button
                      type='button'
                      className='su-nav-label'
                      aria-expanded={!isGroupCollapsed}
                      onClick={() => handleToggleGroup(id)}
                    >
                      <span>{title}</span>
                      <ChevronDown className='su-nav-chevron size-3' aria-hidden='true' />
                    </button>
                  ) : (
                    <div className='su-nav-label'>{title}</div>
                  )}
                  {!isGroupCollapsed &&
                    items.map(({ to, label, icon: Icon, tone, end }) => (
                      <Tooltip key={to}>
                        <TooltipTrigger disabled={!collapsed} render={<NavLink to={to} end={end} />} aria-label={label}>
                          {tone ? (
                            <span
                              className='su-nav-icon-badge'
                              data-tone={tone}
                              style={{ '--badge-tone': `var(--tone-${tone})` } as CSSProperties}
                            >
                              <Icon size={12.5} aria-hidden='true' />
                            </span>
                          ) : (
                            <span className='su-nav-icon-plain'>
                              <Icon size={15} aria-hidden='true' />
                            </span>
                          )}
                          <span data-nav-label=''>{label}</span>
                        </TooltipTrigger>
                        <TooltipContent side='right'>{label}</TooltipContent>
                      </Tooltip>
                    ))}
                </div>
              )
            })}
          </>
        )}
        sidebarFooter={(collapsed) => (
          <DropdownMenu>
            <DropdownMenuTrigger
              render={<Button variant='ghost' className='su-account-trigger' />}
              aria-label={operator + '，账户菜单'}
            >
              <Avatar className='size-6.5 rounded-md' aria-hidden='true'>
                <AvatarFallback className='su-avatar'>{operator.slice(0, 1).toUpperCase()}</AvatarFallback>
              </Avatar>
              <span className='su-account-meta'>
                <span className='su-account-name'>{operator}</span>
                <span className='su-account-role'>{roleText}</span>
              </span>
              {!collapsed && <ChevronsUpDown className='su-account-chevron size-3.5 shrink-0 text-muted-foreground' aria-hidden='true' />}
            </DropdownMenuTrigger>
            <DropdownMenuContent side={collapsed ? 'right' : 'top'} align='start' className='w-52'>
              <DropdownMenuGroup>
                <DropdownMenuLabel className='wrap-anywhere'>
                  <div className='font-medium text-foreground'>{operator}</div>
                  <div className='text-xs font-normal text-muted-foreground'>
                    @{user?.username} · {roleText}
                  </div>
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem onClick={handleToggleTheme}>
                  {theme === 'dark' ? <Sun aria-hidden='true' /> : <Moon aria-hidden='true' />}
                  {themeLabel}
                </DropdownMenuItem>
                <DropdownMenuItem
                  onClick={() =>
                    navigate('/change-password', {
                      state: { returnTo: window.location.pathname + window.location.search + window.location.hash },
                    })
                  }
                >
                  <KeyRound aria-hidden='true' />
                  修改密码
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem variant='destructive' disabled={loggingOut} onClick={() => void handleLogout()}>
                  <LogOut aria-hidden='true' />
                  退出登录
                </DropdownMenuItem>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
        topbarLeft={
          <>
            <span className='su-topbar-crumb-item'>
              <GroupIcon className='size-3.5' aria-hidden='true' />
              <span>{routeMeta.group}</span>
            </span>
            <ChevronRight className='size-3.5 opacity-40' aria-hidden='true' />
            <span className='su-topbar-crumb-item'>
              <TitleIcon className='size-3.5 text-foreground' aria-hidden='true' />
              <strong>{routeMeta.title}</strong>
            </span>
          </>
        }
        topbarRight={
          <>
            <Tooltip>
              <TooltipTrigger
                render={<Button variant='ghost' size='sm' className='hidden h-7 gap-1.5 px-2 text-xs text-muted-foreground sm:inline-flex' />}
                aria-label='命令面板'
                onClick={() => setPaletteOpen(true)}
              >
                <Command className='size-3.5' aria-hidden='true' />
                <span>命令</span>
                <kbd className='af-kbd'>⌘K</kbd>
              </TooltipTrigger>
              <TooltipContent>打开命令面板 (⌘K)</TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger
                render={<Button variant='ghost' size='icon-sm' className='text-muted-foreground hover:text-foreground' />}
                aria-label={themeLabel}
                onClick={handleToggleTheme}
              >
                {theme === 'dark' ? <Sun className='size-4' aria-hidden='true' /> : <Moon className='size-4' aria-hidden='true' />}
              </TooltipTrigger>
              <TooltipContent>{themeLabel}</TooltipContent>
            </Tooltip>
          </>
        }
      >
        <Outlet />
      </AppShell>
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} theme={theme} onToggleTheme={handleToggleTheme} />
      <Toaster />
    </>
  )
}
