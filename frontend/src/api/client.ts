import type { ChatField, ChatReply, Draft, Mode, Place, Plan, Preferences, Providers, ReplanAction, TicketSearchRequest, TicketSearchResult, TripDistance } from '../types'

export class ApiError extends Error {
  code: string
  status: number
  retryable: boolean
  actionHint?: string
  details: unknown[]
  constructor(
    message: string,
    code = 'NETWORK_ERROR',
    details: unknown[] = [],
    status = 0,
    retryable = false,
    actionHint?: string,
  ) {
    super(message)
    this.code = code
    this.details = details
    this.status = status
    this.retryable = retryable
    this.actionHint = actionHint
  }
}

export const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

function friendlyHttpError(status: number, serverErr?: { code?: string; message?: string; details?: unknown[]; retryable?: boolean; actionHint?: string }) {
  if (serverErr?.message) {
    return new ApiError(
      serverErr.message,
      serverErr.code || `HTTP_${status}`,
      Array.isArray(serverErr.details) ? serverErr.details : [],
      status,
      serverErr.retryable ?? (status === 429 || status >= 502),
      serverErr.actionHint,
    )
  }
  if (status === 413) {
    return new ApiError(
      'Tệp video vượt quá giới hạn dung lượng (tối đa 50 MB).',
      'VIDEO_SIZE',
      [],
      413,
      false,
      'Hãy nén nhẹ video dưới 50 MB hoặc dán link YouTube/TikTok.',
    )
  }
  if (status === 429) {
    return new ApiError(
      'Hệ thống đang nhận nhiều yêu cầu cùng lúc hoặc chạm giới hạn quota tạm thời.',
      'RATE_LIMITED',
      [],
      429,
      true,
      'Đợi khoảng 5–10 giây rồi bấm Thử lại.',
    )
  }
  if (status >= 502 && status <= 504) {
    return new ApiError(
      'Máy chủ đang khởi động lại hoặc tạm quá tải.',
      'SERVER_WAKING_UP',
      [],
      status,
      true,
      'Nếu backend vừa ngủ dậy (Render), đợi vài giây rồi bấm Thử lại.',
    )
  }
  return new ApiError(
    'Yêu cầu chưa thực hiện được.',
    `HTTP_${status}`,
    [],
    status,
    status >= 500,
    status >= 500 ? 'Bấm Thử lại sau vài giây.' : undefined,
  )
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/api${path}`, init)
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(
      'Chưa kết nối được với máy chủ VIBE2VN.',
      'NETWORK_ERROR',
      [],
      0,
      true,
      'Kiểm tra kết nối mạng hoặc đợi 15–30 giây nếu máy chủ vừa khởi động rồi bấm Thử lại.',
    )
  }
  let data: Record<string, any> | null = null
  try {
    data = await response.json()
  } catch {
    throw friendlyHttpError(response.status || 502)
  }
  if (!response.ok) {
    throw friendlyHttpError(response.status, data?.error)
  }
  return data as T
}

export const api = {
  health: (signal?: AbortSignal) => request<{ status: string; service: string; database?: boolean }>('/health', { signal }),
  status: () => request<Providers>('/providers/status'),
  distance: (origin: string, region: string, travelMode: Mode, signal: AbortSignal) => request<TripDistance>('/trips/distance', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ origin, region, travelMode }), signal,
  }),
  tickets: (search: TicketSearchRequest, signal: AbortSignal) => request<TicketSearchResult>('/trips/tickets', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(search), signal,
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
