import { createBrowserRouter, Navigate, RouterProvider } from 'react-router'
import { isPlaceholderLoggedIn } from './utils/auth'
import { LoginPage } from './pages/LoginPage'
import { ConsoleLayout } from './pages/ConsoleLayout'
import { ProvidersPage } from './pages/ProvidersPage'
import { ModelsPage } from './pages/ModelsPage'
import { McpServersPage } from './pages/McpServersPage'
import { AgentsPage } from './pages/AgentsPage'
import { PlaygroundPage } from './pages/PlaygroundPage'
import { ChannelsPage } from './pages/ChannelsPage'
import { RunsPage } from './pages/RunsPage'

function PlaceholderAuthGate() {
  return isPlaceholderLoggedIn() ? <ConsoleLayout /> : <Navigate to='/login' replace />
}

const router = createBrowserRouter([
  { path: '/login', Component: LoginPage },
  {
    path: '/',
    Component: PlaceholderAuthGate,
    children: [
      { index: true, element: <Navigate to='/providers' replace /> },
      { path: 'providers', Component: ProvidersPage },
      { path: 'models', Component: ModelsPage },
      { path: 'mcp-servers', Component: McpServersPage },
      { path: 'channels', Component: ChannelsPage },
      { path: 'agents', Component: AgentsPage },
      { path: 'playground', Component: PlaygroundPage },
      { path: 'runs', Component: RunsPage },
      { path: '*', element: <Navigate to='/providers' replace /> },
    ],
  },
])

export function App() {
  return <RouterProvider router={router} />
}
