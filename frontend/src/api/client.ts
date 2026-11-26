import type { ChatField, ChatReply, Draft, Mode, Place, Plan, Preferences, Providers, ReplanAction, TripDistance } from '../types'

export class ApiError extends Error {
  code: string
  details: unknown[]
  constructor(message: string, code = 'NETWORK_ERROR', details: unknown[] = []) {
    super(message); this.code = code; this.details = details
  }
}

export const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try { response = await fetch(`${API_BASE}/api${path}`, init) }
  catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError('Chưa kết nối được backend. Kiểm tra FastAPI đang chạy ở cổng 8000 rồi thử lại.')
  }
  let data
  try { data = await response.json() }
  catch { throw new ApiError('Backend chưa trả về dữ liệu hợp lệ. Hãy kiểm tra dịch vụ rồi thử lại.') }
  if (!response.ok) throw new ApiError(data.error?.message || 'Yêu cầu chưa thực hiện được.', data.error?.code, data.error?.details)
  return data as T
}

export const api = {
  status: () => request<Providers>('/providers/status'),
  distance: (origin: string, region: string, travelMode: Mode, signal: AbortSignal) => request<TripDistance>('/trips/distance', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ origin, region, travelMode }), signal,
  }),
  chat: (
    message: string,
    draft: Draft,
    field: ChatField,
    hasPlan: boolean,
    signal: AbortSignal,
    history?: { role: 'user' | 'assistant'; text: string }[],
    planSummary?: string,
  ) => request<ChatReply>('/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, draft, field, hasPlan, ...(history?.length ? { history } : {}), ...(planSummary ? { planSummary } : {}) }),
    signal,
  }),
  generate: (preferences: Preferences, video: File | null, videoUrl: string, signal: AbortSignal) => {
    const body = new FormData(); body.append('preferences', JSON.stringify(preferences))
    if (video) body.append('video', video)
    if (videoUrl) body.append('videoUrl', videoUrl)
    return request<Plan>('/analyze-and-plan', { method: 'POST', body, signal })
  },
  replan: (plan: Plan, action: ReplanAction, signal: AbortSignal) => request<Plan>('/replan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ plan, ...action }), signal }),
  placePhotos: (id: string, region: string, visitAt: string) => request<Place['photos']>(
    `/places/${encodeURIComponent(id)}/photos?${new URLSearchParams({ region, visitAt })}`,
  ),
  photo: (ref: string) => request<{ url: string | null }>(`/photos?ref=${encodeURIComponent(ref)}`),
}
