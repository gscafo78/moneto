import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import dayjs from 'dayjs'
import 'dayjs/locale/it'
import { AlertTriangle, CheckCircle2, Landmark, RefreshCw, Unlink, X } from 'lucide-react'
import { accountsApi } from '../../api/accounts'
import { enableBankingApi, type BankConnection, type SyncResult } from '../../api/enablebanking'

dayjs.locale('it')

const STATUS_LABEL: Record<string, string> = {
  active: 'Attiva',
  pending: 'In attesa',
  expired: 'Scaduta',
  error: 'Errore',
}

const STATUS_CLASS: Record<string, string> = {
  active: 'bg-income/20 text-income',
  pending: 'bg-white/10 text-white/40',
  expired: 'bg-amber-400/20 text-amber-400',
  error: 'bg-expense/20 text-expense',
}

function formatWhen(iso: string | null): string {
  if (!iso) return '—'
  return dayjs(iso).format('D MMMM YYYY HH:mm')
}

function SyncSummaryRow({ result }: { result: SyncResult }) {
  const parts: string[] = []
  if (result.imported > 0) parts.push(`${result.imported} importate`)
  if (result.aligned > 0) parts.push(`${result.aligned} già inserite (allineate)`)
  if (result.skipped_existing > 0) parts.push(`${result.skipped_existing} già presenti`)
  if (result.skipped_not_booked > 0) parts.push(`${result.skipped_not_booked} non definitive saltate`)
  if (result.skipped_currency > 0) parts.push(`${result.skipped_currency} in altra valuta saltate`)
  if (parts.length === 0) parts.push('nessuna novità')

  return (
    <div className="text-xs space-y-1">
      <p className="text-white/50">Sincronizzazione: {parts.join(' · ')}.</p>
      {result.errors.map((err, i) => (
        <p key={i} className="text-expense/80">{err}</p>
      ))}
    </div>
  )
}

function ConnectionCard({
  connection,
  onDisconnect,
  disconnecting,
}: {
  connection: BankConnection
  onDisconnect: (id: string) => void
  disconnecting: boolean
}) {
  const qc = useQueryClient()
  const [syncResult, setSyncResult] = useState<SyncResult | null>(null)
  const [syncError, setSyncError] = useState('')
  const [confirmDisconnect, setConfirmDisconnect] = useState(false)

  const syncMut = useMutation({
    mutationFn: () => enableBankingApi.sync(connection.id),
    onSuccess: result => {
      setSyncResult(result)
      setSyncError('')
      qc.invalidateQueries({ queryKey: ['transactions'] })
      qc.invalidateQueries({ queryKey: ['accounts'] })
      qc.invalidateQueries({ queryKey: ['stats'] })
      qc.invalidateQueries({ queryKey: ['eb-connections'] })
    },
    onError: (err: any) => {
      setSyncResult(null)
      setSyncError(err?.response?.data?.detail ?? 'Sincronizzazione non riuscita.')
      qc.invalidateQueries({ queryKey: ['eb-connections'] }) // es. stato «Scaduta»
    },
  })

  // Scelta del conto Moneto di destinazione (solo prima della prima sync)
  const choosable = connection.linked_accounts.filter(la => la.can_change_account)
  const { data: accounts = [] } = useQuery({
    queryKey: ['accounts'],
    queryFn: accountsApi.list,
    enabled: choosable.length > 0,
  })
  const setAccountMut = useMutation({
    mutationFn: ({ linkId, accountId }: { linkId: string; accountId: string }) =>
      enableBankingApi.setLinkedAccount(connection.id, linkId, accountId),
    onSuccess: () => {
      setSyncError('')
      qc.invalidateQueries({ queryKey: ['accounts'] })
      qc.invalidateQueries({ queryKey: ['eb-connections'] })
    },
    onError: (err: any) => setSyncError(err?.response?.data?.detail ?? 'Impossibile cambiare conto.'),
  })

  // Rinnovo del consenso: nuova autorizzazione verso la stessa banca
  const reconnectMut = useMutation({
    mutationFn: () => enableBankingApi.connect(connection.aspsp_name, connection.name, connection.aspsp_country),
    onSuccess: ({ auth_url }) => {
      window.location.href = auth_url
    },
    onError: (err: any) => setSyncError(err?.response?.data?.detail ?? 'Impossibile ricollegare la banca.'),
  })

  const statusClass = STATUS_CLASS[connection.status] ?? 'bg-white/10 text-white/40'

  return (
    <div className="rounded-xl bg-surface-overlay p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-9 h-9 rounded-xl bg-brand/20 flex items-center justify-center flex-shrink-0">
            <Landmark size={16} className="text-brand" />
          </div>
          <div className="min-w-0">
            <p className="text-sm font-medium truncate">{connection.name}</p>
            <p className="text-xs text-white/40 truncate">
              {connection.aspsp_name} ({connection.aspsp_country})
            </p>
          </div>
        </div>
        <span className={`text-[10px] font-semibold uppercase tracking-wide rounded px-1.5 py-0.5 flex-shrink-0 ${statusClass}`}>
          {STATUS_LABEL[connection.status] ?? connection.status}
        </span>
      </div>

      {connection.linked_accounts.length > 0 && (
        <div className="text-xs text-white/50 space-y-0.5">
          {connection.linked_accounts.map(la => (
            <p key={la.id} className="truncate">
              🏦 {la.account_name}
              {la.iban ? ` · ${la.iban.slice(0, 4)}••••${la.iban.slice(-4)}` : ''}
              {la.last_balance !== null && (
                <> · saldo {la.last_balance.toLocaleString('it-IT', { minimumFractionDigits: 2 })} {la.currency}</>
              )}
            </p>
          ))}
        </div>
      )}

      {choosable.map(la => (
        <label key={la.id} className="block text-xs text-white/50">
          Importa {la.iban ? `••••${la.iban.slice(-4)}` : la.account_name} ({la.currency}) nel conto:
          <select
            value={la.account_id}
            onChange={e => setAccountMut.mutate({ linkId: la.id, accountId: e.target.value })}
            disabled={setAccountMut.isPending || syncMut.isPending}
            className="mt-1 w-full bg-surface border border-white/10 rounded-lg px-2 py-2 text-base text-white"
          >
            {accounts
              .filter(a => a.currency === la.currency)
              .map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
      ))}
      {choosable.length > 0 && (
        <p className="text-[11px] text-white/30">
          Scegli prima di premere «Sincronizza»: dopo la prima importazione il conto non si può cambiare.
        </p>
      )}

      <div className="text-xs text-white/40 space-y-0.5">
        <p>Ultima sync: {formatWhen(connection.last_sync_at)}</p>
        {connection.access_valid_until && (
          <p>Consenso valido fino al {dayjs(connection.access_valid_until).format('D MMMM YYYY')}</p>
        )}
      </div>

      {connection.last_error && (
        <p className="text-xs text-expense/90">{connection.last_error}</p>
      )}
      {syncError && (
        <p className="text-xs text-expense">{syncError}</p>
      )}

      {syncResult && (
        <div className="flex items-start gap-2 bg-white/5 rounded-lg p-2">
          <CheckCircle2 size={14} className="text-income flex-shrink-0 mt-0.5" />
          <div className="flex-1">
            <SyncSummaryRow result={syncResult} />
          </div>
          <button onClick={() => setSyncResult(null)} className="text-white/30 hover:text-white/60 transition flex-shrink-0">
            <X size={14} />
          </button>
        </div>
      )}

      <div className="flex gap-2 pt-1">
        <button
          onClick={() => syncMut.mutate()}
          disabled={syncMut.isPending || connection.status !== 'active'}
          className="flex-1 flex items-center justify-center gap-1.5 py-2 rounded-lg text-xs font-semibold bg-brand text-white hover:bg-brand-dark transition disabled:opacity-40"
        >
          <RefreshCw size={13} className={syncMut.isPending ? 'animate-spin' : ''} />
          {syncMut.isPending ? 'Sincronizzo…' : 'Sincronizza'}
        </button>
        <button
          onClick={() => reconnectMut.mutate()}
          disabled={reconnectMut.isPending}
          className="flex-1 py-2 rounded-lg text-xs font-medium text-white/50 hover:bg-white/5 transition disabled:opacity-40"
        >
          Ricollega
        </button>
        {confirmDisconnect ? (
          <button
            onClick={() => onDisconnect(connection.id)}
            disabled={disconnecting}
            className="flex-1 py-2 rounded-lg text-xs font-semibold bg-expense text-white hover:bg-expense/80 transition disabled:opacity-40"
          >
            Confermi?
          </button>
        ) : (
          <button
            onClick={() => setConfirmDisconnect(true)}
            className="flex-1 flex items-center justify-center gap-1.5 py-2 rounded-lg text-xs font-medium text-white/50 hover:bg-white/5 transition"
          >
            <Unlink size={13} />
            Disconnetti
          </button>
        )}
      </div>
    </div>
  )
}

export default function EnableBankingSection() {
  const qc = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const [formOpen, setFormOpen] = useState(false)
  const [bankName, setBankName] = useState('')
  const [label, setLabel] = useState('')
  const [connectError, setConnectError] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)

  // Credenziali per-utente
  const [credEditing, setCredEditing] = useState(false)
  const [appId, setAppId] = useState('')
  const [privateKey, setPrivateKey] = useState('')
  const [credError, setCredError] = useState('')
  const [credSaved, setCredSaved] = useState(false)

  const { data: settings, isLoading } = useQuery({
    queryKey: ['eb-settings'],
    queryFn: enableBankingApi.getSettings,
  })

  const enabled = !!settings?.enabled
  const configured = !!settings?.app_id && settings?.private_key_set

  // Precompila il form credenziali con l'app ID salvato quando lo si riapre
  useEffect(() => {
    if (credEditing && settings?.app_id) setAppId(prev => prev || settings.app_id || '')
  }, [credEditing, settings?.app_id])

  const toggleMut = useMutation({
    mutationFn: (next: boolean) => enableBankingApi.updateSettings({ enabled: next }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['eb-settings'] }),
  })

  const saveCredMut = useMutation({
    mutationFn: () =>
      enableBankingApi.updateSettings({
        app_id: appId.trim(),
        private_key: privateKey.trim() || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['eb-settings'] })
      setPrivateKey('')
      setCredEditing(false)
      setCredError('')
      setCredSaved(true)
      setTimeout(() => setCredSaved(false), 3000)
    },
    onError: (err: any) => {
      setCredError(err?.response?.data?.detail ?? 'Salvataggio credenziali non riuscito.')
    },
  })

  const { data: connections = [] } = useQuery({
    queryKey: ['eb-connections'],
    queryFn: enableBankingApi.listConnections,
    enabled: enabled && configured,
  })

  const { data: aspsps = [] } = useQuery({
    queryKey: ['eb-aspsps', settings?.country],
    queryFn: () => enableBankingApi.aspsps(settings?.country),
    enabled: enabled && configured && formOpen,
    staleTime: 24 * 3600 * 1000,
  })

  const connectMut = useMutation({
    mutationFn: () => enableBankingApi.connect(bankName.trim(), label.trim() || undefined),
    onSuccess: ({ auth_url }) => {
      window.location.href = auth_url
    },
    onError: (err: any) => {
      setConnectError(err?.response?.data?.detail ?? 'Impossibile avviare la connessione alla banca.')
    },
  })

  const disconnectMut = useMutation({
    mutationFn: (id: string) => enableBankingApi.disconnect(id),
    onMutate: id => setBusyId(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['eb-connections'] })
      qc.invalidateQueries({ queryKey: ['accounts'] })
    },
    onSettled: () => setBusyId(null),
  })

  // Banner esito del redirect dalla banca (/settings?banking=connected|error)
  // Letto una sola volta: il parametro viene poi tolto dall'URL
  const [banner] = useState(() => searchParams.get('banking'))
  useEffect(() => {
    if (!searchParams.has('banking')) return
    const next = new URLSearchParams(searchParams)
    next.delete('banking')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams])

  if (isLoading || !settings) return null

  return (
    <section className="bg-surface rounded-2xl p-4 space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-10 h-10 rounded-xl bg-brand/20 flex items-center justify-center flex-shrink-0">
            <Landmark size={18} className="text-brand" />
          </div>
          <div className="min-w-0">
            <h2 className="text-sm font-semibold text-white/80 uppercase tracking-wide">Enable Banking</h2>
            <p className="text-xs text-white/40">Importa le transazioni dalle banche (open banking)</p>
          </div>
        </div>
        <button
          role="switch"
          aria-checked={enabled}
          aria-label="Abilita Enable Banking"
          onClick={() => toggleMut.mutate(!enabled)}
          disabled={toggleMut.isPending}
          className={`relative inline-flex h-6 w-11 items-center rounded-full transition flex-shrink-0 disabled:opacity-50 ${enabled ? 'bg-brand' : 'bg-white/10'}`}
        >
          <span className={`inline-block h-4 w-4 transform rounded-full bg-white transition ${enabled ? 'translate-x-6' : 'translate-x-1'}`} />
        </button>
      </div>

      {banner === 'connected' && (
        <div className="flex items-center gap-2 bg-income/10 rounded-xl p-3 text-xs text-income">
          <CheckCircle2 size={15} className="flex-shrink-0" />
          Banca collegata con successo. Premi «Sincronizza» per importare le transazioni.
        </div>
      )}
      {banner === 'error' && (
        <div className="flex items-center gap-2 bg-expense/10 rounded-xl p-3 text-xs text-expense">
          <AlertTriangle size={15} className="flex-shrink-0" />
          Autorizzazione non completata. Riprova dalla connessione alla banca.
        </div>
      )}

      {enabled && (
        <>
          {/* ── Credenziali Enable Banking (per utente) ── */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium">Credenziali API</p>
              {configured && !credEditing && (
                <button
                  onClick={() => { setCredEditing(true); setCredError('') }}
                  className="text-xs font-medium text-brand hover:text-brand-dark transition"
                >
                  Modifica
                </button>
              )}
            </div>

            {configured && !credEditing ? (
              <div className="rounded-xl bg-surface-overlay p-3 text-xs space-y-1">
                <p className="text-white/60">App ID: <span className="text-white/80 font-mono">{settings.app_id}</span></p>
                <p className="text-income flex items-center gap-1.5">
                  <CheckCircle2 size={12} /> Chiave privata salvata (cifrata sul server)
                </p>
              </div>
            ) : (
              <form
                onSubmit={e => { e.preventDefault(); setCredError(''); saveCredMut.mutate() }}
                className="space-y-2.5"
              >
                <div>
                  <label className="block text-xs font-medium text-white/50 mb-1.5">App ID</label>
                  <input
                    type="text"
                    required
                    value={appId}
                    onChange={e => setAppId(e.target.value)}
                    placeholder="ID dell'applicazione Enable Banking"
                    className="w-full bg-surface-overlay border border-white/10 rounded-xl px-3 py-2.5 text-white placeholder-white/20 text-base font-mono focus:outline-none focus:ring-2 focus:ring-brand/60 transition"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-white/50 mb-1.5">
                    Chiave privata {configured && '(vuota = mantieni quella salvata)'}
                  </label>
                  <textarea
                    value={privateKey}
                    onChange={e => setPrivateKey(e.target.value)}
                    required={!configured}
                    rows={4}
                    placeholder="-----BEGIN PRIVATE KEY-----&#10;…&#10;-----END PRIVATE KEY-----"
                    className="w-full bg-surface-overlay border border-white/10 rounded-xl px-3 py-2.5 text-white placeholder-white/20 text-xs font-mono focus:outline-none focus:ring-2 focus:ring-brand/60 transition resize-y"
                  />
                </div>
                {credError && <p className="text-xs text-expense">{credError}</p>}
                {credSaved && <p className="text-xs text-income">Credenziali salvate.</p>}
                <div className="flex gap-2">
                  {configured && (
                    <button
                      type="button"
                      onClick={() => { setCredEditing(false); setPrivateKey(''); setCredError('') }}
                      className="flex-1 py-2 rounded-xl text-xs font-medium text-white/50 hover:bg-white/5 transition"
                    >
                      Annulla
                    </button>
                  )}
                  <button
                    type="submit"
                    disabled={saveCredMut.isPending}
                    className="flex-1 py-2 rounded-xl text-xs font-semibold bg-brand text-white hover:bg-brand-dark transition disabled:opacity-50"
                  >
                    {saveCredMut.isPending ? 'Salvataggio…' : 'Salva credenziali'}
                  </button>
                </div>
              </form>
            )}

            {!configured && (
              <div className="rounded-xl bg-white/5 p-3 text-[11px] text-white/50 space-y-1.5">
                <p>Come ottenere le credenziali (gratuite; ogni utente le proprie):</p>
                <ol className="list-decimal list-inside space-y-1">
                  <li>
                    Registrati su{' '}
                    <a href="https://enablebanking.com" target="_blank" rel="noreferrer" className="text-brand hover:underline">
                      enablebanking.com
                    </a>{' '}
                    e crea un'applicazione API (Control Panel → <em>API applications</em>)
                  </li>
                  <li>
                    Autorizza come redirect URL:{' '}
                    <span className="font-mono text-white/70 break-all">{settings.redirect_url}</span>
                  </li>
                  <li>Inserisci qui App ID e chiave privata (il file .pem dell'applicazione)</li>
                </ol>
                <p>La chiave viene salvata cifrata e non viene mai mostrata di nuovo.</p>
              </div>
            )}
          </div>

          {/* ── Connessioni bancarie ── */}
          {configured && (
            <div className="space-y-3 pt-2 border-t border-white/10">
              {connections.map(conn => (
                <ConnectionCard
                  key={conn.id}
                  connection={conn}
                  disconnecting={busyId === conn.id}
                  onDisconnect={id => disconnectMut.mutate(id)}
                />
              ))}

              {formOpen ? (
                <form
                  onSubmit={e => { e.preventDefault(); setConnectError(''); connectMut.mutate() }}
                  className="space-y-3"
                >
                  <div>
                    <label className="block text-xs font-medium text-white/50 mb-1.5">Banca</label>
                    <input
                      type="text"
                      required
                      list="eb-aspsps-list"
                      value={bankName}
                      onChange={e => setBankName(e.target.value)}
                      placeholder="es. Intesa Sanpaolo"
                      className="w-full bg-surface-overlay border border-white/10 rounded-xl px-4 py-3 text-white placeholder-white/20 focus:outline-none focus:ring-2 focus:ring-brand/60 transition min-h-[44px]"
                    />
                    <datalist id="eb-aspsps-list">
                      {aspsps.map(a => (
                        <option key={`${a.country}-${a.name}`} value={a.name} />
                      ))}
                    </datalist>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-white/50 mb-1.5">Etichetta (opzionale)</label>
                    <input
                      type="text"
                      value={label}
                      onChange={e => setLabel(e.target.value)}
                      placeholder="es. Conto principale"
                      className="w-full bg-surface-overlay border border-white/10 rounded-xl px-4 py-3 text-white placeholder-white/20 focus:outline-none focus:ring-2 focus:ring-brand/60 transition min-h-[44px]"
                    />
                  </div>
                  {connectError && <p className="text-xs text-expense">{connectError}</p>}
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => { setFormOpen(false); setConnectError('') }}
                      className="flex-1 py-2.5 rounded-xl text-sm font-medium text-white/60 hover:bg-white/5 transition"
                    >
                      Annulla
                    </button>
                    <button
                      type="submit"
                      disabled={connectMut.isPending}
                      className="flex-1 py-2.5 rounded-xl text-sm font-semibold bg-brand text-white hover:bg-brand-dark transition disabled:opacity-50"
                    >
                      {connectMut.isPending ? 'Apertura…' : 'Collega banca'}
                    </button>
                  </div>
                  <p className="text-[11px] text-white/30">
                    Verrai reindirizzato al sito della banca per autorizzare l'accesso in sola lettura
                    (consenso PSD2, renewable).
                  </p>
                </form>
              ) : (
                <button
                  onClick={() => setFormOpen(true)}
                  className="w-full py-2.5 rounded-xl text-sm font-semibold bg-brand text-white hover:bg-brand-dark transition"
                >
                  Collega banca
                </button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  )
}