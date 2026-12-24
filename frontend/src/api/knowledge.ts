import { apiRequest, buildQuery } from './client'
import type { PageResult } from './runs'

export type SaveKnowledgeBase = {
  name: string
  description: string | null
  embeddingModelId: number
  chunkSize: number
  chunkOverlap: number
  enabled: boolean
}

export type KnowledgeBase = SaveKnowledgeBase & {
  id: number
  embeddingModelName: string | null
  pendingModelId: number | null
  documentCount: number
  agentNames: string[]
  status: 'READY' | 'PROCESSING' | 'FAILED'
  lastError: string | null
  updatedAt: string
}

export type KnowledgeDocument = {
  id: number
  name: string
  sizeBytes: number
  status: KnowledgeBase['status'] | 'PENDING'
  progress: number
  lastError: string | null
  chunkCount: number
  updatedAt: string
}

export type Chunk = {
  id: number
  chunkIndex: number
  content: string
  location: string | null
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

export function saveKnowledgeBase(id: number | null, body: SaveKnowledgeBase) {
  return apiRequest<KnowledgeBase>(id === null ? base : base + '/' + id, { method: id === null ? 'POST' : 'PUT', body })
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

export function listDocuments(id: number, signal: AbortSignal) {
  return apiRequest<KnowledgeDocument[]>(documents(id), { signal })
}

export function uploadDocument(id: number, file: File) {
  const body = new FormData()
  body.append('file', file)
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
