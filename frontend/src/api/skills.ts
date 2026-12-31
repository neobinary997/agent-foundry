import { apiRequest, apiZip, buildQuery } from './client'

export type SkillSummary = {
  id: number
  name: string
  description: string
  enabled: boolean
  version: number
  resourceCount: number
}

export type SkillResource = { path: string; content: string | null; size: number }
export type SkillDetail = SkillSummary & { markdown: string; resources: SkillResource[] }
export type SkillDraft = Pick<SkillDetail, 'markdown' | 'resources' | 'enabled'>

const base = '/api/admin/skills'

export function listSkills(signal: AbortSignal, keyword = '', enabled = '') {
  return apiRequest<SkillSummary[]>(base + buildQuery({ keyword, enabled }), { signal })
}

export function getSkill(id: number, signal: AbortSignal) {
  return apiRequest<SkillDetail>(base + '/' + id, { signal })
}

export function saveSkill(draft: SkillDraft, original: SkillDetail | null) {
  const { markdown, enabled } = draft
  const resources = draft.resources.map(({ path, content }) => ({ path, content }))
  return apiRequest<SkillDetail>(original ? base + '/' + original.id : base, {
    method: original ? 'PUT' : 'POST',
    body: { markdown, resources, enabled, version: original?.version, previousEnabled: original?.enabled },
  })
}

export function importSkill(file: File, signal: AbortSignal) {
  const body = new FormData()
  body.append('file', file)
  return apiRequest<SkillDetail>(base + '/import', { method: 'POST', body, signal })
}

export function exportSkill(id: number, signal: AbortSignal) {
  return apiZip(base + '/' + id + '/export', signal)
}

export function toggleSkill(id: number, enabled: boolean, skill: SkillSummary) {
  return apiRequest<void>(base + '/' + id + '/enabled', { method: 'PATCH', body: { enabled, version: skill.version } })
}

export function getSkillBindingCount(id: number, signal: AbortSignal) {
  return apiRequest<number>(base + '/' + id + '/binding-count', { signal })
}

export function deleteSkill(id: number) {
  return apiRequest<void>(base + '/' + id, { method: 'DELETE' })
}
