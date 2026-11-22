import type { ChatField, ChatReply, Draft, Plan, Preferences, Providers, ReplanAction } from '../types'

export class ApiError extends Error {
  code: string
  details: unknown[]
  constructor(message: string, code = 'NETWORK_ERROR', details: unknown[] = []) {
    super(message); this.code = code; this.details = details
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try { response = await fetch(`/api${path}`, init) }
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
  chat: (message: string, draft: Draft, field: ChatField, hasPlan: boolean, signal: AbortSignal) => request<ChatReply>('/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message, draft, field, hasPlan }), signal }),
  generate: (preferences: Preferences, video: File | null, signal: AbortSignal) => {
    const body = new FormData(); body.append('preferences', JSON.stringify(preferences))
    if (video) body.append('video', video)
    return request<Plan>('/analyze-and-plan', { method: 'POST', body, signal })
  },
  replan: (plan: Plan, action: ReplanAction, signal: AbortSignal) => request<Plan>('/replan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ plan, ...action }), signal }),
  photo: (ref: string) => request<{ url: string | null }>(`/photos?ref=${encodeURIComponent(ref)}`),
}
