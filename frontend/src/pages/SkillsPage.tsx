import { useCallback, useEffect, useRef, useState } from 'react'
import { Download, Sparkles, Upload } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Identity, ManagementList } from '../components/management-list'
import { toast } from '../components/saas-ui/toast'
import { SkillEditor } from '../components/skill-editor'
import { useCollection } from '../hooks/use-collection'
import { useEditor } from '../hooks/use-editor'
import { useListQuery } from '../hooks/use-list-query'
import {
  deleteSkill, exportSkill, getSkill, getSkillBindingCount, importSkill, listSkills, toggleSkill,
  type SkillDetail, type SkillDraft, type SkillSummary,
} from '../api/skills'

const initial: SkillDraft = {
  markdown: '---\nname: weekly-report\ndescription: 根据工作记录生成周报和下周计划。\n---\n\n# 工作周报\n\n',
  enabled: false,
  resources: [],
}

function toDraft({ markdown, resources, enabled }: SkillDetail): SkillDraft {
  return { markdown, resources, enabled }
}

function bindingLabel(count?: number) {
  return count === undefined ? '关联的 Agent' : `已绑定的 ${count} 个 Agent`
}

export function SkillsPage() {
  const query = useListQuery()
  const { keyword, enabled } = query.filters
  const data = useCollection(useCallback(
    (signal: AbortSignal) => listSkills(signal, keyword, enabled), [keyword, enabled],
  ))
  const editor = useEditor(initial, toDraft, data.reload)
  const upload = useRef<HTMLInputElement>(null)
  const request = useRef<AbortController | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => () => request.current?.abort(), [])

  async function run(action: (signal: AbortSignal) => Promise<void>) {
    if (request.current) return
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    try {
      await action(controller.signal)
    } catch (error) {
      if (!controller.signal.aborted) toast.error(error instanceof Error ? error.message : '操作失败，请重试')
    } finally {
      request.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  function download(skill: SkillSummary) {
    void run(async (signal) => {
      const zip = await exportSkill(skill.id, signal)
      if (signal.aborted) return
      const link = document.createElement('a')
      link.href = URL.createObjectURL(zip)
      link.download = skill.name + '.zip'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    })
  }

  return <>
    <ManagementList
      title='技能管理'
      subtitle='启用后可在 Agent 管理中绑定技能。请勿上传含凭据的文件，包内脚本不会执行。'
      noun='技能'
      name={item => item.name}
      query={query}
      data={data}
      searchLabel='搜索技能名称或描述'
      emptyHint='新建技能或导入包含 SKILL.md 的 ZIP 文件。'
      headerAction={<>
        <input ref={upload} type='file' accept='.zip,application/zip' hidden onChange={event => {
          const file = event.target.files?.[0]
          event.target.value = ''
          if (!file) return
          void run(async signal => {
            const detail = await importSkill(file, signal)
            if (signal.aborted) return
            data.reload()
            editor.edit(detail)
            toast.success('已导入技能，当前为停用状态。请检查内容后启用。')
          })
        }} />
        <Button type='button' size='sm' variant='outline' disabled={busy} onClick={() => upload.current?.click()}>
          <Upload className='size-4' />{busy ? '处理中…' : '导入 ZIP'}
        </Button>
      </>}
      columns={[
        { id: 'name', label: '技能名称', mobile: 'title', cell: item =>
          <Identity name={item.name} detail={item.description} tone='indigo' icon={<Sparkles className='size-4' />} /> },
        { id: 'version', label: '版本', width: '12%', cell: item => 'v' + item.version },
        { id: 'resources', label: '资源文件', width: '15%', cell: item => item.resourceCount + ' 个' },
      ]}
      createDisabled={busy}
      create={() => editor.create()}
      edit={item => void run(async signal => {
        const detail = await getSkill(item.id, signal)
        if (signal.aborted) return
        if (detail.id !== item.id) throw new Error('技能详情与所选技能不一致')
        editor.edit(detail)
      })}
      toggle={toggleSkill}
      remove={deleteSkill}
      loadBindingCount={getSkillBindingCount}
      toggleHint={(item, count) => count === 0 ? '该技能当前没有绑定任何 Agent。' : item.enabled
        ? `停用后保留绑定，${bindingLabel(count)} 后续运行将无法调用该技能。`
        : `启用后，${bindingLabel(count)} 可在后续运行中调用该技能。请先检查指令与资源。`}
      deleteHint={(_, count) => count === 0 ? '技能及其资源将永久删除。' : `删除后自动解除与${bindingLabel(count)}的绑定。技能及其资源将永久删除。`}
      extraAction={item => <Button type='button' size='sm' variant='ghost' disabled={busy}
        aria-label={`导出 ${item.name} ZIP`} onClick={() => download(item)}>
        <Download className='size-4' />导出
      </Button>}
      notice={editor.notice}
      setNotice={editor.setNotice}
    />
    {editor.dialog.open && <SkillEditor editor={editor} />}
  </>
}
