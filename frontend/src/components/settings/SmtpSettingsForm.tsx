import { useEffect, useState } from 'react'
import { Send } from 'lucide-react'
import { adminApi } from '../../api/auth'

/** Configurazione SMTP per l'invio delle email (verifica, reset password, test).
 *  Estratta da Settings.tsx: visibile solo nella sezione Amministrazione. */
export default function SmtpSettingsForm() {
  const [smtpHost,     setSmtpHost]     = useState('')
  const [smtpPort,     setSmtpPort]     = useState('')
  const [smtpUser,     setSmtpUser]     = useState('')
  const [smtpPassword, setSmtpPassword] = useState('')
  const [smtpFrom,     setSmtpFrom]     = useState('')
  const [smtpTls,      setSmtpTls]      = useState(true)
  const [smtpPasswordSet, setSmtpPasswordSet] = useState(false)
  const [smtpLoading,  setSmtpLoading]  = useState(false)
  const [smtpSaved,    setSmtpSaved]    = useState(false)
  const [smtpTestStatus, setSmtpTestStatus] = useState<'idle' | 'sending' | 'ok' | 'error'>('idle')
  const [smtpTestMessage, setSmtpTestMessage] = useState('')

  useEffect(() => {
    adminApi.getSmtpSettings().then(r => {
      setSmtpHost(r.smtp_host ?? '')
      setSmtpPort(r.smtp_port ? String(r.smtp_port) : '')
      setSmtpUser(r.smtp_user ?? '')
      setSmtpFrom(r.smtp_from ?? '')
      setSmtpTls(r.smtp_tls ?? true)
      setSmtpPasswordSet(r.smtp_password_set)
    }).catch(() => {})
  }, [])

  async function saveSmtpSettings(e: React.FormEvent) {
    e.preventDefault()
    setSmtpLoading(true)
    setSmtpSaved(false)
    try {
      const res = await adminApi.setSmtpSettings({
        smtp_host: smtpHost,
        smtp_port: smtpPort ? Number(smtpPort) : null,
        smtp_user: smtpUser,
        smtp_password: smtpPassword || undefined,
        smtp_from: smtpFrom,
        smtp_tls: smtpTls,
      })
      setSmtpPasswordSet(res.smtp_password_set)
      setSmtpPassword('')
      setSmtpSaved(true)
    } finally {
      setSmtpLoading(false)
    }
  }

  async function testSmtp() {
    setSmtpTestStatus('sending')
    setSmtpTestMessage('')
    try {
      const res = await adminApi.testSmtp()
      setSmtpTestStatus('ok')
      setSmtpTestMessage(res.detail)
    } catch (err: any) {
      setSmtpTestStatus('error')
      setSmtpTestMessage(err?.response?.data?.detail ?? 'Invio non riuscito.')
    }
  }

  return (
    <form onSubmit={saveSmtpSettings} className="space-y-3 pt-3 border-t border-white/10">
      <p className="text-sm font-medium">Invio email (SMTP)</p>
      <div className="grid grid-cols-3 gap-2">
        <div className="col-span-2">
          <label className="block text-xs font-medium text-white/50 mb-1.5">Host</label>
          <input
            type="text"
            value={smtpHost}
            onChange={e => setSmtpHost(e.target.value)}
            placeholder="smtp.esempio.com"
            className="w-full bg-surface-overlay border border-white/10 rounded-xl px-3 py-2.5 text-white placeholder-white/20 text-base focus:outline-none focus:ring-2 focus:ring-brand/60 transition"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-white/50 mb-1.5">Porta</label>
          <input
            type="number"
            value={smtpPort}
            onChange={e => setSmtpPort(e.target.value)}
            placeholder="587"
            className="w-full bg-surface-overlay border border-white/10 rounded-xl px-3 py-2.5 text-white placeholder-white/20 text-base focus:outline-none focus:ring-2 focus:ring-brand/60 transition"
          />
        </div>
      </div>
      <div>
        <label className="block text-xs font-medium text-white/50 mb-1.5">Utente</label>
        <input
          type="text"
          value={smtpUser}
          onChange={e => setSmtpUser(e.target.value)}
          placeholder="utente SMTP"
          className="w-full bg-surface-overlay border border-white/10 rounded-xl px-3 py-2.5 text-white placeholder-white/20 text-base focus:outline-none focus:ring-2 focus:ring-brand/60 transition"
        />
      </div>
      <div>
        <label className="block text-xs font-medium text-white/50 mb-1.5">Password</label>
        <input
          type="password"
          value={smtpPassword}
          onChange={e => setSmtpPassword(e.target.value)}
          placeholder={smtpPasswordSet ? '••••••••' : 'password SMTP'}
          className="w-full bg-surface-overlay border border-white/10 rounded-xl px-3 py-2.5 text-white placeholder-white/20 text-base focus:outline-none focus:ring-2 focus:ring-brand/60 transition"
        />
      </div>
      <div>
        <label className="block text-xs font-medium text-white/50 mb-1.5">Mittente</label>
        <input
          type="text"
          value={smtpFrom}
          onChange={e => setSmtpFrom(e.target.value)}
          placeholder="Moneto <no-reply@esempio.com>"
          className="w-full bg-surface-overlay border border-white/10 rounded-xl px-3 py-2.5 text-white placeholder-white/20 text-base focus:outline-none focus:ring-2 focus:ring-brand/60 transition"
        />
      </div>
      <label className="flex items-center gap-2.5 cursor-pointer select-none">
        <input
          type="checkbox"
          checked={smtpTls}
          onChange={e => setSmtpTls(e.target.checked)}
          className="w-4 h-4 rounded border-white/20 bg-surface-overlay text-brand focus:ring-brand/60 focus:ring-offset-0"
        />
        <span className="text-sm text-white/60">Usa TLS</span>
      </label>

      {smtpSaved && <p className="text-xs text-income">Configurazione salvata.</p>}
      {smtpTestStatus === 'ok' && <p className="text-xs text-income">{smtpTestMessage}</p>}
      {smtpTestStatus === 'error' && <p className="text-xs text-expense">{smtpTestMessage}</p>}

      <div className="flex gap-2">
        <button
          type="button"
          onClick={testSmtp}
          disabled={smtpTestStatus === 'sending'}
          className="flex-1 flex items-center justify-center gap-2 py-2.5 rounded-xl text-sm font-medium text-white/70 hover:bg-white/5 transition disabled:opacity-50"
        >
          <Send size={14} />
          {smtpTestStatus === 'sending' ? 'Invio…' : 'Invia test'}
        </button>
        <button
          type="submit"
          disabled={smtpLoading}
          className="flex-1 py-2.5 rounded-xl text-sm font-semibold bg-brand text-white hover:bg-brand-dark transition disabled:opacity-50"
        >
          Salva
        </button>
      </div>
    </form>
  )
}