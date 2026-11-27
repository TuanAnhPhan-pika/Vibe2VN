import { useEffect, useState } from 'react'
import { CheckCircle2, LockKeyhole, LogOut, RefreshCw, Settings2, Sliders, XCircle } from 'lucide-react'
import { API_BASE } from '../api/client'
import type { Providers } from '../types'

const ADMIN_TOKEN_KEY = 'vibe2vn_admin_token'

interface AdminConfigState {
  demo_provider: boolean
  map_provider: 'goong' | 'geoapify' | 'google'
  require_opening_hours: boolean
  serp_provider: 'serpapi' | 'serper'
  goong_use_serp_enrich: boolean
  vision_provider: 'gemini' | 'openai'
  file_vision_provider: 'groq' | 'gemini' | 'openai'
  chat_provider: 'gemini' | 'groq' | 'rules'
  top_n: number
  keys: {
    goong: number
    geoapify: boolean
    google_maps: boolean
    serpapi: number
    serper: number
    gemini: number
    groq: boolean
    openai: boolean
  }
}

export default function AdminConfig() {
  const [config, setConfig] = useState<AdminConfigState | null>(null)
  const [providers, setProviders] = useState<Providers | null>(null)
  const [token, setToken] = useState(() => sessionStorage.getItem(ADMIN_TOKEN_KEY) ?? '')
  const [loginInput, setLoginInput] = useState('')
  const [needsAuth, setNeedsAuth] = useState(false)
  const [saving, setSaving] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  function authHeaders(tok = token): Record<string, string> {
    return tok ? { 'X-Admin-Token': tok } : {}
  }

  async function loadAll(tok = token) {
    setError('')
    try {
      const [cfgRes, provRes] = await Promise.all([
        fetch(`${API_BASE}/api/admin/config`, { headers: authHeaders(tok) }),
        fetch(`${API_BASE}/api/providers/status`),
      ])
      if (cfgRes.status === 401 || cfgRes.status === 403) {
        setNeedsAuth(true)
        setConfig(null)
        if (tok) {
          sessionStorage.removeItem(ADMIN_TOKEN_KEY)
          setToken('')
          setError('Mật khẩu Admin không đúng hoặc đã hết hạn.')
        }
        return
      }
      if (!cfgRes.ok) throw new Error(`HTTP ${cfgRes.status}`)
      setNeedsAuth(false)
      setConfig(await cfgRes.json())
      if (provRes.ok) setProviders(await provRes.json())
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không kết nối được backend ở cổng 8000.')
    }
  }

  useEffect(() => { void loadAll() }, [])

  async function submitLogin(e: React.FormEvent) {
    e.preventDefault()
    const nextToken = loginInput.trim()
    if (!nextToken) return
    sessionStorage.setItem(ADMIN_TOKEN_KEY, nextToken)
    setToken(nextToken)
    setLoginInput('')
    await loadAll(nextToken)
  }

  function logout() {
    sessionStorage.removeItem(ADMIN_TOKEN_KEY)
    setToken('')
    setConfig(null)
    setNeedsAuth(true)
    setNotice('')
  }

  async function patchConfig(label: string, patch: Partial<AdminConfigState>) {
    setSaving(label)
    setError('')
    setNotice('')
    try {
      const res = await fetch(`${API_BASE}/api/admin/config`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(patch),
      })
      const data = await res.json()
      if (res.status === 401 || res.status === 403) {
        setNeedsAuth(true)
        setConfig(null)
        throw new Error(data?.error?.message || 'Phiên đăng nhập Admin không hợp lệ.')
      }
      if (!res.ok) throw new Error(data?.error?.message || `HTTP ${res.status}`)
      setConfig(data)
      const provRes = await fetch(`${API_BASE}/api/providers/status`)
      if (provRes.ok) setProviders(await provRes.json())
      setNotice(`Đã cập nhật ${label} và ghi vào backend/.env`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không lưu được cấu hình.')
    } finally {
      setSaving(null)
    }
  }

  return (
    <div style={{ height: '100dvh', overflowY: 'auto', WebkitOverflowScrolling: 'touch', overscrollBehavior: 'contain', background: '#f8fafc', color: '#0f172a', padding: '16px 12px 56px', fontFamily: 'IBM Plex Sans, sans-serif' }}>
      <div style={{ maxWidth: 820, margin: '0 auto', display: 'grid', gap: 14 }}>
        <header style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12, background: '#fff', border: '1px solid #e2e8f0', borderRadius: 16, padding: '16px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <Settings2 size={24} color="#0f766e" />
            <div>
              <h1 style={{ margin: 0, fontSize: 20, fontWeight: 600 }}>VIBE2VN · Admin .env Switcher</h1>
              <p style={{ margin: '2px 0 0', fontSize: 13, color: '#475569' }}>Bật tắt cấu hình trực tiếp trên backend/.env (không lộ API key)</p>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <a href="/" style={{ padding: '8px 14px', borderRadius: 10, border: '1px solid #cbd5e1', background: '#fff', color: '#0f172a', textDecoration: 'none', fontSize: 13, fontWeight: 500 }}>
              Mở Chatbot
            </a>
            <button type="button" onClick={() => void loadAll()} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '8px 14px', borderRadius: 10, border: '1px solid #cbd5e1', background: '#fff', cursor: 'pointer', fontSize: 13, fontWeight: 500 }}>
              <RefreshCw size={14} /> Làm mới
            </button>
            {token && (
              <button type="button" onClick={logout} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '8px 14px', borderRadius: 10, border: '1px solid #fecaca', background: '#fff', color: '#991b1b', cursor: 'pointer', fontSize: 13, fontWeight: 500 }}>
                <LogOut size={14} /> Đăng xuất
              </button>
            )}
          </div>
        </header>

        {needsAuth && (
          <form onSubmit={e => void submitLogin(e)} style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 16, padding: 24, display: 'grid', gap: 12, maxWidth: 440 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 600, fontSize: 16 }}>
              <LockKeyhole size={18} color="#0f766e" /> Đăng nhập Quản trị (ADMIN_SECRET)
            </div>
            <p style={{ margin: 0, fontSize: 13, color: '#475569' }}>
              Nhập mật khẩu <code>ADMIN_SECRET</code> đã cấu hình trong <code>backend/.env</code> để mở bảng điều khiển.
            </p>
            <input
              type="password"
              value={loginInput}
              onChange={e => setLoginInput(e.target.value)}
              placeholder="Nhập ADMIN_SECRET..."
              autoFocus
              style={{ padding: '10px 12px', borderRadius: 10, border: '1px solid #cbd5e1', fontSize: 14 }}
            />
            <button type="submit" style={{ padding: '10px 16px', borderRadius: 10, border: '1px solid #0f766e', background: '#0f766e', color: '#fff', cursor: 'pointer', fontSize: 14, fontWeight: 600 }}>
              Mở khóa Admin
            </button>
          </form>
        )}

        {error && (
          <div style={{ background: '#fef2f2', border: '1px solid #fecaca', color: '#991b1b', borderRadius: 12, padding: '12px 16px', fontSize: 14 }}>
            {error}
          </div>
        )}
        {notice && (
          <div style={{ background: '#ecfdf5', border: '1px solid #a7f3d0', color: '#065f46', borderRadius: 12, padding: '12px 16px', fontSize: 14 }}>
            {notice}
          </div>
        )}

        {config && (
          <>
            <section style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 16, padding: 20, display: 'grid', gap: 18 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 600, fontSize: 15 }}>
                <Sliders size={18} color="#0f766e" /> Điều khiển chế độ &amp; nhà cung cấp
              </div>

              <ToggleRow
                title="MAP_PROVIDER (Bản đồ, tìm địa điểm &amp; định tuyến)"
                desc="Chọn nguồn dữ liệu chính: Goong.io (thuần VN, hỗ trợ xe máy), Geoapify (OSM), hoặc Google Maps."
              >
                {(['goong', 'geoapify', 'google'] as const).map(mode => (
                  <ChoiceButton
                    key={mode}
                    active={config.map_provider === mode}
                    disabled={saving !== null}
                    label={mode === 'goong' ? 'Goong.io' : mode === 'geoapify' ? 'Geoapify (OSM)' : 'Google Maps'}
                    onClick={() => void patchConfig('MAP_PROVIDER', { map_provider: mode })}
                  />
                ))}
              </ToggleRow>

              <ToggleRow
                title="DEMO_PROVIDER (Chế độ dữ liệu giả lập MOCK)"
                desc="Tắt (FALSE) để gọi API thật; bật (TRUE) để test nhanh bằng dữ liệu mẫu."
              >
                <ChoiceButton active={!config.demo_provider} disabled={saving !== null} label="FALSE · Live API" onClick={() => void patchConfig('DEMO_PROVIDER', { demo_provider: false })} />
                <ChoiceButton active={config.demo_provider} disabled={saving !== null} label="TRUE · MOCK" onClick={() => void patchConfig('DEMO_PROVIDER', { demo_provider: true })} />
              </ToggleRow>

              <ToggleRow
                title="REQUIRE_OPENING_HOURS (Bắt buộc giờ mở cửa xác minh)"
                desc="FALSE: cho phép dùng khung giờ mặc định 07:00–22:00 khi nguồn thiếu giờ; TRUE: chỉ giữ quán có giờ mở cửa."
              >
                <ChoiceButton active={!config.require_opening_hours} disabled={saving !== null} label="FALSE · Mở rộng quán" onClick={() => void patchConfig('REQUIRE_OPENING_HOURS', { require_opening_hours: false })} />
                <ChoiceButton active={config.require_opening_hours} disabled={saving !== null} label="TRUE · Chặt giờ mở cửa" onClick={() => void patchConfig('REQUIRE_OPENING_HOURS', { require_opening_hours: true })} />
              </ToggleRow>

              <ToggleRow
                title="SERP_PROVIDER (Nguồn bổ sung Google Maps: ảnh, sao, review &amp; giá)"
                desc="Chọn API dùng để tìm/bổ sung dữ liệu Google Maps cho Geoapify và Goong + enrich: SerpApi (tối đa 3 ảnh) hoặc Serper.dev (1 ảnh bìa)."
              >
                <ChoiceButton active={config.serp_provider === 'serpapi'} disabled={saving !== null} label="SerpApi (3 ảnh)" onClick={() => void patchConfig('SERP_PROVIDER', { serp_provider: 'serpapi' })} />
                <ChoiceButton active={config.serp_provider === 'serper'} disabled={saving !== null} label="Serper.dev (1 ảnh)" onClick={() => void patchConfig('SERP_PROVIDER', { serp_provider: 'serper' })} />
              </ToggleRow>

              <ToggleRow
                title={`GOONG_USE_SERP_ENRICH (Bổ sung sao/giá ${config.serp_provider === 'serper' ? 'Serper' : 'SerpApi'} khi dùng Goong)`}
                desc={
                  config.serp_provider === 'serper'
                    ? 'FALSE: chạy thuần 100% Goong.io; TRUE: chạy song song Goong + Serper để gộp pool địa điểm lớn hơn (địa danh VN + ảnh, sao, giờ, review Google Maps).'
                    : 'FALSE: chạy thuần 100% Goong.io (không gọi SerpApi); TRUE: gọi thêm SerpApi để lấy ảnh, rating, review & giá/người.'
                }
              >
                <ChoiceButton active={!config.goong_use_serp_enrich} disabled={saving !== null} label="FALSE · Thuần Goong" onClick={() => void patchConfig('GOONG_USE_SERP_ENRICH', { goong_use_serp_enrich: false })} />
                <ChoiceButton active={config.goong_use_serp_enrich} disabled={saving !== null} label={config.serp_provider === 'serper' ? 'TRUE · Goong + Serper' : 'TRUE · Goong + SerpApi'} onClick={() => void patchConfig('GOONG_USE_SERP_ENRICH', { goong_use_serp_enrich: true })} />
              </ToggleRow>

              <ToggleRow
                title="VISION_PROVIDER (Phân tích link YouTube)"
                desc="Nhà cung cấp chính cho link YouTube công khai."
              >
                {(['gemini', 'openai'] as const).map(v => (
                  <ChoiceButton key={v} active={config.vision_provider === v} disabled={saving !== null} label={v.toUpperCase()} onClick={() => void patchConfig('VISION_PROVIDER', { vision_provider: v })} />
                ))}
              </ToggleRow>

              <ToggleRow
                title="FILE_VISION_PROVIDER (Phân tích tệp MP4 / URL trực tiếp)"
                desc="Model đọc khung hình khi tải tệp video trực tiếp."
              >
                {(['groq', 'gemini', 'openai'] as const).map(v => (
                  <ChoiceButton key={v} active={config.file_vision_provider === v} disabled={saving !== null} label={v.toUpperCase()} onClick={() => void patchConfig('FILE_VISION_PROVIDER', { file_vision_provider: v })} />
                ))}
              </ToggleRow>

              <ToggleRow
                title="CHAT_PROVIDER (Mô hình chatbot hiểu ngữ cảnh)"
                desc="Chọn LLM xử lý hội thoại du lịch (có khóa phạm vi &amp; fallback rules): Gemini, Groq, hoặc chỉ dùng Rules."
              >
                {(['gemini', 'groq', 'rules'] as const).map(v => (
                  <ChoiceButton
                    key={v}
                    active={config.chat_provider === v}
                    disabled={saving !== null}
                    label={v === 'gemini' ? 'Gemini' : v === 'groq' ? 'Groq' : 'Rules (Tắt LLM)'}
                    onClick={() => void patchConfig('CHAT_PROVIDER', { chat_provider: v })}
                  />
                ))}
              </ToggleRow>

              <ToggleRow
                title="TOP_N (Số địa điểm ứng viên đưa vào xếp lịch)"
                desc="Số lượng địa điểm tốt nhất giữ lại cho bộ xếp lịch mỗi lượt."
              >
                {[12, 15, 18, 20].map(n => (
                  <ChoiceButton key={n} active={config.top_n === n} disabled={saving !== null} label={`${n} điểm`} onClick={() => void patchConfig('TOP_N', { top_n: n })} />
                ))}
              </ToggleRow>
            </section>

            <section style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 16, padding: 20, display: 'grid', gap: 12 }}>
              <div style={{ fontWeight: 600, fontSize: 15 }}>Trạng thái API Keys trong backend/.env</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                <KeyBadge label={`GOONG (${config.keys.goong} key)`} ok={config.keys.goong > 0} />
                <KeyBadge label="GEOAPIFY_API_KEY" ok={config.keys.geoapify} />
                <KeyBadge label="GOOGLE_MAPS_API_KEY" ok={config.keys.google_maps} />
                <KeyBadge label={`SERPAPI (${config.keys.serpapi} key)`} ok={config.keys.serpapi > 0} />
                <KeyBadge label={`SERPER (${config.keys.serper} key)`} ok={config.keys.serper > 0} />
                <KeyBadge label={`GEMINI (${config.keys.gemini} key)`} ok={config.keys.gemini > 0} />
                <KeyBadge label="GROQ_API_KEY" ok={config.keys.groq} />
                <KeyBadge label="OPENAI_API_KEY" ok={config.keys.openai} />
              </div>
            </section>

            {providers && (
              <section style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 16, padding: 20, display: 'grid', gap: 10 }}>
                <div style={{ fontWeight: 600, fontSize: 15 }}>Trạng thái /api/providers/status</div>
                <div style={{ display: 'grid', gap: 8 }}>
                  {providers.providers.map(item => (
                    <div key={item.provider} style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 8, padding: '10px 12px', borderRadius: 10, background: '#f8fafc', fontSize: 13 }}>
                      <div style={{ minWidth: 0, flex: '1 1 200px', overflowWrap: 'anywhere' }}>
                        <strong>{item.provider}</strong>
                        <span style={{ color: '#475569', marginLeft: 8 }}>{item.message}</span>
                      </div>
                      <span style={{ padding: '3px 8px', borderRadius: 999, fontSize: 12, fontWeight: 600, whiteSpace: 'nowrap', background: item.status === 'unavailable' || item.status === 'missing_key' ? '#fee2e2' : '#dcfce7', color: item.status === 'unavailable' || item.status === 'missing_key' ? '#991b1b' : '#166534' }}>
                        {item.status}
                      </span>
                    </div>
                  ))}
                </div>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function ToggleRow({ title, desc, children }: { title: string; desc: string; children: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 12, paddingBottom: 14, borderBottom: '1px solid #f1f5f9' }}>
      <div style={{ flex: '1 1 320px' }}>
        <div style={{ fontWeight: 600, fontSize: 14 }}>{title}</div>
        <div style={{ fontSize: 12.5, color: '#64748b', marginTop: 2 }}>{desc}</div>
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>{children}</div>
    </div>
  )
}

function ChoiceButton({ active, disabled, label, onClick }: { active: boolean; disabled: boolean; label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      style={{
        padding: '8px 14px',
        borderRadius: 10,
        border: active ? '1.5px solid #0f766e' : '1px solid #cbd5e1',
        background: active ? '#0f766e' : '#fff',
        color: active ? '#fff' : '#334155',
        fontWeight: active ? 600 : 500,
        fontSize: 13,
        cursor: disabled ? 'wait' : 'pointer',
      }}
    >
      {label}
    </button>
  )
}

function KeyBadge({ label, ok }: { label: string; ok: boolean }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 10px', borderRadius: 999, fontSize: 12.5, fontWeight: 500, background: ok ? '#ecfdf5' : '#f1f5f9', color: ok ? '#065f46' : '#64748b', border: '1px solid ' + (ok ? '#a7f3d0' : '#e2e8f0') }}>
      {ok ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
      {label}
    </span>
  )
}
