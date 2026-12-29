import { apiRequest, buildQuery } from './client'
import type { PageResult } from './runs'

export type ChunkStrategy = 'FIXED' | 'RECURSIVE' | 'MARKDOWN'

export type ChunkSettings = {
  embeddingModelId: number
  chunkSize: number
  chunkOverlap: number
  chunkStrategy: ChunkStrategy
  chunkConfig: { separatorPreset?: 'DEFAULT' | 'PARAGRAPH'; headingLevel?: number }
}

type KnowledgeBaseFields = ChunkSettings & {
  name: string
  description: string | null
  enabled: boolean
}

export type SaveKnowledgeBase = KnowledgeBaseFields & {
  expectedUpdatedAt?: string
  expectedDocumentCount?: number
}

export type KnowledgeBase = KnowledgeBaseFields & {
  id: number
  embeddingModelName: string | null
  embeddingMaxInputTokens: number | null
  pendingModelId: number | null
  documentCount: number
  agentNames: string[]
  status: 'READY' | 'PROCESSING' | 'FAILED'
  lastError: string | null
  updatedAt: string
}

export type KnowledgeDocument = {
  id: number
  jobId: number
  name: string
  sizeBytes: number
  status: KnowledgeBase['status'] | 'PENDING'
  progress: number
  lastError: string | null
  chunkCount: number
  updatedAt: string
}

export type KnowledgeProgress = {
  state: { updatedAt: string; pendingModelId: number | null; busy: boolean }
  tasks: (Pick<KnowledgeDocument, 'status' | 'progress' | 'lastError'> & {
    id: number
    documentId: number | null
  })[]
}

export type Chunk = {
  id: number
  chunkIndex: number
  content: string
  location: string | null
}

export type ChunkPreview = PageResult<Omit<Chunk, 'id'> & { charCount: number }> & {
  minLength: number
  maxLength: number
  averageLength: number
  distribution: { label: string; count: number }[]
  effectiveSize: number
  previewToken: string | null
  previewId: string | null
}

export type SearchResult = {
  durationMs: number
  hits: (Omit<Chunk, 'id'> & {
    chunkId: number
    documentId: number
    documentName: string
    knowledgeBaseId: number
    knowledgeBaseName: string
    score: number
  })[]
}

const base = '/api/admin/knowledge-bases'
const documents = (id: number) => base + '/' + id + '/documents'

export function listKnowledgeBases(signal: AbortSignal, keyword = '', enabled = '') {
  return apiRequest<KnowledgeBase[]>(base + buildQuery({ keyword, enabled }), { signal })
}

export function getKnowledgeBase(id: number, signal: AbortSignal) {
  return apiRequest<KnowledgeBase>(base + '/' + id, { signal })
}

export function saveKnowledgeBase(original: KnowledgeBase | null, fields: KnowledgeBaseFields) {
  if (!original) return apiRequest<KnowledgeBase>(base, { method: 'POST', body: fields })
  const body: SaveKnowledgeBase = {
    ...fields,
    expectedUpdatedAt: original.updatedAt,
    expectedDocumentCount: original.documentCount,
  }
  return apiRequest<KnowledgeBase>(base + '/' + original.id, { method: 'PUT', body })
}

export function setKnowledgeEnabled(id: number, enabled: boolean) {
  return apiRequest<KnowledgeBase>(base + '/' + id + '/enabled', { method: 'PATCH', body: { enabled } })
}

export function deleteKnowledgeBase(id: number) {
  return apiRequest<void>(base + '/' + id, { method: 'DELETE' })
}

export function rebuildKnowledgeBase(id: number) {
  return apiRequest<KnowledgeBase>(base + '/' + id + '/rebuild', { method: 'POST' })
}

export function listDocuments(id: number, page: number, signal: AbortSignal) {
  return apiRequest<PageResult<KnowledgeDocument>>(documents(id) + buildQuery({ page, pageSize: 20 }), { signal })
}

export function watchDocuments(id: number, jobIds: number[], signal: AbortSignal) {
  return apiRequest<KnowledgeProgress>(documents(id) + buildQuery({ watch: 'true', jobIds: jobIds.join(',') }), { signal })
}

export function previewChunks(
  id: number, source: File | number, config: ChunkSettings, page: number, signal: AbortSignal, previewId?: string,
) {
  const body = new FormData()
  if (previewId) body.append('previewId', previewId)
  if (typeof source === 'number') body.append('documentId', String(source))
  else if (!previewId) body.append('file', source)
  body.append('config', JSON.stringify(config))
  body.append('page', String(page))
  body.append('pageSize', '10')
  return apiRequest<ChunkPreview>(base + '/' + id + '/preview', { method: 'POST', body, signal })
}

export function uploadDocument(id: number, file: File, previewToken?: string) {
  const body = new FormData()
  body.append('file', file)
  if (previewToken) body.append('previewToken', previewToken)
  return apiRequest<KnowledgeDocument>(documents(id), { method: 'POST', body })
}

export function deleteDocument(id: number, documentId: number) {
  return apiRequest<void>(documents(id) + '/' + documentId, { method: 'DELETE' })
}

export function retryDocument(id: number, documentId: number) {
  return apiRequest<KnowledgeDocument>(documents(id) + '/' + documentId + '/retry', { method: 'POST' })
}

export function listChunks(id: number, documentId: number, page: number, signal: AbortSignal) {
  return apiRequest<PageResult<Chunk>>(documents(id) + '/' + documentId + '/chunks' + buildQuery({ page, pageSize: 10 }), { signal })
}

export function searchKnowledge(id: number, body: { query: string; topK: number; minScore: number }, signal: AbortSignal) {
  return apiRequest<SearchResult>(base + '/' + id + '/search', { method: 'POST', body, signal })
}
