import { useEffect } from 'react'
import { createBrowserRouter, Navigate, Outlet, RouterProvider, useLocation } from 'react-router'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { useAuth } from './hooks/use-auth'
import { restoreIdentity } from './api/auth'
import { safeReturnPath, watchAuthChanges } from './utils/auth'
import { discardCsrf } from './api/client'
import { LoginPage } from './pages/LoginPage'
import { ChangePasswordPage } from './pages/ChangePasswordPage'
import { ConsoleLayout } from './pages/ConsoleLayout'
import { ProvidersPage } from './pages/ProvidersPage'
import { KnowledgeBasesPage } from './pages/KnowledgeBasesPage'
import { legacyModelPath } from './utils/provider-models'
import { McpServersPage } from './pages/McpServersPage'
import { AgentsPage } from './pages/AgentsPage'
import { PlaygroundPage } from './pages/PlaygroundPage'
import { ChannelsPage } from './pages/ChannelsPage'
import { RunsPage } from './pages/RunsPage'
import { UsersPage } from './pages/UsersPage'

function LegacyModelsRoute() {
  return <Navigate replace to={legacyModelPath(useLocation().search)} />
}

function SuperAdminRoute() {
  const { user } = useAuth()
  return user?.role === 'SUPER_ADMIN' ? <Outlet /> : <Navigate to='/providers' replace />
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

const router = createBrowserRouter([
  { path: '/login', Component: LoginRoute },
  { path: '/change-password', Component: PasswordRoute },
  {
    path: '/',
    hydrateFallbackElement: <div className='af-login-page' role='status'>正在加载控制台…</div>,
    Component: ProtectedConsole,
    children: [
      { index: true, element: <Navigate to='/providers' replace /> },
      { path: 'providers', Component: ProvidersPage },
      { path: 'knowledge-bases', Component: KnowledgeBasesPage },
      { path: 'models', Component: LegacyModelsRoute },
      { path: 'mcp-servers', Component: McpServersPage },
      { path: 'channels', Component: ChannelsPage },
      { path: 'agents', Component: AgentsPage },
      { path: 'playground', Component: PlaygroundPage },
      { path: 'runs', Component: RunsPage },
      {
        Component: SuperAdminRoute,
        children: [
          { path: 'users', Component: UsersPage },
          { path: 'login-logs', lazy: async () => ({ Component: (await import('./pages/LoginLogsPage')).LoginLogsPage }) },
        ],
      },
      { path: '*', element: <Navigate to='/providers' replace /> },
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
  if (auth.status === 'loading') return <div className='af-login-page'>正在恢复登录状态…</div>
  if (auth.status === 'error') return (
    <div className='af-login-page'>
      <Card className='af-login-card'>
        <Alert variant='destructive'>{auth.error}</Alert>
        <Button type='button' onClick={() => void restoreIdentity()}>重试</Button>
      </Card>
    </div>
  )
  return <RouterProvider router={router} />
}
