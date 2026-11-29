import { useEffect, useRef, useState } from 'react'
import { Bus, CircleHelp, FileVideo, Link2, MapPin, Paperclip, Plane, Plus, Send, Settings2, Ship, Ticket, TrainFront, Upload, X, Compass, CalendarDays, Car, Wallet, Users, LoaderCircle, RefreshCw, Download, History } from 'lucide-react'
import type { Draft, IntercityMode, Message, Plan, Preferences as PreferenceValues, Providers, ChatField, ReplanAction } from '../types'
import { api, ApiError } from '../api/client'
import { emptyDraft, sampleDraft, ready, nextDraftField, intercityModeName, plansAtDestination, usesIntercityTransport, modeName, transportName, date, money, km, maxRoadKm } from '../state'
import { Preferences } from '../components/Preferences'
import { IntercityBooking, type TicketLookup } from '../components/IntercityBooking'
import { Modal } from '../components/Modal'
import { StartupSplash } from '../components/StartupSplash'
import { Results } from './Results'
import { useTripDistance } from '../useTripDistance'

type SocialPlatform = 'YouTube' | 'TikTok' | 'Instagram' | 'Facebook' | 'MP4/Video'
const intercityIcons = { flight: Plane, train: TrainFront, bus: Bus, ferry: Ship, self_drive: Car }

function detectVideoPlatform(rawUrl: string): { platform: SocialPlatform; badgeClass: string; host: string; note: string } | null {
  if (!rawUrl) return null
  try {
    const u = new URL(rawUrl)
    const host = u.hostname.toLowerCase().replace(/^www\./, '')
    if (host === 'youtu.be' || host.endsWith('youtube.com') || host.endsWith('youtube-nocookie.com')) {
      return { platform: 'YouTube', badgeClass: 'yt', host, note: 'Gemini phân tích trực tiếp hình ảnh & âm thanh từ YouTube.' }
    }
    if (host === 'tiktok.com' || host.endsWith('.tiktok.com')) {
      return { platform: 'TikTok', badgeClass: 'tt', host, note: 'Tự đọc metadata công khai (oEmbed) hoặc tải tệp MP4 lên để AI xem từng khung hình.' }
    }
    if (host === 'instagram.com' || host.endsWith('.instagram.com') || host === 'instagr.am') {
      return { platform: 'Instagram', badgeClass: 'ig', host, note: 'Cần connector cấp quyền hoặc tải tệp video MP4/MOV lên trực tiếp.' }
    }
    if (host === 'facebook.com' || host.endsWith('.facebook.com') || host === 'fb.watch' || host === 'fb.com') {
      return { platform: 'Facebook', badgeClass: 'fb', host, note: 'Cần connector cấp quyền hoặc tải tệp video MP4/MOV lên trực tiếp.' }
    }
    return { platform: 'MP4/Video', badgeClass: 'direct', host, note: 'Link HTTPS trực tiếp tới MP4, MOV hoặc WebM.' }
  } catch {
    return null
  }
}

const initialMessages = (): Message[] => [
  { id: crypto.randomUUID(), role: 'assistant', text: 'Chào bạn! Sắp tới bạn muốn đi đâu, mấy ngày và đi cùng ai? Hãy mô tả theo ý của bạn hoặc gửi video truyền cảm hứng du lịch cho bạn nhé.' },
]

type PlaceChoice = { id: string; name: string; address?: string }
type PlaceConflict = { name: string; choices: PlaceChoice[] }

const DESTINATION_TEMPLATES = [
  {
    id: 'dalat',
    tag: '2 ngày · Xe máy',
    title: 'Đà Lạt · Săn mây & Bar đêm',
    summary: 'TP.HCM → Đà Lạt · Linh hoạt tới 00:00 đêm, 3 triệu / 2 người.',
    chips: ['Cà phê săn mây', 'Bar chill đêm'],
    cta: 'Lên lịch Đà Lạt',
    image: 'https://images.unsplash.com/photo-1506744038136-46273834b3fb?auto=format&fit=crop&w=900&q=80',
    alt: 'Đà Lạt sương mù và rừng thông',
    prompt: 'đi Đà Lạt 2 ngày từ TP.HCM bằng xe máy, đi tới 12h đêm, 3 triệu, 2 người, thích cà phê săn mây và bar chill đêm muộn',
  },
  {
    id: 'vungtau',
    tag: '1 ngày · Ô tô',
    title: 'Vũng Tàu · Biển & Hải sản',
    summary: 'Chuyến đi trong ngày từ TP.HCM tới 22:00, tối ưu quãng đường.',
    chips: ['Biển xanh', 'Hải sản'],
    cta: 'Lên lịch Vũng Tàu',
    image: 'https://images.unsplash.com/photo-1507525428034-b723cf961d3e?auto=format&fit=crop&w=900&q=80',
    alt: 'Biển Vũng Tàu lúc hoàng hôn',
    prompt: 'đi Vũng Tàu 1 ngày từ TP.HCM bằng ô tô, đi tới 22h, 2 triệu, 2 người, thích biển, hải sản và cà phê ngắm hoàng hôn',
  },
  {
    id: 'hanoi',
    tag: '2 ngày · Xe máy',
    title: 'Hà Nội · Phố cổ & Cà phê trứng',
    summary: 'Khám phá 36 phố phường, ẩm thực đêm và dạo hồ Tây mát mẻ.',
    chips: ['Phố cổ', 'Cà phê trứng'],
    cta: 'Lên lịch Hà Nội',
    image: 'https://images.unsplash.com/photo-1509030450996-dd1a26dda07a?auto=format&fit=crop&w=900&q=80',
    alt: 'Phố cổ Hà Nội',
    prompt: 'đi Hà Nội 2 ngày từ Hà Nội bằng xe máy, đi tới 23h, 2,5 triệu, 2 người, thích phố cổ, cà phê trứng, bún chả và dạo hồ Tây đêm',
  },
  {
    id: 'taybac',
    tag: '3 ngày · Ô tô',
    title: 'Tây Bắc · Đèo mây & Bản làng',
    summary: 'Hà Nội → Sa Pa · Ruộng bậc thang, săn mây và ẩm thực vùng cao.',
    chips: ['Săn mây', 'Bản làng'],
    cta: 'Lên lịch Tây Bắc',
    image: 'https://images.unsplash.com/photo-1528127269322-539801943592?auto=format&fit=crop&w=900&q=80',
    alt: 'Núi non và bản làng Tây Bắc',
    prompt: 'đi Sa Pa Tây Bắc 3 ngày từ Hà Nội bằng ô tô, đi tới 22h, 4 triệu, 2 người, thích săn mây, ruộng bậc thang, bản làng và lẩu cá hồi',
  },
  {
    id: 'danang',
    tag: '2 ngày · Xe máy',
    title: 'Đà Nẵng · Biển & Sơn Trà',
    summary: 'Biển Mỹ Khê, bán đảo Sơn Trà, hải sản tươi và bar ven sông Hàn.',
    chips: ['Biển Mỹ Khê', 'Sơn Trà'],
    cta: 'Lên lịch Đà Nẵng',
    image: 'https://images.unsplash.com/photo-1559592413-7cec4d0cae2b?auto=format&fit=crop&w=900&q=80',
    alt: 'Cảnh biển và thành phố Đà Nẵng',
    prompt: 'đi Đà Nẵng 2 ngày từ Đà Nẵng bằng xe máy, đi tới 23h, 3 triệu, 2 người, thích biển Mỹ Khê, bán đảo Sơn Trà, hải sản và chill bar ven sông Hàn',
  },
  {
    id: 'hue',
    tag: '2 ngày · Xe máy',
    title: 'Huế · Cố đô & Ẩm thực đêm',
    summary: 'Đại Nội, chùa Thiên Mụ, cà phê muối và bún bò Huế khuya.',
    chips: ['Di sản Huế', 'Cà phê muối'],
    cta: 'Lên lịch Huế',
    image: 'https://images.unsplash.com/photo-1555921015-5532091f6026?auto=format&fit=crop&w=900&q=80',
    alt: 'Cảnh sắc cố đô Huế',
    prompt: 'đi Huế 2 ngày từ Đà Nẵng bằng xe máy, đi tới 22h30, 2,5 triệu, 2 người, thích Đại Nội, chùa Thiên Mụ, cà phê muối và ăn đêm bún bò Huế',
  },
  {
    id: 'cantho',
    tag: '2 ngày · Ô tô',
    title: 'Cần Thơ · Chợ nổi & Miệt vườn',
    summary: 'TP.HCM → Cần Thơ · Chợ nổi Cái Răng sáng sớm và bến Ninh Kiều.',
    chips: ['Chợ nổi', 'Miệt vườn'],
    cta: 'Lên lịch Cần Thơ',
    image: 'https://images.unsplash.com/photo-1552465011-b4e21bf6e79a?auto=format&fit=crop&w=900&q=80',
    alt: 'Sông nước miền Tây Cần Thơ',
    prompt: 'đi Cần Thơ 2 ngày từ TP.HCM bằng ô tô, đi tới 22h, 3 triệu, 2 người, thích chợ nổi Cái Răng, miệt vườn trái cây và bến Ninh Kiều buổi tối',
  },
  {
    id: 'camau',
    tag: '2 ngày · Ô tô',
    title: 'Cà Mau · Đất Mũi & Rừng U Minh',
    summary: 'Khám phá rừng ngập mặn U Minh, cột mốc Đất Mũi và cua Cà Mau.',
    chips: ['Đất Mũi', 'Rừng U Minh'],
    cta: 'Lên lịch Cà Mau',
    image: 'https://images.unsplash.com/photo-1441974231531-c6227db76b6e?auto=format&fit=crop&w=900&q=80',
    alt: 'Rừng ngập mặn Cà Mau',
    prompt: 'đi Cà Mau 2 ngày từ Cần Thơ bằng ô tô, đi tới 21h30, 3 triệu, 2 người, thích rừng ngập mặn U Minh, mốc tọa độ Đất Mũi và hải sản cua Cà Mau',
  },
  {
    id: 'phuquoc',
    tag: '3 ngày · Xe máy',
    title: 'Phú Quốc · Đảo ngọc & Sunset Bar',
    summary: 'Bãi biển trong xanh, sunset bar ngắm hoàng hôn và chợ đêm hải sản.',
    chips: ['Sunset Bar', 'Chợ đêm'],
    cta: 'Lên lịch Phú Quốc',
    image: 'https://images.unsplash.com/photo-1519046904884-53103b34b206?auto=format&fit=crop&w=900&q=80',
    alt: 'Biển đảo Phú Quốc lúc hoàng hôn',
    prompt: 'đi Phú Quốc 3 ngày từ Phú Quốc bằng xe máy, đi tới 23h30, 5 triệu, 2 người, thích bãi biển hoang sơ, sunset bar ngắm hoàng hôn và chợ đêm hải sản',
  },
] as const

function placeConflicts(error: ApiError | null): PlaceConflict[] {
  if (!error || !['UNRESOLVED_MUST_VISIT', 'AMBIGUOUS_PLACE'].includes(error.code)) return []
  return error.details.filter((detail): detail is PlaceConflict =>
    typeof detail === 'object' && detail !== null && 'name' in detail && typeof detail.name === 'string' &&
    'choices' in detail && Array.isArray(detail.choices) && detail.choices.length > 0)
}

export default function TripWizard() {
  const [draft, setDraft] = useState<Draft>(emptyDraft)
  const [messages, setMessages] = useState<Message[]>(initialMessages)
  const [field, setField] = useState<ChatField>('origin')
  const [suggestions, setSuggestions] = useState(['TP.HCM', 'Hà Nội', 'Đà Nẵng'])
  const [input, setInput] = useState('')
  const chatInputRef = useRef<HTMLTextAreaElement>(null)
  const [video, setVideo] = useState<File | null>(null)
  const [plannedVideo, setPlannedVideo] = useState<File | null>(null)
  const [sourceLink, setSourceLink] = useState('')
  const [plannedLink, setPlannedLink] = useState('')
  const [linkInput, setLinkInput] = useState('')
  const [linkError, setLinkError] = useState('')
  const [videoModalTab, setVideoModalTab] = useState<'link' | 'file'>('link')
  const [fileError, setFileError] = useState('')
  const [status, setStatus] = useState<Providers | null>(null)
  const [statusError, setStatusError] = useState(false)
  const [busy, setBusy] = useState(false)
  const [busyText, setBusyText] = useState('')
  const [error, setError] = useState<ApiError | null>(null)
  const [versions, setVersions] = useState<Plan[]>([])
  const [ticketLookup, setTicketLookup] = useState<TicketLookup | null>(null)
  const [modal, setModal] = useState<'preferences' | 'sources' | 'help' | 'new' | 'video-link' | 'tickets' | null>(null)
  const [viewVersion, setViewVersion] = useState<Plan | null>(null)
  const [mobileView, setMobileView] = useState<'chat' | 'plan'>('chat')
  const [booted, setBooted] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const log = useRef<HTMLDivElement>(null)
  const active = useRef<AbortController | null>(null)
  const retryAction = useRef<(() => void) | null>(null)
  const lastPlan = versions.at(-1)
  const activePlan = viewVersion ?? lastPlan
  const localPlan = draft.intercityMode === null || plansAtDestination(draft.intercityMode)
  const youtubeAvailable = status?.providers.some(provider => provider.provider === 'youtube' && provider.status === 'available')
  const sourcePlatform = detectVideoPlatform(sourceLink)
  const linkPreviewPlatform = detectVideoPlatform(linkInput.trim())
  const canReplan = lastPlan && video === plannedVideo && sourceLink === plannedLink &&
    draft.useDemoVideo === lastPlan.preferences.useDemoVideo
  const completeDraft = ready(draft) ? draft : null
  const hasVideo = Boolean(video || sourceLink || draft.useDemoVideo)
  const canSubmit = !busy && completeDraft !== null
  const highlightPlan = canSubmit && (!canReplan || JSON.stringify(draft) !== JSON.stringify(lastPlan?.preferences))
  let planNotice = ''
  if (highlightPlan) {
    planNotice = canReplan
      ? 'Bấm Tính lại lịch để áp dụng điều kiện mới.'
      : hasVideo
        ? 'Mình đã nhận đủ thông tin và video. Bạn có thể nhắn thêm yêu cầu cụ thể hoặc bấm Tạo lịch ngay bên dưới nhé.'
        : 'Mình đã nhận đủ điều kiện chuyến đi. Bạn có thể gửi thêm video/mong muốn hoặc bấm Tạo lịch ngay bên dưới nhé.'
  }
  const notice: Message | null = planNotice ? { id: 'plan-notice', role: 'assistant', text: planNotice } : null
  const visibleMessages = notice ? [...messages, notice] : messages
  const sourceLabel = statusError ? 'Chưa kết nối backend' : !status ? 'Đang kiểm tra kết nối' : status.demo ? 'Chế độ mẫu · MOCK' : 'Nguồn API · xem trạng thái'
  const conflicts = placeConflicts(error)
  const routeRange = useTripDistance(draft, field === 'maxOneWayKm' && !modal)
  const visibleSuggestions = field === 'intercityMode' ? []
    : field === 'maxOneWayKm' ? routeRange.suggestions.map(value => value + ' km') : suggestions

  function add(role: Message['role'], text: string, plan?: Plan) {
    setMessages(prev => [...prev, { id: crypto.randomUUID(), role, text, plan }])
  }
  async function loadStatus() { try { setStatus(await api.status()); setStatusError(false) } catch { setStatusError(true) } }
  useEffect(() => { return () => active.current?.abort() }, [])
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight, behavior: 'instant' }) }, [messages, busy, error, planNotice])

  async function run(task: (signal: AbortSignal) => Promise<void>, text: string, retry: () => void) {
    if (active.current) return
    const controller = new AbortController(); active.current = controller
    setBusy(true); setBusyText(text); setError(null); retryAction.current = retry
    try { await task(controller.signal) }
    catch (err) { if (!(err instanceof DOMException && err.name === 'AbortError')) setError(err instanceof ApiError ? err : new ApiError(err instanceof Error ? err.message : 'Yêu cầu chưa hoàn tất.')) }
    finally { active.current = null; setBusy(false) }
  }
  function acceptPlan(plan: Plan) {
    setVersions(prev => [...prev, plan]); setViewVersion(null); setDraft(plan.preferences); setField(null)
    const modeChip = plan.preferences.travelMode === 'TWO_WHEELER' ? 'Đổi sang ô tô' : 'Đổi sang xe máy'
    setSuggestions(['Kéo dài tới 00:00', 'Thêm bar chill & ăn đêm', modeChip, 'Tính lại lịch'])
    setMobileView('plan')
    add('assistant', plan.itineraryVersion === 1 ? 'Mình đã dựng lịch từ những điều kiện bạn cung cấp. Bạn có thể xem bản đồ tương tác, lọc theo ngày và nhắn thêm để tinh chỉnh lịch bên phải nhé.' : `Đã cập nhật lịch V${plan.itineraryVersion} ở bảng bên phải. Xem mục Video & Nguồn để đối chiếu các thay đổi.`, plan)
  }
  function generate(prefs: PreferenceValues = draft as PreferenceValues, attached = video, link = sourceLink) {
    if (!ready(prefs)) { setError(new ApiError('Hãy điền đầy đủ thông tin chuyến đi rồi thử lại.')); return }
    const normalizedPrefs: PreferenceValues = {
      ...prefs,
      maxOneWayKm: prefs.maxOneWayKm ?? routeRange.suggestions[0] ?? 1500,
      transport: prefs.travelMode !== 'WALK' ? (prefs.transport ?? { method: 'self' }) : null,
    }
    void run(async signal => {
      acceptPlan(await api.generate(normalizedPrefs, attached, link, signal))
      setPlannedVideo(attached)
      setPlannedLink(link)
    }, status?.demo ? 'Đang lập và kiểm tra lịch minh họa…' : 'Đang phân tích video, tìm địa điểm và kiểm tra lịch trình…', () => generate(normalizedPrefs, attached, link))
  }
  function replan(action: ReplanAction) {
    if (!lastPlan) return
    void run(async signal => { acceptPlan(await api.replan(lastPlan, action, signal)) }, 'Đang kiểm tra lại tuyến đường và giờ mở cửa…', () => replan(action))
  }
  function send(text = input, echo = true, fieldOverride?: 'intercityMode') {
    if (!text.trim() || busy || active.current) return
    if (/^https?:\/\/\S+$/i.test(text.trim())) {
      if (attachLink(text)) setInput('')
      return
    }
    const currentField = fieldOverride ?? field
    if (!lastPlan && currentField === 'maxOneWayKm') {
      const entered = Number(text.trim().replace(/\s*km$/i, '').replace(',', '.'))
      if (routeRange.minimum === null) {
        setError(new ApiError('Cần đo được tuyến đến đích trước khi chọn giới hạn km.'))
        return
      }
      if (!Number.isFinite(entered) || entered < Math.max(0.1, routeRange.minimum) || entered > maxRoadKm) {
        setError(new ApiError('Nhập giới hạn từ ' + km(Math.max(0.1, Math.ceil(routeRange.minimum * 10) / 10)) + ' đến ' + km(maxRoadKm) + ' km.'))
        return
      }
    }
    if (echo) { add('user', text.trim()); setInput('') }
    void run(async signal => {
      const history = messages.slice(-6).map(m => ({ role: m.role, text: m.text.slice(0, 300) }))
      const planSummary = lastPlan
        ? `${lastPlan.preferences.origin} -> ${lastPlan.preferences.region}, ${lastPlan.preferences.days} ngày, điểm: ${lastPlan.days.flatMap(d => d.stops.map(s => s.place.name)).slice(0, 12).join(', ')}`.slice(0, 800)
        : undefined
      const reply = await api.chat(text.trim(), draft, currentField, !!lastPlan && (currentField === null || completeDraft !== null), signal, history, planSummary)
      setDraft(reply.draft); setField(reply.nextField); setSuggestions(reply.suggestions)
      const questionChanged = reply.nextField !== field || plansAtDestination(reply.draft.intercityMode) !== localPlan
      const showQuestionInChat = reply.nextField !== 'intercityMode' || field === 'intercityMode'
      if (!reply.readyToPlan && showQuestionInChat && (!fieldOverride || questionChanged)) add('assistant', reply.reply)
      if (reply.replanAction && lastPlan) acceptPlan(await api.replan(lastPlan, reply.replanAction, signal))
    }, 'Đang đọc mong muốn của bạn…', () => send(text, false, fieldOverride))
  }
  function chooseIntercityMode(label: string, button: HTMLButtonElement) {
    const options = button.closest('details')
    if (options) {
      options.open = false
      options.querySelector('summary')?.focus()
    }
    send(label, field === 'intercityMode', 'intercityMode')
  }
  function useSample() {
    const sample = sampleDraft(); setDraft(sample); setField(null); setVideo(null); setSourceLink('')
    add('user', 'Cho mình xem lịch trình mẫu: TP.HCM → Vũng Tàu, 1 ngày, 2 người, ô tô, 150 km, ngân sách 1,5 triệu. Dùng dữ liệu giả lập.')
    generate(sample, null, '')
  }
  function attachLink(text: string) {
    let url: URL
    try {
      url = new URL(text.trim())
      if (url.protocol !== 'https:' || url.username || url.password || url.port || text.trim().length > 2048) throw new Error()
    } catch {
      const message = 'Dùng link HTTPS công khai, tối đa 2048 ký tự.'
      if (modal === 'video-link') setLinkError(message)
      else setError(new ApiError(message, 'VIDEO_URL_INVALID'))
      return false
    }
    setVideo(null)
    setSourceLink(url.href)
    setDraft(previous => ({ ...previous, useDemoVideo: false }))
    setError(null)
    setModal(null)
    add('user', `Đã đính kèm link video từ ${url.hostname}.`)
    add('assistant', status?.demo
      ? 'Khi tạo lịch, chatbot sẽ dùng hoạt động minh họa của chế độ MOCK.'
      : 'Mình đã nhận link video.')
    return true
  }
  function openVideoModal(tab: 'link' | 'file' = 'link') {
    setVideoModalTab(tab)
    setLinkInput(sourceLink)
    setLinkError('')
    setFileError('')
    setModal('video-link')
  }
  function attach(file: File | undefined) {
    if (!file) return
    if (!['video/mp4', 'video/webm', 'video/quicktime'].includes(file.type) || file.size > 50 * 1024 * 1024) {
      const msg = 'Chọn video MP4, MOV hoặc WebM, tối đa 50 MB.'
      if (modal === 'video-link') setFileError(msg)
      else setError(new ApiError(msg))
      return
    }
    setFileError('')
    setVideo(file); setSourceLink(''); setDraft(prev => ({ ...prev, useDemoVideo: false })); setError(null)
    if (modal === 'video-link') setModal(null)
    add('user', `Đã đính kèm video: ${file.name}`)
    add('assistant', status?.demo ? 'Mình đã nhận video. Chế độ MOCK sẽ dùng hoạt động minh họa.' : 'Mình đã nhận video.')
  }
  const facts = [
    { icon: MapPin, label: 'Xuất phát', value: draft.origin }, { icon: Compass, label: 'Điểm đến', value: draft.region },
    { icon: Car, label: 'Chặng đến', value: draft.intercityMode === 'unspecified' ? 'Đã bỏ qua' : draft.intercityMode ? intercityModeName[draft.intercityMode] : null },
    { icon: CalendarDays, label: localPlan ? 'Bắt đầu tham quan' : 'Khởi hành', value: draft.startAt ? date(draft.startAt) + ' · ' + new Date(draft.startAt).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Ho_Chi_Minh' }) : null },
    { icon: Car, label: localPlan ? 'Đi tham quan' : 'Phương tiện', value: draft.travelMode ? modeName[draft.travelMode] : null },
    { icon: Wallet, label: 'Ngân sách cả nhóm', value: draft.budgetVnd ? money(draft.budgetVnd) : null },
    { icon: Users, label: 'Số người / số ngày', value: draft.travelers && draft.days ? `${draft.travelers} người · ${draft.days} ngày` : null },
  ]
  const completeFacts = facts.filter(f => f.value).length
  function savePreferences(value: Draft) {
    setDraft(value); setModal(null)
    const missing = nextDraftField(value)
    const arrivesSeparately = plansAtDestination(value.intercityMode)
    const bookingMode = usesIntercityTransport(value.intercityMode)
    setField(missing)
    const missingPrompt: Partial<Record<NonNullable<ChatField>, { text: string; chips: string[] }>> = {
      origin: { text: 'Bạn muốn xuất phát từ đâu?', chips: ['TP.HCM', 'Hà Nội', 'Đà Nẵng'] },
      region: { text: 'Bạn muốn đi du lịch ở đâu?', chips: ['Đà Lạt', 'Vũng Tàu', 'Phú Quốc', 'Huế'] },
      startAt: arrivesSeparately
        ? { text: 'Bạn muốn bắt đầu tham quan tại điểm đến vào ngày giờ nào?', chips: bookingMode ? [] : ['Ngày mai 07:00', 'Cuối tuần này 07:00'] }
        : { text: 'Bạn dự kiến khởi hành ngày nào?', chips: ['Ngày mai 07:00', 'Cuối tuần này 07:00'] },
      travelMode: { text: arrivesSeparately ? 'Khi tới nơi, bạn sẽ đi tham quan bằng phương tiện gì?' : 'Bạn dự định di chuyển bằng phương tiện gì?', chips: ['Ô tô', 'Xe máy', 'Đi bộ'] },
      transport: { text: 'Bạn đi xe theo cách nào?', chips: Object.values(transportName) },
      days: { text: 'Bạn dự định đi mấy ngày?', chips: ['1 ngày', '2 ngày', '3 ngày'] },
      budgetVnd: { text: bookingMode ? 'Ngân sách tham quan cả nhóm khoảng bao nhiêu, tính riêng với vé chặng đến?' : 'Ngân sách dự kiến cho cả nhóm khoảng bao nhiêu?', chips: ['2 triệu', '5 triệu', '10 triệu'] },
      travelers: { text: 'Nhóm bạn đi mấy người?', chips: ['1 người', '2 người', '4 người'] },
    }
    const nextPrompt = missing ? missingPrompt[missing] : undefined
    if (nextPrompt) {
      setSuggestions(nextPrompt.chips)
      add('assistant', `Đã lưu điều kiện chuyến đi. ${nextPrompt.text}`)
    } else {
      setSuggestions(missing === 'transport' ? Object.values(transportName) : [])
      add('assistant', 'Đã cập nhật điều kiện chuyến đi.')
    }
  }
  function confirmPlace(requestedName: string, place: PlaceChoice) {
    const resolvedKey = place.id.startsWith('fixture:') ? place.id : place.name
    setDraft(previous => {
      const wishes = previous.wishes.split(/([;\n])/).map(clause => {
        const match = clause.match(/^(\s*(?:nhất định ghé|bắt buộc ghé)\s+)(.+)$/i)
        return match?.[2].trim() === requestedName ? match[1] + resolvedKey : clause
      }).join('')
      const mustVisit = previous.mustVisit.map(name => name === requestedName ? resolvedKey : name)
      const nextTimings = { ...(previous.mustVisitTimings ?? {}) }
      if (requestedName in nextTimings) {
        nextTimings[resolvedKey] = nextTimings[requestedName]
        delete nextTimings[requestedName]
      }
      return { ...previous, wishes, mustVisit: [...new Set(mustVisit)], mustVisitTimings: nextTimings }
    })
    setError(null)
    add('assistant', `Đã xác nhận ${place.name}. Bấm nút lập lịch để áp dụng địa điểm này.`)
  }
  function downloadPlan() {
    if (!lastPlan) return
    const exported = lastPlan.dataStatus === 'fixture' ? lastPlan : { preferences: lastPlan.preferences, placeIds: lastPlan.days.flatMap(day => day.stops.map(stop => stop.place.canonicalId)) }
    const blob = new Blob([JSON.stringify(exported, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = `vibe2vn-${lastPlan.dataStatus === 'fixture' ? 'demo' : 'preferences'}-v${lastPlan.itineraryVersion}.json`; link.click(); URL.revokeObjectURL(url)
  }
  const [menuOpen, setMenuOpen] = useState(false)
  useEffect(() => {
    if (!menuOpen) return
    const onKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') setMenuOpen(false) }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [menuOpen])
  const triggerReplan = () => {
    if (!completeDraft) return
    if (canReplan) replan({ action: 'update_preferences', preferences: completeDraft })
    else generate(completeDraft)
  }
  const intercityChoices = <div className="suggestions intercity-choices" role="group" aria-label="Phương tiện chặng đến">
    {(Object.keys(intercityModeName) as IntercityMode[]).map(mode => {
      const label = intercityModeName[mode]
      const Icon = intercityIcons[mode]
      return <button type="button" key={mode} aria-pressed={draft.intercityMode === mode} disabled={busy}
        onClick={e => chooseIntercityMode(label, e.currentTarget)}>
        <Icon size={16} aria-hidden="true" />{label}
      </button>
    })}
  </div>
  const skipIntercity = <button type="button" className="text-button intercity-skip" disabled={busy}
    onClick={e => chooseIntercityMode('Bỏ qua', e.currentTarget)}>Bỏ qua</button>
  return <div className={`layla-shell${lastPlan ? ' has-plan' : ''} mobile-${mobileView}`}>
    {!booted && <StartupSplash onReady={providers => {
      if (providers) { setStatus(providers); setStatusError(false) }
      else { setStatusError(true) }
      setBooted(true)
    }} />}
    <div className="mobile-view-switch" role="tablist" aria-label="Chuyển góc nhìn">
      <button type="button" role="tab" aria-selected={mobileView === 'chat'} onClick={() => setMobileView('chat')}>Trò chuyện</button>
      <button type="button" role="tab" aria-selected={mobileView === 'plan'} onClick={() => setMobileView('plan')}>
        {lastPlan ? 'Lịch trình & Bản đồ' : 'Khám phá'}
      </button>
    </div>

    <section className="chat-pane layla-chat-pane" aria-label="Trò chuyện với VIBE2VN">
      <header className="layla-chat-header">
        <a className="brand" href="#" onClick={e => { e.preventDefault(); log.current?.scrollTo({ top: 0 }) }}>
          <img className="brand-logo-mark" src="/logo-mark.svg" alt="Vibe2VN" />
          <span className="brand-wordmark">
            <span className="brand-navy">Vibe</span>
            <span className="brand-teal">2</span>
            <span className="brand-navy">VN</span>
          </span>
        </a>
        <div className="layla-header-actions">
          <button type="button" className="layla-header-pill" disabled={busy} onClick={() => setModal('new')}>
            <Plus size={14} />Mới
          </button>
          <div className="layla-menu-wrap">
            <button type="button" className="layla-header-pill" aria-expanded={menuOpen} aria-label="Menu cấu hình" onClick={() => setMenuOpen(o => !o)}>
              <Settings2 size={14} />Menu
            </button>
            {menuOpen && <>
              <div className="layla-menu-backdrop" onClick={() => setMenuOpen(false)} />
              <div className="layla-menu-popover" role="menu">
                <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); setModal('preferences') }}>
                  <Settings2 size={15} />Điều kiện chuyến đi
                </button>
                <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); setModal('sources') }}>
                  <Compass size={15} />Nguồn dữ liệu ({sourceLabel})
                </button>
                <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); setModal('help') }}>
                  <CircleHelp size={15} />Cách sử dụng
                </button>
                {lastPlan && <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); downloadPlan() }}>
                  <Download size={15} />Tải JSON
                </button>}
                {versions.length > 0 && <div className="layla-menu-versions">
                  <span>Các phiên bản</span>
                  {versions.map((p, i) => <button type="button" key={i} onClick={() => { setMenuOpen(false); setViewVersion(p) }}>
                    <History size={14} />V{p.itineraryVersion} · {modeName[p.preferences.travelMode]}
                  </button>)}
                </div>}
              </div>
            </>}
          </div>
        </div>
      </header>

      <div className="chat-log" ref={log} tabIndex={0} role="log" aria-live="polite" aria-relevant="additions" aria-label="Nội dung cuộc trò chuyện">
        <div className="chat-video-banner">
          <div className="chat-video-banner-icon" aria-hidden="true">
            {sourceLink ? <Link2 size={16} /> : <FileVideo size={16} />}
          </div>
          <div className="chat-video-banner-copy">
            {video || sourceLink ? <>
              <strong>
                Đã gắn video cảm hứng
                {sourcePlatform && <span className={`platform-badge ${sourcePlatform.badgeClass}`}>{sourcePlatform.platform}</span>}
              </strong>
              <span>{video ? `${video.name} · ${(video.size / 1024 / 1024).toFixed(1)} MB` : `Link · ${sourcePlatform?.host || sourceLink}`}</span>
            </> : <>
              <strong>Bắt đầu từ video cảm hứng</strong>
              <span>Hỗ trợ YouTube, TikTok, Instagram, Facebook hoặc tải tệp MP4/MOV.</span>
            </>}
          </div>
          <div className="chat-video-banner-actions">
            <button type="button" className="chat-video-banner-cta" disabled={busy}
              onClick={() => openVideoModal(video ? 'file' : 'link')}>
              <Upload size={13} />{video || sourceLink ? 'Đổi video' : 'Tải lên'}
            </button>
            {(video || sourceLink) && <button type="button" className="icon-button" disabled={busy}
              aria-label="Bỏ video cảm hứng" onClick={() => { setVideo(null); setSourceLink('') }}>
              <X size={14} />
            </button>}
          </div>
        </div>
        {visibleMessages.map(message => <div className={`message ${message.role}`} key={message.id}>
          <div className="message-content">
            <p className={'message-text' + (message === notice && highlightPlan ? ' plan-ready' : '')}>{message.text}</p>
            {message.plan && <div className="plan-chat-card">
              <div>
                <strong>{message.plan.preferences.region} · {message.plan.preferences.days} ngày (V{message.plan.itineraryVersion})</strong>
                <span className="muted">{message.plan.days.reduce((n, d) => n + d.stops.length, 0)} điểm · {km(message.plan.totals.distanceKm)} km · {message.plan.totals.travelMinutes} phút đi lại</span>
              </div>
              <button type="button" className="text-button" onClick={() => { setViewVersion(message.plan!); setMobileView('plan') }}>
                {activePlan === message.plan ? 'Đang xem' : 'Xem bản này'}
              </button>
            </div>}
          </div>
        </div>)}
        {!lastPlan && draft.origin && draft.region && <>
          {field === 'intercityMode' ? <section className="intercity-options intercity-question" aria-labelledby="intercity-question-title">
            <div className="intercity-question-heading">
              <span className="intercity-question-icon"><MapPin size={18} aria-hidden="true" /></span>
              <div>
                <h3 id="intercity-question-title">Bạn sẽ đến {draft.region} bằng phương tiện gì?</h3>
                <p>{draft.origin} → {draft.region}</p>
              </div>
            </div>
            {intercityChoices}
            {skipIntercity}
          </section> : <details className="intercity-options">
            <summary>Chặng đến · {draft.intercityMode && draft.intercityMode !== 'unspecified'
              ? intercityModeName[draft.intercityMode] : 'Đã bỏ qua'}</summary>
            {intercityChoices}
            {draft.intercityMode !== 'unspecified' && skipIntercity}
          </details>}
          {usesIntercityTransport(draft.intercityMode) &&
            <button type="button" className="layla-book-btn intercity-open-tickets" disabled={busy} onClick={() => setModal('tickets')}>
              <Ticket size={15} />Xem gợi ý vé
            </button>}
        </>}
        {busy && <div className="busy" role="status"><LoaderCircle size={17} className="spinner" /><span>{busyText}</span></div>}
        {error && <div className="error-box" role="alert">
          <div className="error-box-head">
            <span className="error-badge">{error.code === 'NETWORK_ERROR' ? 'Mất kết nối' : error.retryable ? 'Tạm thời' : 'Cần kiểm tra'}</span>
            <strong>{error.message}</strong>
          </div>
          {error.actionHint && <p className="error-hint">{error.actionHint}</p>}
          {conflicts.length > 0 ? <ul className="conflict-options">{conflicts.flatMap(conflict => conflict.choices.map(place =>
            <li key={place.id}><button disabled={busy} onClick={() => confirmPlace(conflict.name, place)}>
              {place.name}{place.address && <small>{place.address}</small>}
            </button></li>))}
          </ul> : error.details.length > 0 && <details><summary>Chi tiết cần kiểm tra</summary><pre>{JSON.stringify(error.details, null, 2)}</pre></details>}
          <div className="error-actions">
            {error.code === 'VIDEO_CONNECTOR_REQUIRED' && (
              <button type="button" className="text-button" disabled={busy} onClick={() => openVideoModal('file')}>
                <Upload size={14} />Tải tệp video lên
              </button>
            )}
            <button type="button" className="text-button" disabled={busy} onClick={() => retryAction.current?.()}><RefreshCw size={14} />Thử lại</button>
            <button type="button" className="text-button" onClick={() => setModal('preferences')}>Sửa điều kiện</button>
          </div>
        </div>}
      </div>

      <div className="composer-area">
        {!lastPlan && <div className={`chat-readiness-bar${canSubmit ? ' ready' : ''}`}>
          <div className="chat-readiness-head">
            <div className="chat-readiness-left">
              <span>{canSubmit ? 'Đã đủ điều kiện' : 'Tiến trình điều kiện'}</span>
              <strong>{completeFacts}/{facts.length}</strong>
              <button type="button" className="text-button" disabled={busy} onClick={() => setModal('preferences')}>
                Chỉnh
              </button>
            </div>
            {canSubmit && <button type="button" className="chat-readiness-cta" disabled={busy} onClick={triggerReplan}>
              <Compass size={14} />Tạo lịch
            </button>}
          </div>
          <div className="chat-readiness-track" aria-label={`Đã ghi nhận ${completeFacts} trên ${facts.length} điều kiện`}>
            {facts.map((_, i) => <span key={i} className={i < completeFacts ? 'done' : ''} />)}
          </div>
        </div>}
        {!busy && field === 'maxOneWayKm' && <div className="composer-distance" aria-live="polite">
          {routeRange.pending ? 'Đang đo tuyến đường đến đích…' : routeRange.error || (routeRange.minimum === null ? '' :
            'Tuyến trực tiếp ' + km(routeRange.minimum) + ' km' + (routeRange.distance?.source === 'fixture' ? ' · MOCK' : '') + '.')}
          {routeRange.error && <button type="button" className="text-button" onClick={routeRange.retry}>Thử đo lại</button>}
        </div>}
        {!busy && <div className="suggestions">{visibleSuggestions.map(s => <button key={s} onClick={() => {
          if (!lastPlan && field === null) setSuggestions(prev => prev.filter(item => item !== s))
          send(s)
        }}>{s}</button>)}
          {draft.travelMode && draft.travelMode !== 'WALK' && draft.transport && draft.transport.method !== 'self' &&
            <button type="button" onClick={() => setModal('preferences')}>Nhập giá xe</button>}
        </div>}
        {video && <div className="attachment"><FileVideo size={15} /><span>{video.name} · {(video.size / 1024 / 1024).toFixed(1)} MB</span><button disabled={busy} className="icon-button" aria-label="Bỏ video đính kèm" onClick={() => setVideo(null)}><X size={15} /></button></div>}
        {sourceLink && <div className="attachment"><Link2 size={15} />{sourcePlatform && <span className={`platform-badge ${sourcePlatform.badgeClass}`}>{sourcePlatform.platform}</span>}<span>{sourcePlatform?.host || sourceLink}</span><button disabled={busy} className="icon-button" aria-label="Bỏ link video" onClick={() => setSourceLink('')}><X size={15} /></button></div>}
        <form className="composer" onSubmit={e => { e.preventDefault(); send() }}>
          <textarea ref={chatInputRef} aria-label="Tin nhắn cho VIBE2VN" placeholder={lastPlan ? 'Nhắn để chỉnh lịch trình (ví dụ: thêm bar đêm, đổi sang ô tô)…' : field === 'origin' ? 'Mình xuất phát từ…' : 'Hỏi hoặc mô tả chuyến đi bạn muốn…'} value={input} maxLength={2000} disabled={busy} onChange={e => setInput(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send() } }} rows={2} />
          <div className="composer-toolbar">
            <div className="composer-attach">
              <button className="text-button" type="button" disabled={busy} onClick={() => fileInput.current?.click()}><Paperclip size={16} />Tệp video</button>
              <button className="text-button add-video-link" type="button" disabled={busy} onClick={() => { setLinkInput(sourceLink); setLinkError(''); setModal('video-link') }}><Link2 size={16} />Link video</button>
            </div>
            <div className="composer-submit">
              <span>{input.length}/2000</span>
              <button className="send-button" type="submit" aria-label="Gửi tin nhắn" disabled={busy || !input.trim()}><Send size={16} /></button>
            </div>
          </div>
        </form>
        <p className="composer-note">{status?.demo ? 'Đang dùng dữ liệu mẫu; không phải kết quả truy vấn trực tiếp.' : 'Giá và giờ hoạt động có thể thay đổi. Kiểm tra nguồn trước khi đi.'}</p>
      </div>
    </section>

    <main className="layla-right-pane" aria-label={activePlan ? 'Không gian lịch trình và bản đồ' : 'Khám phá hành trình'}>
      {activePlan && activePlan !== lastPlan && lastPlan && (
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, padding: '8px 16px', background: '#fef3c7', borderBottom: '1px solid #fde68a', fontSize: 13, color: '#92400e', flexShrink: 0 }}>
          <span>Đang xem lại bản cũ <strong>V{activePlan.itineraryVersion}</strong> (chỉ xem)</span>
          <button type="button" className="text-button" style={{ fontWeight: 600, color: '#0f766e' }} onClick={() => setViewVersion(null)}>
            Về bản mới nhất V{lastPlan.itineraryVersion}
          </button>
        </div>
      )}
      {activePlan ? <Results
        plan={activePlan}
        disabled={busy}
        historical={activePlan !== lastPlan}
        onAction={replan}
        onEditPreferences={() => setModal('preferences')}
        onReplan={completeDraft ? triggerReplan : undefined}
        ticketPanel={<IntercityBooking {...activePlan.preferences} lookup={ticketLookup} onLookup={setTicketLookup} />}
      /> : <div className="layla-discovery">
        <div className="layla-discovery-head">
          <div className="layla-discovery-toprow">
            <span className="layla-discovery-eyebrow">Gợi ý cho bạn</span>
            <div className="layla-discovery-status">
              <span className="layla-facts-count">Đã ghi nhận <strong>{completeFacts}/{facts.length}</strong> điều kiện chuyến đi</span>
              {status?.demo && <button type="button" className="layla-btn-ghost" disabled={busy} onClick={useSample}>
                <Compass size={13} />Mẫu
              </button>}
              <button type="button" className="layla-btn-ghost" disabled={busy} onClick={() => setModal('preferences')}>
                <Settings2 size={13} />Chỉnh điều kiện
              </button>
            </div>
          </div>
          <h1>Từ cảm hứng video đến lịch trình thực tế</h1>
          <p>Chọn nhanh một hành trình bên dưới hoặc trò chuyện với trợ lý bên trái để cá nhân hóa từng điểm dừng, giờ mở cửa và tuyến đường.</p>
        </div>

        <article className="layla-video-hero-card">
          <img
            src="https://images.unsplash.com/photo-1488646953014-85cb44e25828?auto=format&fit=crop&w=1400&q=80"
            alt="Lên kế hoạch từ video du lịch"
          />
          <div className="layla-video-hero-scrim" />
          <div className="layla-video-hero-copy">
            <span className="layla-photo-tag">Video DNA</span>
            <h2>Gửi video cảm hứng của bạn</h2>
            <p>Dán link YouTube, TikTok, Instagram, Facebook hoặc tải video MP4/MOV/WebM — AI sẽ trích xuất từng địa điểm &amp; trải nghiệm để dựng lịch trình thực tế.</p>
            <div className="layla-photo-chips"><span>YouTube</span><span>TikTok</span><span>Instagram</span><span>Facebook</span><span>MP4 / MOV</span></div>
          </div>
          <div className="layla-video-hero-actions">
            <button type="button" className="layla-photo-cta" disabled={busy} onClick={() => openVideoModal('file')}>
              <Upload size={14} />Tải video lên
            </button>
            <button type="button" className="layla-photo-ghost" disabled={busy} onClick={() => openVideoModal('link')}>
              <Link2 size={14} />Dán link video
            </button>
          </div>
        </article>

        <div className="layla-discovery-grid">
          {DESTINATION_TEMPLATES.map(item => (
            <article className="layla-photo-card fallback-dalat" key={item.id}>
              <img src={item.image} alt={item.alt} loading="lazy" />
              <div className="layla-photo-scrim" />
              <div className="layla-photo-top">
                <span className="layla-photo-tag">{item.tag}</span>
              </div>
              <div className="layla-photo-bottom">
                <h2>{item.title}</h2>
                <div className="layla-photo-reveal">
                  <div className="layla-photo-reveal-inner">
                    <p>{item.summary}</p>
                    <div className="layla-photo-chips">
                      {item.chips.map(chip => <span key={chip}>{chip}</span>)}
                    </div>
                    <button type="button" className="layla-photo-cta" disabled={busy} onClick={() => {
                      setInput(item.prompt)
                      setMobileView('chat')
                      setTimeout(() => chatInputRef.current?.focus(), 0)
                    }}>
                      {item.cta}
                    </button>
                  </div>
                </div>
              </div>
            </article>
          ))}
        </div>
      </div>}
    </main>

    <input ref={fileInput} className="visually-hidden" type="file" accept="video/mp4,video/webm,video/quicktime" aria-label="Chọn video cảm hứng" onChange={e => { attach(e.target.files?.[0]); e.target.value = '' }} />
    {modal === 'video-link' && <Modal title="Video cảm hứng" onClose={() => setModal(null)}>
      <div className="video-modal-tabs" role="tablist" aria-label="Cách gửi video">
        <button type="button" role="tab" aria-selected={videoModalTab === 'link'}
          onClick={() => { setVideoModalTab('link'); setFileError('') }}>
          <Link2 size={14} />Nhập link video
        </button>
        <button type="button" role="tab" aria-selected={videoModalTab === 'file'}
          onClick={() => { setVideoModalTab('file'); setLinkError('') }}>
          <Upload size={14} />Tải video lên
        </button>
      </div>

      {videoModalTab === 'link' ? <form onSubmit={event => { event.preventDefault(); attachLink(linkInput) }}>
        <label>URL video<input type="url" required maxLength={2048} placeholder="https://www.youtube.com/... hoặc https://www.tiktok.com/..." value={linkInput} onChange={event => setLinkInput(event.target.value)} /></label>
        {linkPreviewPlatform && (
          <p className="video-platform-hint">
            <span className={`platform-badge ${linkPreviewPlatform.badgeClass}`}>{linkPreviewPlatform.platform}</span>
            <span>{linkPreviewPlatform.note}</span>
          </p>
        )}
        <p className="muted">{youtubeAvailable
          ? 'Hỗ trợ trực tiếp YouTube/Shorts, TikTok (metadata công khai oEmbed), link MP4/MOV/WebM; Instagram/Facebook dùng connector hoặc tải tệp video gốc.'
          : 'Hỗ trợ TikTok (metadata công khai oEmbed) và link trực tiếp tới MP4, MOV hoặc WebM. Các link mạng xã hội khác dùng connector hoặc tải tệp lên.'}</p>
        {linkError && <p className="error-text" role="alert">{linkError}</p>}
        <button className="primary" type="submit">Dùng link này</button>
      </form> : <div className="video-upload-panel">
        <div
          className="video-dropzone"
          role="button"
          tabIndex={0}
          onClick={() => fileInput.current?.click()}
          onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.current?.click() } }}
          onDragOver={e => e.preventDefault()}
          onDrop={e => { e.preventDefault(); attach(e.dataTransfer.files?.[0]) }}
        >
          <Upload size={26} strokeWidth={1.6} />
          <strong>{video ? video.name : 'Chọn tệp video hoặc kéo thả vào đây'}</strong>
          <span>{video ? `${(video.size / 1024 / 1024).toFixed(1)} MB · Bấm để chọn tệp khác` : 'Hỗ trợ MP4, MOV, WebM · tối đa 50 MB'}</span>
        </div>
        {fileError && <p className="error-text" role="alert">{fileError}</p>}
      </div>}
    </Modal>}
    {modal === 'preferences'  && <Modal title="Điều kiện chuyến đi" onClose={() => setModal(null)}><Preferences value={draft} disabled={busy} onSave={savePreferences} /></Modal>}
    {modal === 'tickets' && <Modal title="Gợi ý vé" onClose={() => setModal(null)}>
      <IntercityBooking {...draft} lookup={ticketLookup} onLookup={setTicketLookup} />
    </Modal>}
    {modal === 'sources' && <Modal title="Nguồn dữ liệu" onClose={() => setModal(null)}><p>{status?.demo ? 'Đang ở chế độ MOCK. Video không được phân tích thật, các địa điểm, giá, giờ và tuyến là dữ liệu giả lập để thử nghiệm.' : 'Các khóa API được cấu hình ở backend. Trạng thái “đã cấu hình” chưa xác nhận billing, quota hay vùng phủ.'}</p>{statusError && <p role="alert">Chưa kết nối được backend.</p>}<ul className="providers">{status?.providers.map(p => <li key={p.provider}><strong>{p.provider}</strong><span>{p.status}</span><p>{p.message}</p></li>)}</ul><button className="text-button" onClick={() => void loadStatus()}><RefreshCw size={16} />Kiểm tra lại</button></Modal>}
    {modal === 'help' && <Modal title="Cùng lên kế hoạch" onClose={() => setModal(null)}><ol className="help-list"><li>Dán link YouTube công khai hoặc gửi video MP4, MOV hay WebM qua tệp hoặc link HTTPS trực tiếp. Tệp tối đa 50 MB và 3 giờ.</li><li>Trả lời lần lượt về nơi xuất phát, vùng đến, ngày giờ, phương tiện, phạm vi, ngân sách và số người. Có thể sửa tất cả trong Điều kiện chuyến đi.</li><li>Bấm Tạo lịch ở góc trên bên phải. Xem lịch theo giờ, bản đồ và nguồn dữ liệu.</li><li>Nhắn “đổi sang xe máy”, “đổi sang ô tô”, “tính lại lịch”, hoặc khóa/bỏ điểm ở lịch hiện tại.</li></ol><p>Chat đang dùng hướng dẫn theo từng trường và một số câu lệnh xác định. Mong muốn phức tạp, điểm bắt buộc và điểm tránh nên điền rõ ở phần điều kiện.</p><p>Trong chế độ mẫu, chỉ hỗ trợ TP.HCM → Vũng Tàu. Không có database; tải JSON nếu muốn giữ lịch trước khi đóng trang.</p></Modal>}
    {modal === 'new' && <Modal title="Bắt đầu cuộc trò chuyện mới?" onClose={() => setModal(null)}><p>Nội dung hiện tại chỉ nằm trong phiên này. Tải lịch trình trước nếu bạn muốn giữ lại.</p><div className="dialog-actions">{lastPlan && <button onClick={downloadPlan}>Tải lịch hiện tại</button>}<button className="primary" onClick={() => { setDraft(emptyDraft()); setMessages(initialMessages()); setVersions([]); setTicketLookup(null); setViewVersion(null); setField('origin'); setSuggestions(['TP.HCM', 'Hà Nội', 'Đà Nẵng']); setVideo(null); setSourceLink(''); setPlannedVideo(null); setPlannedLink(''); setInput(''); setError(null); setModal(null); retryAction.current = null }}>Bắt đầu mới</button></div></Modal>}
  </div>
}
