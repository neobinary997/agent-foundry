import { useEffect } from 'react'
import { createBrowserRouter, Navigate, Outlet, RouterProvider, useLocation } from 'react-router'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Spinner } from '@/components/ui/spinner'
import { BrandMark } from './components/brand-mark'
import { useAuth } from './hooks/use-auth'
import { restoreIdentity } from './api/auth'
import { safeReturnPath, watchAuthChanges } from './utils/auth'
import { discardCsrf } from './api/client'
import { LoginPage } from './pages/LoginPage'
import { ChangePasswordPage } from './pages/ChangePasswordPage'
import { ConsoleLayout } from './pages/ConsoleLayout'
import { legacyModelPath } from './utils/provider-models'

function LegacyModelsRoute() {
  return <Navigate replace to={legacyModelPath(useLocation().search)} />
}

function SuperAdminRoute() {
  const { user } = useAuth()
  return user?.role === 'SUPER_ADMIN' ? <Outlet /> : <Navigate to='/' replace />
}

function ProtectedConsole() {
  const { user } = useAuth()
  const location = useLocation()
  const returnTo = safeReturnPath(location.pathname + location.search + location.hash)
  if (!user) return <Navigate to='/login' replace state={{ returnTo }} />
  if (user.mustChangePassword) return <Navigate to='/change-password' replace state={{ returnTo }} />
  return <ConsoleLayout key={user.id} />
}

function LoginRoute() {
  const { user } = useAuth()
  const location = useLocation()
  const returnTo = safeReturnPath(location.state?.returnTo)
  if (user) return <Navigate to={user.mustChangePassword ? '/change-password' : returnTo} replace state={{ returnTo }} />
  return <LoginPage />
}

function PasswordRoute() {
  const { user } = useAuth()
  const location = useLocation()
  if (!user) return <Navigate to='/login' replace state={{ returnTo: safeReturnPath(location.state?.returnTo) }} />
  return <ChangePasswordPage key={user.id} />
}

function LoadingSplash({ text }: { text: string }) {
  return (
    <div className='af-login-page' role='status'>
      <div className='relative z-10 flex flex-col items-center gap-3'>
        <span className='su-brand-mark size-9 rounded-(--radius-control) border border-border bg-card shadow-(--shadow-xs)'>
          <BrandMark size={20} />
        </span>
        <div className='flex items-center gap-2 text-xs text-muted-foreground'>
          <Spinner className='size-3.5' aria-hidden='true' />
          <span>{text}</span>
        </div>
      </div>
    </div>
  )
}

const router = createBrowserRouter([
  { path: '/login', Component: LoginRoute },
  { path: '/change-password', Component: PasswordRoute },
  {
    path: '/',
    hydrateFallbackElement: <LoadingSplash text='正在加载控制台…' />,
    Component: ProtectedConsole,
    children: [
      { index: true, lazy: async () => ({ Component: (await import('./pages/OverviewPage')).OverviewPage }) },
      { path: 'providers', lazy: async () => ({ Component: (await import('./pages/ProvidersPage')).ProvidersPage }) },
      { path: 'knowledge-bases', lazy: async () => ({ Component: (await import('./pages/KnowledgeBasesPage')).KnowledgeBasesPage }) },
      { path: 'models', Component: LegacyModelsRoute },
      { path: 'skills', lazy: async () => ({ Component: (await import('./pages/SkillsPage')).SkillsPage }) },
      { path: 'mcp-servers', lazy: async () => ({ Component: (await import('./pages/McpServersPage')).McpServersPage }) },
      { path: 'channels', lazy: async () => ({ Component: (await import('./pages/ChannelsPage')).ChannelsPage }) },
      { path: 'agents', lazy: async () => ({ Component: (await import('./pages/AgentsPage')).AgentsPage }) },
      { path: 'playground', lazy: async () => ({ Component: (await import('./pages/PlaygroundPage')).PlaygroundPage }) },
      { path: 'runs', lazy: async () => ({ Component: (await import('./pages/RunsPage')).RunsPage }) },
      {
        Component: SuperAdminRoute,
        children: [
          { path: 'users', lazy: async () => ({ Component: (await import('./pages/UsersPage')).UsersPage }) },
          { path: 'login-logs', lazy: async () => ({ Component: (await import('./pages/LoginLogsPage')).LoginLogsPage }) },
        ],
      },
      { path: '*', element: <Navigate to='/' replace /> },
    ],
  },
])

export function App() {
  const auth = useAuth()
  useEffect(() => {
    const stop = watchAuthChanges(() => {
      discardCsrf()
      void restoreIdentity()
    })
    void restoreIdentity()
    return stop
  }, [])
  if (auth.status === 'loading') return <LoadingSplash text='正在恢复登录状态…' />
  if (auth.status === 'error') {
    return (
      <div className='af-login-page'>
        <Card className='af-login-card'>
          <Alert variant='destructive' className='af-alert-box'>
            {auth.error}
          </Alert>
          <Button type='button' onClick={() => void restoreIdentity()}>
            重试
          </Button>
        </Card>
      </div>
    )
  }
  return <RouterProvider router={router} />
}
