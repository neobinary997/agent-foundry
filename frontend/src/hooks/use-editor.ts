import { useState } from 'react'

export function useEditor<T, D>(empty: D, toDraft: (item: T) => D, reload: () => void) {
  const [editing, setEditing] = useState<T | null>(null)
  const [initial, setInitial] = useState<D | null>(null)
  const [draft, setDraft] = useState(empty)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState('')

  function show(item: T | null, value: D) {
    setEditing(item)
    setDraft(value)
    setInitial(value)
    setError(null)
    setNotice('')
  }

  function close() {
    setInitial(null)
    setEditing(null)
    setDraft(empty)
    setError(null)
  }

  async function save(action: () => Promise<unknown>, message: string) {
    if (saving) return
    setSaving(true)
    setError(null)
    try {
      await action()
      setNotice(message)
      close()
      reload()
    } catch (error) {
      setError(error instanceof Error ? error.message : '保存失败，请重试')
    } finally {
      setSaving(false)
    }
  }

  return {
    draft, setDraft, editing, save, setError, notice, setNotice,
    create: (value: D = empty) => show(null, value),
    edit: (item: T) => show(item, toDraft(item)),
    drawer: {
      open: initial !== null,
      saving,
      dirty: initial !== null && JSON.stringify(draft) !== JSON.stringify(initial),
      error: error || undefined,
      onClose: close,
    },
  }
}
