import { useCallback, useEffect, useState } from 'react'
import { CircleCheck, Plus } from 'lucide-react'
import {
  createUser, listUsers, resetUserPassword, setUserEnabled, updateUser,
  type UserRole, type UserView,
} from '../api/users'
import { Identity } from '../components/management-list'
import { ConfirmDialog } from '../components/saas-ui/confirm-dialog'
import { FieldGroup, FormDrawer } from '../components/saas-ui/form-drawer'
import { ListFilter } from '../components/saas-ui/list-controls'
import { DataListPage } from '../components/saas-ui/data-list-page'
import { useListResult } from '../hooks/use-collection'
import { discardCsrf } from '../api/client'
import { useAuth } from '../hooks/use-auth'
import { useListQuery } from '../hooks/use-list-query'
import {
  clearCurrentUser, getAuthGeneration, getAuthState, publishAuthChange, setCurrentUser,
} from '../utils/auth'
import './users-page.css'

const roles = [
  { value: 'ADMIN', label: '管理员' },
  { value: 'SUPER_ADMIN', label: '超级管理员' },
] as const

type Draft = { username: string; displayName: string; role: UserRole; temporaryPassword: string }
type Editor = { mode: 'create' | 'edit' | 'reset'; user?: UserView; draft: Draft }

const emptyDraft = (): Draft => ({ username: '', displayName: '', role: 'ADMIN', temporaryPassword: '' })
const roleLabel = (role: UserRole) => roles.find((item) => item.value === role)?.label ?? role

function passwordError(password: string): string | undefined {
  if (!password.trim() || Array.from(password).length < 15 || new TextEncoder().encode(password).length > 72) {
    return '临时密码至少 15 个字符，UTF-8 编码不超过 72 字节，且不能全为空白'
  }
}

function formatLoginTime(value: string | null) {
  if (!value) return '尚未登录'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '时间未知' : date.toLocaleString('zh-CN', { hour12: false })
}

export function UsersPage() {
  const currentId = useAuth().user?.id
  const query = useListQuery('role')
  const { keyword, enabled, role } = query.filters
  const { page, pageSize } = query
  const load = useCallback((signal: AbortSignal) => listUsers({
    keyword, page, pageSize,
    role: role === 'ADMIN' || role === 'SUPER_ADMIN' ? role : undefined,
    enabled: enabled === 'true' ? true : enabled === 'false' ? false : undefined,
  }, signal), [keyword, enabled, role, page, pageSize])
  const { data, loading, error: loadError, reload: refresh } = useListResult(load)
  const [editor, setEditor] = useState<Editor | null>(null)
  const [confirmation, setConfirmation] = useState<'save-role' | 'reset' | 'toggle' | null>(null)
  const [target, setTarget] = useState<UserView | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 3500)
    return () => window.clearTimeout(timer)
  }, [notice])

  function show(mode: Editor['mode'], user?: UserView) {
    setError('')
    setNotice('')
    setEditor({
      mode, user,
      draft: user && mode === 'edit'
        ? { ...emptyDraft(), username: user.username, displayName: user.displayName, role: user.role }
        : emptyDraft(),
    })
  }
  function close() {
    setEditor(null)
    setError('')
    setConfirmation(null)
  }
  function updateDraft(changes: Partial<Draft>) {
    setEditor((value) => value ? { ...value, draft: { ...value.draft, ...changes } } : value)
  }

  function endSession() {
    discardCsrf()
    publishAuthChange()
    clearCurrentUser()
  }

  function handleOwnChange(user: UserView, generation: number) {
    if (user.id !== currentId || generation !== getAuthGeneration()) return
    const previous = getAuthState().user
    if (!previous) return
    if (user.role !== previous.role) {
      endSession()
    } else if (user.displayName !== previous.displayName) {
      setCurrentUser({ ...previous, displayName: user.displayName })
      publishAuthChange()
    }
  }

  async function save() {
    if (!editor || busy) return
    const { mode, user, draft } = editor
    const username = draft.username.trim()
    const displayName = draft.displayName.trim()
    if (mode !== 'reset' && (!displayName || Array.from(displayName).length > 64)) {
      setError('显示名须为 1 至 64 个字符')
      return
    }
    if (mode === 'create' && !/^[A-Za-z0-9._-]{1,64}$/.test(username)) {
      setError('账号须为 1 至 64 个 ASCII 字母、数字、点、下划线或连字符')
      return
    }
    if (mode !== 'edit') {
      const message = passwordError(draft.temporaryPassword)
      if (message) { setError(message); return }
    }
    if (mode === 'edit' && user && user.role !== draft.role && confirmation !== 'save-role') {
      setConfirmation('save-role')
      return
    }
    if (mode === 'reset' && confirmation !== 'reset') {
      setConfirmation('reset')
      return
    }
    const generation = getAuthGeneration()
    setBusy(true)
    setError('')
    try {
      if (mode === 'create') {
        await createUser({ username, displayName, role: draft.role, temporaryPassword: draft.temporaryPassword })
      } else if (mode === 'edit' && user) {
        const updated = await updateUser(user.id, { displayName, role: draft.role })
        handleOwnChange(updated, generation)
      } else if (mode === 'reset' && user) {
        await resetUserPassword(user.id, draft.temporaryPassword)
        if (user.id === currentId && generation === getAuthGeneration()) {
          endSession()
        }
      }
      close()
      setNotice(mode === 'create' ? '用户已创建' : mode === 'edit' ? '用户信息已更新' : '密码已重置，旧登录已失效')
      refresh()
    } catch (failure) {
      setConfirmation(null)
      setError(failure instanceof Error ? failure.message : '操作失败，请重试')
    } finally {
      setBusy(false)
    }
  }

  async function toggle() {
    if (!target || busy) return
    setBusy(true)
    setError('')
    try {
      await setUserEnabled(target.id, !target.enabled)
      setNotice(target.enabled ? '用户已停用，旧登录已失效' : '用户已启用')
      setTarget(null)
      setConfirmation(null)
      refresh()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '操作失败，请重试')
      setConfirmation(null)
      setTarget(null)
    } finally {
      setBusy(false)
    }
  }

  const dirty = !!editor && (editor.mode === 'create'
    ? JSON.stringify(editor.draft) !== JSON.stringify(emptyDraft())
    : editor.mode === 'reset' ? !!editor.draft.temporaryPassword
      : editor.draft.displayName !== editor.user?.displayName || editor.draft.role !== editor.user?.role)
  const draft = editor?.draft
  return <>
    <DataListPage<UserView>
      title='用户管理' query={query} searchLabel='搜索账号或显示名'
      status={notice && <span role='status'><CircleCheck size={15} />{notice}</span>}
      actions={<button type='button' className='su-primary' onClick={() => show('create')}><Plus size={16} />新建用户</button>}
      data={{ rows: data?.items ?? [], loading, error: loadError }} serverTotal={data?.total ?? 0}
      onRefresh={refresh} refreshing={loading}
      filters={<ListFilter label='角色' value={role} options={[...roles]}
        onSelect={(value) => query.setFilter('role', value)} />}
      failure={(loadError || (!editor && error)) && <div className='af-alert-box' role='alert'>
        {loadError || error}
        <button type='button' onClick={() => { setError(''); refresh() }}>刷新列表</button>
      </div>}
      empty={<div className='af-empty'>
        <strong>{query.hasFilters ? '没有匹配的用户' : '暂无用户'}</strong>
        {query.hasFilters && <button type='button' className='af-link-btn' onClick={query.clear}>清除筛选条件</button>}
      </div>}
      columns={[
        { id: 'user', label: '用户', mobile: 'title', cell: (user) =>
          <Identity name={user.displayName} detail={user.username} note={user.id === currentId ? '本人' : null} /> },
        { id: 'role', label: '角色', width: '15%', cell: (user) => roleLabel(user.role) },
        { id: 'status', label: '状态', mobile: 'badge', width: '16%', cell: (user) =>
          <div className='af-user-status'>
            <span className={'af-badge' + (user.enabled ? ' af-badge-success' : '')}>
              <span className='af-dot' aria-hidden='true' />{user.enabled ? '已启用' : '已停用'}
            </span>
            {user.mustChangePassword && <small className='af-muted'>待改密</small>}
          </div> },
        { id: 'lastLogin', label: '最近登录', width: '21%', cell: (user) => formatLoginTime(user.lastLoginAt) },
        { id: 'actions', label: '操作', mobile: 'action', width: '11rem', cell: (user) =>
          <div className='af-row-actions'>
            <button type='button' disabled={busy} onClick={() => show('edit', user)}>编辑</button>
            <button type='button' disabled={busy} onClick={() => show('reset', user)}>重置密码</button>
            <button type='button' disabled={busy || user.id === currentId}
              onClick={() => { setError(''); setTarget(user); setConfirmation('toggle') }}>
              {user.enabled ? '停用' : '启用'}
            </button>
          </div> },
      ]}
    />
    <FormDrawer open={!!editor} saving={busy} dirty={dirty} error={error || undefined}
      title={editor?.mode === 'create' ? '新建用户' : editor?.mode === 'reset' ? '重置密码' : '编辑用户'}
      description={editor?.user?.username}
      labels={{ cancel: '取消', save: editor?.mode === 'reset' ? '重置密码' : '保存', saving: '处理中…' }}
      onClose={close} onSave={() => void save()}>
      {draft && <FieldGroup title={editor?.mode === 'reset' ? '临时密码' : '账号信息'}>
        {editor?.mode !== 'reset' && <>
          <label><span>账号 *</span><input required readOnly={editor?.mode === 'edit'} value={draft.username}
            autoComplete='off' onChange={(event) => updateDraft({ username: event.target.value })} /></label>
          <label><span>显示名 *</span><input required value={draft.displayName}
            onChange={(event) => updateDraft({ displayName: event.target.value })} /></label>
          <label><span>角色 *</span><select value={draft.role}
            onChange={(event) => updateDraft({ role: event.target.value as UserRole })}>
            {roles.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
          </select></label>
          {editor?.mode === 'edit' && <small>角色变更后，该用户的所有旧登录将立即失效。</small>}
        </>}
        {editor?.mode !== 'edit' && <label><span>临时密码 *</span>
          <input required type='password' autoComplete='new-password' value={draft.temporaryPassword}
            onChange={(event) => updateDraft({ temporaryPassword: event.target.value })} />
          <small>至少 15 个字符，UTF-8 编码最多 72 字节。用户下次登录须修改密码。</small>
        </label>}
      </FieldGroup>}
    </FormDrawer>
    <ConfirmDialog open={confirmation !== null} busy={busy}
      title={confirmation === 'toggle' ? (target?.enabled ? '确认停用' : '确认启用') + '「' + target?.username + '」？'
        : confirmation === 'reset' ? '确认重置密码？' : '确认变更角色？'}
      description={confirmation === 'toggle'
        ? (target?.enabled ? '停用后，该用户的所有旧登录将立即失效。' : '启用后，该用户可以重新登录。')
        : '「' + editor?.user?.username + '」的所有旧登录将立即失效。'}
      danger={confirmation !== 'toggle' || target?.enabled} confirmLabel='确认' onCancel={() => setConfirmation(null)}
      onConfirm={() => {
        if (confirmation === 'toggle') void toggle()
        else void save()
      }} />
  </>
}
