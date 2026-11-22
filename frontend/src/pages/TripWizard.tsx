import { useEffect, useRef, useState } from 'react'
import { CircleHelp, FileVideo, MapPin, Menu, MessageSquare, Paperclip, Plus, Send, Settings2, X, Compass, CalendarDays, Car, Wallet, Users, Route, Check, LoaderCircle, RefreshCw, Download, History } from 'lucide-react'
import type { Draft, Message, Plan, Preferences as PreferenceValues, Providers, ChatField, ReplanAction } from '../types'
import { api, ApiError } from '../api/client'
import { emptyDraft, sampleDraft, ready, modeName, date, money } from '../state'
import { Preferences } from '../components/Preferences'
import { Modal } from '../components/Modal'
import { Results } from './Results'

function Mark({ small = false }: { small?: boolean }) {
  return <svg width={small ? 24 : 32} height={small ? 24 : 32} viewBox="0 0 32 32" fill="none" aria-hidden="true"><path d="M5 7l11 20L27 7" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"/><path d="M11 7l5 9 5-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"/></svg>
}
const initialMessage = (): Message => ({ id: crypto.randomUUID(), role: 'assistant', text: 'Mình sẽ cùng bạn biến cảm hứng từ video thành một chuyến đi có thể thực hiện. Bạn gửi video, rồi cho mình biết: bạn sẽ xuất phát từ đâu?' })

export default function TripWizard() {
  const [draft, setDraft] = useState<Draft>(emptyDraft)
  const [messages, setMessages] = useState<Message[]>([initialMessage()])
  const [field, setField] = useState<ChatField>('origin')
  const [suggestions, setSuggestions] = useState(['TP.HCM', 'Hà Nội', 'Đà Nẵng'])
  const [input, setInput] = useState('')
  const [video, setVideo] = useState<File | null>(null)
  const [videoUrl, setVideoUrl] = useState('')
  const [status, setStatus] = useState<Providers | null>(null)
  const [statusError, setStatusError] = useState(false)
  const [busy, setBusy] = useState(false)
  const [busyText, setBusyText] = useState('')
  const [error, setError] = useState<ApiError | null>(null)
  const [versions, setVersions] = useState<Plan[]>([])
  const [modal, setModal] = useState<'preferences' | 'sources' | 'help' | 'new' | null>(null)
  const [navOpen, setNavOpen] = useState(false)
  const [contextOpen, setContextOpen] = useState(false)
  const [viewVersion, setViewVersion] = useState<Plan | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const log = useRef<HTMLDivElement>(null)
  const active = useRef<AbortController | null>(null)
  const retryAction = useRef<(() => void) | null>(null)
  const lastPlan = versions.at(-1)

  function add(role: Message['role'], text: string, plan?: Plan) { setMessages(prev => [...prev, { id: crypto.randomUUID(), role, text, plan }]) }
  async function loadStatus() { try { setStatus(await api.status()); setStatusError(false) } catch { setStatusError(true) } }
  useEffect(() => { void loadStatus(); return () => active.current?.abort() }, [])
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight, behavior: 'instant' }) }, [messages, busy, error])
  useEffect(() => { if (!video) { setVideoUrl(''); return } const url = URL.createObjectURL(video); setVideoUrl(url); return () => URL.revokeObjectURL(url) }, [video])

  async function run(task: (signal: AbortSignal) => Promise<void>, text: string, retry: () => void) {
    if (active.current) return
    const controller = new AbortController(); active.current = controller
    setBusy(true); setBusyText(text); setError(null); retryAction.current = retry
    try { await task(controller.signal) }
    catch (err) { if (!(err instanceof DOMException && err.name === 'AbortError')) setError(err instanceof ApiError ? err : new ApiError(err instanceof Error ? err.message : 'Yêu cầu chưa hoàn tất.')) }
    finally { active.current = null; setBusy(false) }
  }
  function acceptPlan(plan: Plan) {
    setVersions(prev => [...prev, plan]); setDraft(plan.preferences); setSuggestions(['Đổi sang xe máy', 'Tính lại lịch'])
    add('assistant', plan.itineraryVersion === 1 ? 'Mình đã dựng lịch từ những điều kiện bạn cung cấp. Bạn xem giờ ghé, tuyến đi và các thông tin cần xác nhận bên dưới nhé.' : `Đây là lịch V${plan.itineraryVersion}. Mình đã tính lại các chặng và kiểm tra điều kiện; xem phần Nguồn & kiểm tra để so sánh thay đổi.`, plan)
  }
  function generate(prefs: PreferenceValues = draft as PreferenceValues, attached = video) {
    if (!ready(prefs)) { setError(new ApiError('Cần đủ điểm xuất phát, vùng đến, ngày giờ, số ngày, phương tiện, phạm vi, ngân sách và số người.')); return }
    if (!attached && !prefs.useDemoVideo) { setError(new ApiError('Đính kèm video trước khi tạo lịch, hoặc chọn chuyến đi mẫu nếu đang ở chế độ demo.')); fileInput.current?.click(); return }
    void run(async signal => { acceptPlan(await api.generate(prefs, attached, signal)) }, status?.demo ? 'Đang lập và kiểm tra lịch minh họa…' : 'Đang phân tích video, tìm địa điểm và kiểm tra lịch trình…', () => generate(prefs, attached))
  }
  function replan(action: ReplanAction) {
    if (!lastPlan) return
    void run(async signal => { acceptPlan(await api.replan(lastPlan, action, signal)) }, 'Đang kiểm tra lại tuyến đường và giờ mở cửa…', () => replan(action))
  }
  function send(text = input, echo = true) {
    if (!text.trim() || busy) return
    if (echo) { add('user', text.trim()); setInput('') }
    void run(async signal => {
      const reply = await api.chat(text.trim(), draft, field, !!lastPlan, signal)
      setDraft(reply.draft); setField(reply.nextField); setSuggestions(reply.suggestions)
      add('assistant', reply.reply)
      if (reply.replanAction && lastPlan) acceptPlan(await api.replan(lastPlan, reply.replanAction, signal))
    }, 'Đang đọc mong muốn của bạn…', () => send(text, false))
  }
  function useSample() {
    const sample = sampleDraft(); setDraft(sample); setField(null); setVideo(null)
    add('user', 'Cho mình xem lịch trình mẫu: TP.HCM → Vũng Tàu, 1 ngày, 2 người, ô tô, 150 km, ngân sách 1,5 triệu. Dùng dữ liệu giả lập.')
    generate(sample, null)
  }
  function attach(file: File | undefined) {
    if (!file) return
    if (!['video/mp4', 'video/webm', 'video/quicktime'].includes(file.type) || file.size > 50 * 1024 * 1024) { setError(new ApiError('Chọn video MP4, MOV hoặc WebM, tối đa 50 MB và 180 giây.')); return }
    setVideo(file); setDraft(prev => ({ ...prev, useDemoVideo: false })); setError(null)
    add('user', `Đã đính kèm video: ${file.name}`)
    add('assistant', status?.demo ? 'Mình đã nhận video. Hiện đang ở chế độ MOCK nên DNA sẽ là dữ liệu mẫu, chưa phân tích nội dung video thật. Bạn tiếp tục bổ sung điều kiện chuyến đi nhé.' : 'Video đã sẵn sàng. Mình sẽ phân tích khi bạn đã cung cấp đủ điều kiện và bấm tạo lịch.')
  }
  const facts = [
    { icon: MapPin, label: 'Xuất phát', value: draft.origin }, { icon: Compass, label: 'Khu vực', value: draft.region },
    { icon: CalendarDays, label: 'Khởi hành', value: draft.startAt ? date(draft.startAt) + ' · ' + new Date(draft.startAt).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Ho_Chi_Minh' }) : null },
    { icon: Car, label: 'Phương tiện', value: draft.travelMode ? modeName[draft.travelMode] : null },
    { icon: Route, label: 'Phạm vi một chiều', value: draft.maxOneWayKm ? `${draft.maxOneWayKm} km` : null },
    { icon: Wallet, label: 'Ngân sách cả nhóm', value: draft.budgetVnd ? money(draft.budgetVnd) : null },
    { icon: Users, label: 'Số người / số ngày', value: draft.travelers && draft.days ? `${draft.travelers} người · ${draft.days} ngày` : null },
  ]
  const completeFacts = facts.filter(f => f.value).length
  function savePreferences(value: Draft) {
    setDraft(value); setModal(null)
    const missing = (['origin', 'region', 'startAt', 'days', 'travelMode', 'maxOneWayKm', 'budgetVnd', 'travelers'] as const).find(key => value[key] === null || value[key] === '')
    setField(missing ?? null)
    add('assistant', 'Đã cập nhật điều kiện chuyến đi. Bấm Tạo lịch từ cuộc trò chuyện để áp dụng các điều kiện này vào một lịch mới.')
  }
  function downloadPlan() {
    if (!lastPlan) return
    const exported = lastPlan.dataStatus === 'fixture' ? lastPlan : { preferences: lastPlan.preferences, placeIds: lastPlan.days.flatMap(day => day.stops.map(stop => stop.place.canonicalId)) }
    const blob = new Blob([JSON.stringify(exported, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = `vibe2vn-${lastPlan.dataStatus === 'fixture' ? 'demo' : 'preferences'}-v${lastPlan.itineraryVersion}.json`; link.click(); URL.revokeObjectURL(url)
  }
  return <div className="app-shell">
    <aside className={`sidebar ${navOpen ? 'open' : ''}`} aria-label="Điều hướng">
      <a className="brand" href="#" onClick={e => { e.preventDefault(); setNavOpen(false); log.current?.scrollTo({ top: 0 }) }}><Mark /><span>VIBE2VN</span></a>
      <button className="new-chat" disabled={busy} onClick={() => { setModal('new'); setNavOpen(false) }}><Plus size={17} />Cuộc trò chuyện mới</button>
      <div className="nav-group"><span>Chuyến đi của bạn</span><button title={draft.region ? `Khám phá ${draft.region}` : 'Cuộc trò chuyện hiện tại'} className="nav-item selected" onClick={() => { setNavOpen(false); log.current?.scrollTo({ top: log.current.scrollHeight }) }}><MessageSquare size={17} /><span>{draft.region ? `Khám phá ${draft.region}` : 'Cuộc trò chuyện hiện tại'}</span></button></div>
      {versions.length > 0 && <div className="nav-group"><span>Các phiên bản lịch trình</span>{versions.map((p, i) => <button className="nav-item" key={i} onClick={() => { setViewVersion(p); setNavOpen(false) }}><History size={16} /><span>V{p.itineraryVersion} · {modeName[p.preferences.travelMode]}</span></button>)}</div>}
      <div className="sidebar-bottom"><p>Lấy cảm hứng từ video.<br />Lên đường với một kế hoạch.</p><button className="nav-item" onClick={() => setModal('sources')}><Settings2 size={17} />Nguồn dữ liệu</button><button className="nav-item" onClick={() => setModal('help')}><CircleHelp size={17} />Cách sử dụng</button><span className="session-note">Cuộc trò chuyện chỉ nằm trong phiên này.</span></div>
    </aside>
    {navOpen && <button className="nav-scrim" aria-label="Đóng menu" onClick={() => setNavOpen(false)} />}
    <div className="workspace">
      <header className="topbar"><div><button className="icon-button mobile-menu" aria-label="Mở menu" onClick={() => setNavOpen(true)}><Menu size={21} /></button><span>Không gian chuyến đi</span><span className="topbar-divider">/</span><strong>Trò chuyện</strong></div><button className="source-button" onClick={() => setModal('sources')}>{statusError ? 'Chưa kết nối backend' : !status ? 'Đang kiểm tra kết nối' : status.demo ? 'Chế độ mẫu · MOCK' : 'Nguồn API · xem trạng thái'}<Settings2 size={14} /></button></header>
      <main className="sheet">
        <section className="chat-pane" aria-label="Trò chuyện với VIBE2VN">
          <div className="chat-heading"><div><h1>Trợ lý chuyến đi</h1><p>Video của bạn. Hành trình theo cách bạn thích.</p></div><button className="icon-button context-toggle" aria-label="Xem điều kiện chuyến đi" onClick={() => setContextOpen(!contextOpen)}><Settings2 size={19} /></button></div>
          <div className="chat-log" ref={log} tabIndex={0} role="log" aria-live="polite" aria-relevant="additions" aria-label="Nội dung cuộc trò chuyện">
            {messages.length === 1 && <div className="welcome"><div className="welcome-mark"><Mark /></div><h2>Từ video đến chuyến đi.</h2><p>Một góc biển, một quán nhỏ, một cảm giác muốn lên đường. Gửi cảm hứng, mình cùng lên kế hoạch.</p><div className="starter-actions"><button disabled={busy} onClick={() => fileInput.current?.click()}><FileVideo size={18} /><span>Gửi video của bạn<small>MP4, MOV, WebM · tối đa 50 MB</small></span><Plus size={16} /></button>{status?.demo && <button disabled={busy} onClick={useSample}><Compass size={18} /><span>Thử chuyến đi mẫu<small>TP.HCM → Vũng Tàu · dữ liệu MOCK</small></span><Plus size={16} /></button>}</div></div>}
            {messages.map(message => <div className={`message ${message.role}`} key={message.id}>{message.role === 'assistant' && <div className="assistant-mark"><Mark small /></div>}<div className="message-content">{message.role === 'assistant' && <span className="sender">VIBE2VN</span>}<p className="message-text">{message.text}</p>{message.plan && <Results plan={message.plan} disabled={busy} historical={message.plan !== lastPlan} onAction={replan} />}</div></div>)}
            {busy && <div className="busy" role="status"><LoaderCircle size={17} className="spinner" /><span>{busyText}</span></div>}
            {error && <div className="error-box" role="alert"><strong>{error.message}</strong>{error.details.length > 0 && <details><summary>Chi tiết cần kiểm tra</summary><pre>{JSON.stringify(error.details, null, 2)}</pre></details>}<div><button className="text-button" disabled={busy} onClick={() => retryAction.current?.()}><RefreshCw size={14} />Thử lại</button><button className="text-button" onClick={() => setModal('preferences')}>Sửa điều kiện</button></div></div>}
          </div>
          <div className="composer-area">
            {!busy && <div className="suggestions">{suggestions.map(s => <button key={s} onClick={() => send(s)}>{s}</button>)}</div>}
            {ready(draft) && !busy && <button className="create-plan" onClick={() => generate()}>{lastPlan ? 'Tạo lịch mới theo điều kiện hiện tại' : 'Tạo lịch từ cuộc trò chuyện'}<Compass size={16} /></button>}
            {video && <div className="attachment"><FileVideo size={15} /><span>{video.name} · {(video.size / 1024 / 1024).toFixed(1)} MB</span><button disabled={busy} className="icon-button" aria-label="Bỏ video đính kèm" onClick={() => setVideo(null)}><X size={15} /></button></div>}
            <form className="composer" onSubmit={e => { e.preventDefault(); send() }}><textarea aria-label="Tin nhắn cho VIBE2VN" placeholder={lastPlan ? 'Ví dụ: đổi sang xe máy…' : field === 'origin' ? 'Mình xuất phát từ…' : 'Nhắn cho VIBE2VN…'} value={input} maxLength={2000} disabled={busy} onChange={e => setInput(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send() } }} rows={2} /><div className="composer-toolbar"><button className="text-button" type="button" disabled={busy} onClick={() => fileInput.current?.click()}><Paperclip size={17} />Đính kèm video</button><div><span>{input.length}/2000</span><button className="send-button" type="submit" aria-label="Gửi tin nhắn" disabled={busy || !input.trim()}><Send size={17} /></button></div></div></form>
            <p className="composer-note">{status?.demo ? 'Đang dùng dữ liệu mẫu; không phải kết quả truy vấn trực tiếp.' : 'Giá và giờ hoạt động có thể thay đổi. Kiểm tra nguồn trước khi đi.'}</p>
          </div>
        </section>
        <aside className={`trip-context ${contextOpen ? 'expanded' : ''}`} aria-label="Tóm tắt chuyến đi"><div className="context-heading"><h2>Điều kiện chuyến đi</h2><button className="icon-button" aria-label="Chỉnh điều kiện chuyến đi" disabled={busy} onClick={() => setModal('preferences')}><Settings2 size={16} /></button></div><p className="muted context-intro">{completeFacts === facts.length ? 'Đã đủ thông tin để tìm lịch phù hợp.' : 'Mình sẽ ghi lại khi bạn trò chuyện.'}</p><div className="context-progress" aria-label={`Đã có ${completeFacts} trên ${facts.length} nhóm điều kiện`}>{facts.map((f, i) => <span key={i} className={f.value ? 'done' : ''} />)}</div><dl className="facts">{facts.map(({ icon: Icon, label, value }) => <div key={label}><dt><Icon size={16} />{label}</dt><dd className={value ? '' : 'missing'}>{value || 'Chưa cung cấp'}</dd></div>)}</dl>
          <div className="video-summary"><h3>Video cảm hứng</h3>{videoUrl ? <video src={videoUrl} controls preload="metadata" aria-label="Video cảm hứng đã chọn" /> : <button className="video-empty" disabled={busy} onClick={() => fileInput.current?.click()}><FileVideo size={22} /><span>{draft.useDemoVideo ? 'Đang dùng DNA minh họa' : 'Thêm một video bạn thích'}</span></button>}</div>
          {draft.wishes && <div className="wishes-summary"><h3>Mong muốn của bạn</h3><p>{draft.wishes}</p></div>}
          <div className="context-foot"><Check size={15} /><p>Kiểm tra quãng đường, giờ mở cửa và thời gian ghé trước khi chốt lịch.</p></div>{lastPlan && <button className="text-button" onClick={downloadPlan}><Download size={15} />Tải lịch trình JSON</button>}
        </aside>
      </main>
    </div>
    <input ref={fileInput} className="visually-hidden" type="file" accept="video/mp4,video/webm,video/quicktime" aria-label="Chọn video cảm hứng" onChange={e => { attach(e.target.files?.[0]); e.target.value = '' }} />
    {modal === 'preferences' && <Modal title="Điều kiện chuyến đi" onClose={() => setModal(null)}><Preferences value={draft} disabled={busy} onSave={savePreferences} /></Modal>}
    {modal === 'sources' && <Modal title="Nguồn dữ liệu" onClose={() => setModal(null)}><p>{status?.demo ? 'Đang ở chế độ MOCK. Video không được phân tích thật, các địa điểm, giá, giờ và tuyến là dữ liệu giả lập để thử nghiệm.' : 'Các khóa API được cấu hình ở backend. Trạng thái “đã cấu hình” chưa xác nhận billing, quota hay vùng phủ.'}</p>{statusError && <p role="alert">Chưa kết nối được backend.</p>}<ul className="providers">{status?.providers.map(p => <li key={p.provider}><strong>{p.provider}</strong><span>{p.status}</span><p>{p.message}</p></li>)}</ul><button className="text-button" onClick={() => void loadStatus()}><RefreshCw size={16} />Kiểm tra lại</button></Modal>}
    {modal === 'help' && <Modal title="Cùng lên kế hoạch" onClose={() => setModal(null)}><ol className="help-list"><li>Gửi một video MP4, MOV hoặc WebM, tối đa 50 MB và 180 giây.</li><li>Trả lời lần lượt về nơi xuất phát, vùng đến, ngày giờ, phương tiện, phạm vi, ngân sách và số người. Có thể sửa tất cả trong Điều kiện chuyến đi.</li><li>Bấm Tạo lịch từ cuộc trò chuyện. Xem timeline, thông tin bản đồ và nguồn kiểm chứng.</li><li>Nhắn “đổi sang xe máy”, “đổi sang ô tô”, “tính lại lịch”, hoặc khóa/bỏ điểm ở lịch hiện tại.</li></ol><p>Chat đang dùng hướng dẫn theo từng trường và một số câu lệnh xác định. Mong muốn phức tạp, điểm bắt buộc và điểm tránh nên điền rõ trong điều kiện.</p><p>Trong chế độ mẫu, chỉ hỗ trợ TP.HCM → Vũng Tàu. Không có database; tải JSON nếu muốn giữ lịch trước khi đóng trang.</p></Modal>}
    {modal === 'new' && <Modal title="Bắt đầu cuộc trò chuyện mới?" onClose={() => setModal(null)}><p>Nội dung hiện tại chỉ nằm trong phiên này. Tải lịch trình trước nếu bạn muốn giữ lại.</p><div className="dialog-actions">{lastPlan && <button onClick={downloadPlan}>Tải lịch hiện tại</button>}<button className="primary" onClick={() => { setDraft(emptyDraft()); setMessages([initialMessage()]); setVersions([]); setField('origin'); setSuggestions(['TP.HCM', 'Hà Nội', 'Đà Nẵng']); setVideo(null); setInput(''); setError(null); setModal(null); retryAction.current = null }}>Bắt đầu mới</button></div></Modal>}
    {viewVersion && <Modal title={`Lịch trình V${viewVersion.itineraryVersion}`} onClose={() => setViewVersion(null)}><Results plan={viewVersion} onAction={replan} disabled={busy} historical /></Modal>}
  </div>
}
