import { useState } from 'react'
import { FileText, Folder, Plus, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { saveSkill, type SkillDetail, type SkillDraft } from '../api/skills'
import type { useEditor } from '../hooks/use-editor'
import PlaygroundMarkdown from './playground-markdown'
import { FormDialog, SwitchField } from './saas-ui/form-dialog'

const main = 'SKILL.md'

function previewText(path: string, text: string) {
  return path === main ? text.replace(/^\uFEFF?---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/, '') : text
}

function FileTree({ paths, selected, select }: { paths: string[]; selected: string; select: (path: string) => void }) {
  const folders = new Map<string, string[]>()
  const files: string[] = []
  for (const path of paths) {
    const separator = path.indexOf('/')
    if (separator < 0) files.push(path)
    else {
      const folder = path.slice(0, separator)
      const entries = folders.get(folder) ?? []
      entries.push(path)
      folders.set(folder, entries)
    }
  }
  function fileButton(path: string, label: string) {
    return <Button key={path} type='button' aria-pressed={path === selected}
      className='h-auto w-full justify-start whitespace-normal py-2 text-left wrap-anywhere'
      variant={path === selected ? 'secondary' : 'ghost'} onClick={() => select(path)}>
      <FileText className='size-4 shrink-0' />{label}
    </Button>
  }
  return <div role='group' aria-label='技能文件' className='max-h-56 overflow-auto rounded-md border p-1'>
    {files.map(path => fileButton(path, path))}
    {Array.from(folders, ([folder, entries]) => (
      <details key={folder} open>
        <summary className='cursor-pointer px-2 py-1 text-sm wrap-anywhere'>
          <Folder className='mr-1 inline size-4' />{folder}
        </summary>
        <div className='pl-2'>{entries.map(path => fileButton(path, path.slice(folder.length + 1)))}</div>
      </details>
    ))}
  </div>
}

export function SkillEditor({ editor }: { editor: ReturnType<typeof useEditor<SkillDetail, SkillDraft>> }) {
  const { draft, editing, setDraft, setError } = editor
  const [selected, setSelected] = useState(main)
  const [preview, setPreview] = useState(false)
  const [newPath, setNewPath] = useState('')
  const resource = draft.resources.find(file => file.path === selected)
  const text = resource ? resource.content : draft.markdown
  const paths = [main, ...draft.resources.map(file => file.path).sort()]

  function select(path: string) {
    setSelected(path)
    setPreview(false)
  }

  function addFile() {
    const path = newPath.trim()
    if (!path || path.length > 255 || path.split('/').some(part => !part || part.trim() !== part || part === '.' || part === '..') || /[\\:\u0000-\u001f\u007f-\u009f]/.test(path)) {
      return setError('请输入技能目录下的相对文件路径，例如 references/guide.md')
    }
    const key = path.toLowerCase()
    if (paths.map(value => value.toLowerCase()).some(value => value === key || value.startsWith(key + '/') || key.startsWith(value + '/'))) {
      return setError('该路径与现有文件冲突')
    }
    setError(null)
    setDraft({ ...draft, resources: [...draft.resources, { path, content: '', size: 0 }] })
    setNewPath('')
    select(path)
  }

  function updateText(content: string) {
    setError(null)
    if (!resource) setDraft({ ...draft, markdown: content })
    else setDraft({ ...draft, resources: draft.resources.map(file => file === resource ? { ...file, content } : file) })
  }

  function save() {
    if (!draft.markdown.trim()) {
      select(main)
      return setError('请填写 SKILL.md')
    }
    if (newPath.trim()) return setError('请先添加该文件或清空待添加的路径')
    void editor.save(() => saveSkill(draft, editing), editing ? '已保存技能修改' : '已创建技能')
  }

  return <FormDialog size='large' {...editor.dialog} dirty={editor.dialog.dirty || !!newPath.trim()}
    title={editing ? `编辑技能 · ${editing.name} v${editing.version}` : '新建技能'}
    description='SKILL.md 须包含 name 和 description。请检查指令及资源后再启用。'
    labels={{ cancel: '取消', save: editing ? '保存修改' : '创建技能', saving: '保存中…' }}
    onSave={save}>
    <div className='grid min-w-0 gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]'>
      <div className='min-w-0 space-y-2'>
        <FileTree paths={paths} selected={selected} select={select} />
        <div className='flex gap-1'>
          <Input aria-label='资源文件路径' placeholder='references/guide.md' value={newPath}
            onChange={event => setNewPath(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                event.preventDefault()
                addFile()
              }
            }} />
          <Button type='button' size='icon' variant='outline' aria-label='添加资源文件' onClick={addFile}>
            <Plus className='size-4' />
          </Button>
        </div>
      </div>
      <div className='min-w-0 space-y-2'>
        <div className='flex flex-wrap items-center gap-2'>
          <span className='min-w-0 flex-1 text-sm font-medium wrap-anywhere'>{selected}</span>
          {text !== null && <Button type='button' variant='outline' size='sm' onClick={() => setPreview(!preview)}>
            {preview ? '编辑' : '预览'}
          </Button>}
          {resource && <Button type='button' size='icon-sm' variant='ghost' aria-label={'移除 ' + selected}
            onClick={() => {
              setDraft({ ...draft, resources: draft.resources.filter(file => file !== resource) })
              select(main)
            }}>
            <Trash2 className='size-4' />
          </Button>}
        </div>
        {text === null ? <p className='af-muted'>二进制资源 · {resource?.size} 字节。保存时保留原文件。</p>
          : preview ? <div className='max-h-80 overflow-auto rounded-md border p-3'>
            <PlaygroundMarkdown text={previewText(selected, text)} />
          </div> : <Textarea key={selected} aria-label={selected + ' 内容'} rows={14} value={text}
            className='max-h-80 min-h-60 resize-y font-mono text-sm'
            onChange={event => updateText(event.target.value)} />}
      </div>
    </div>
    <SwitchField label='启用技能' hint='保存后，已绑定的 Agent 将在后续运行中使用新配置。'
      checked={draft.enabled} onChange={enabled => setDraft({ ...draft, enabled })} />
  </FormDialog>
}
