import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import {
  ArrowRight,
  BookOpen,
  Bot,
  Cpu,
  History,
  LayoutDashboard,
  MessageSquareCode,
  MessagesSquare,
  Moon,
  ScrollText,
  Search,
  Sparkles,
  Sun,
  Users,
  Wrench,
} from 'lucide-react'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { listAgentOptions, type AgentOption } from '../api/agents'
import { useAuth } from '../hooks/use-auth'
import { type ThemeMode } from '../utils/theme'

type CommandEntry = {
  id: string
  group: string
  label: string
  hint?: string
  keywords: string
  icon: typeof Bot
  run: () => void
}

export function CommandPalette({
  open,
  onOpenChange,
  theme,
  onToggleTheme,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  theme: ThemeMode
  onToggleTheme: () => void
}) {
  const navigate = useNavigate()
  const { user } = useAuth()
  const [query, setQuery] = useState('')
  const [activeIndex, setActiveIndex] = useState(0)
  const [agents, setAgents] = useState<AgentOption[]>([])
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    function handleShortcut(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        onOpenChange(!open)
      }
    }
    window.addEventListener('keydown', handleShortcut)
    return () => window.removeEventListener('keydown', handleShortcut)
  }, [open, onOpenChange])

  useEffect(() => {
    if (!open) return
    setQuery('')
    setActiveIndex(0)
    const controller = new AbortController()
    listAgentOptions(controller.signal)
      .then((rows) => {
        if (!controller.signal.aborted) setAgents(rows)
      })
      .catch(() => {})
    return () => controller.abort()
  }, [open])

  const entries = useMemo<CommandEntry[]>(() => {
    const go = (path: string) => {
      onOpenChange(false)
      navigate(path)
    }

    const base: CommandEntry[] = [
      { id: 'nav-overview', group: '页面导航', label: '工作台总览', hint: '/', keywords: 'overview home dashboard 首页 总览 工作台', icon: LayoutDashboard, run: () => go('/') },
      { id: 'nav-providers', group: '页面导航', label: '模型管理', hint: '/providers', keywords: 'providers models llm 厂商 模型', icon: Cpu, run: () => go('/providers') },
      { id: 'nav-kb', group: '页面导航', label: '知识库', hint: '/knowledge-bases', keywords: 'knowledge rag 知识库 向量 文档', icon: BookOpen, run: () => go('/knowledge-bases') },
      { id: 'nav-skills', group: '页面导航', label: '技能管理', hint: '/skills', keywords: 'skills 技能 导入 ZIP', icon: Sparkles, run: () => go('/skills') },
      { id: 'nav-mcp', group: '页面导航', label: 'MCP 工具', hint: '/mcp-servers', keywords: 'mcp tools server 工具 服务', icon: Wrench, run: () => go('/mcp-servers') },
      { id: 'nav-agents', group: '页面导航', label: 'Agent 管理', hint: '/agents', keywords: 'agents bot 智能体 编排', icon: Bot, run: () => go('/agents') },
      { id: 'nav-channels', group: '页面导航', label: '渠道管理', hint: '/channels', keywords: 'channels feishu 渠道 飞书', icon: MessagesSquare, run: () => go('/channels') },
      { id: 'nav-playground', group: '页面导航', label: 'Web Playground', hint: '/playground', keywords: 'playground chat debug 调试 对话', icon: MessageSquareCode, run: () => go('/playground') },
      { id: 'nav-runs', group: '页面导航', label: '运行记录', hint: '/runs', keywords: 'runs trace history 运行 记录 轨迹', icon: History, run: () => go('/runs') },
    ]

    if (user?.role === 'SUPER_ADMIN') {
      base.push(
        { id: 'nav-users', group: '系统管理', label: '用户管理', hint: '/users', keywords: 'users admin 用户 角色', icon: Users, run: () => go('/users') },
        { id: 'nav-logs', group: '系统管理', label: '登录日志', hint: '/login-logs', keywords: 'login logs audit 登录 审计 日志', icon: ScrollText, run: () => go('/login-logs') },
      )
    }

    const agentCommands: CommandEntry[] = agents
      .filter((agent) => agent.enabled)
      .slice(0, 8)
      .map((agent) => ({
        id: `agent-${agent.id}`,
        group: '快速调试 Agent',
        label: agent.name,
        hint: agent.modelDisplayName ?? agent.modelCode ?? 'Playground',
        keywords: `agent playground 调试 ${agent.name} ${agent.description ?? ''} ${agent.modelCode ?? ''}`,
        icon: MessageSquareCode,
        run: () => go(`/playground?agentId=${agent.id}`),
      }))

    const actions: CommandEntry[] = [
      {
        id: 'action-theme',
        group: '快捷操作',
        label: theme === 'dark' ? '切换到浅色模式' : '切换到深色模式',
        hint: '主题',
        keywords: 'theme dark light 主题 浅色 深色 暗色',
        icon: theme === 'dark' ? Sun : Moon,
        run: () => {
          onToggleTheme()
          onOpenChange(false)
        },
      },
    ]

    return [...base, ...agentCommands, ...actions]
  }, [agents, navigate, onOpenChange, onToggleTheme, theme, user?.role])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return entries
    return entries.filter(
      (item) =>
        item.label.toLowerCase().includes(q) ||
        item.keywords.toLowerCase().includes(q) ||
        (item.hint?.toLowerCase().includes(q) ?? false),
    )
  }, [entries, query])

  const grouped = useMemo(() => {
    const map = new Map<string, { item: CommandEntry; index: number }[]>()
    filtered.forEach((item, index) => {
      const bucket = map.get(item.group) ?? []
      bucket.push({ item, index })
      map.set(item.group, bucket)
    })
    return Array.from(map.entries())
  }, [filtered])

  useEffect(() => {
    setActiveIndex(0)
  }, [query])

  function handleKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (!filtered.length) return
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActiveIndex((prev) => (prev + 1) % filtered.length)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActiveIndex((prev) => (prev - 1 + filtered.length) % filtered.length)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      filtered[activeIndex]?.run()
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        showCloseButton={false}
        initialFocus={inputRef}
        className='w-[min(34rem,calc(100%-2rem))] max-w-none gap-0 overflow-hidden rounded-2xl border border-(--border-strong) bg-popover p-0 shadow-(--shadow-dialog)'
      >
        <div className='flex items-center gap-2.5 border-b border-border px-3.5 py-2.5'>
          <Search className='size-4 shrink-0 text-muted-foreground' aria-hidden='true' />
          <input
            ref={inputRef}
            type='text'
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder='跳转页面、搜索 Agent 调试或切换主题…'
            aria-label='命令面板搜索'
            className='h-7 w-full bg-transparent text-sm text-foreground outline-none placeholder:text-muted-foreground'
          />
          <kbd className='af-kbd'>ESC</kbd>
        </div>
        <div className='max-h-[min(22rem,60dvh)] overflow-y-auto p-1.5'>
          {grouped.length === 0 ? (
            <div className='py-8 text-center text-xs text-muted-foreground'>没有匹配的命令或 Agent</div>
          ) : (
            grouped.map(([group, items]) => (
              <div key={group} className='mb-1.5 last:mb-0'>
                <div className='px-2.5 py-1.5 text-[0.6875rem] font-medium tracking-wide text-muted-foreground'>
                  {group}
                </div>
                {items.map(({ item, index }) => {
                  const Icon = item.icon
                  const active = index === activeIndex
                  return (
                    <button
                      key={item.id}
                      type='button'
                      onMouseEnter={() => setActiveIndex(index)}
                      onClick={item.run}
                      className={
                        'flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[0.8125rem] transition-colors ' +
                        (active ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground')
                      }
                    >
                      <Icon className={'size-4 shrink-0 ' + (active ? 'text-(--brand)' : 'opacity-75')} aria-hidden='true' />
                      <span className='min-w-0 flex-1 truncate font-medium text-foreground'>{item.label}</span>
                      {item.hint && <span className='af-mono max-w-44 truncate text-[0.72rem] text-muted-foreground'>{item.hint}</span>}
                      {active && <ArrowRight className='size-3.5 shrink-0 text-muted-foreground' aria-hidden='true' />}
                    </button>
                  )
                })}
              </div>
            ))
          )}
        </div>
        <div className='flex items-center justify-between border-t border-border bg-(--surface-subtle) px-3.5 py-2 text-[0.7rem] text-muted-foreground'>
          <span className='inline-flex items-center gap-1.5'>
            <kbd className='af-kbd'>↑</kbd>
            <kbd className='af-kbd'>↓</kbd>
            选择
            <kbd className='af-kbd ml-1'>↵</kbd>
            执行
          </span>
          <span>AgentFoundry 命令面板</span>
        </div>
      </DialogContent>
    </Dialog>
  )
}
