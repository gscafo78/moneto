import { api } from './client'

export interface EbSettings {
  enabled: boolean
  app_id: string | null
  private_key_set: boolean
  country: string
  redirect_url: string
}

export interface EbSettingsUpdate {
  enabled?: boolean
  app_id?: string
  /** PEM della chiave privata: se omesso/vuoto la chiave esistente è mantenuta */
  private_key?: string
}

export interface Aspsp {
  name: string
  country: string
}

export interface LinkedBankAccount {
  id: string
  account_id: string
  account_name: string
  iban: string | null
  currency: string
  eb_account_uid: string
  last_balance: number | null
  last_balance_at: string | null
  can_change_account: boolean
}

export interface BankConnection {
  id: string
  name: string
  aspsp_name: string
  aspsp_country: string
  status: 'pending' | 'active' | 'expired' | 'error' | string
  access_valid_until: string | null
  last_sync_at: string | null
  last_error: string | null
  created_at: string | null
  linked_accounts: LinkedBankAccount[]
}

export interface SyncResult {
  imported: number
  aligned: number
  skipped_existing: number
  skipped_not_booked: number
  skipped_currency: number
  errors: string[]
}

export const enableBankingApi = {
  async getSettings(): Promise<EbSettings> {
    const { data } = await api.get<EbSettings>('/enablebanking/settings')
    return data
  },
  async updateSettings(body: EbSettingsUpdate): Promise<EbSettings> {
    const { data } = await api.put<EbSettings>('/enablebanking/settings', body)
    return data
  },
  async aspsps(country?: string): Promise<Aspsp[]> {
    const { data } = await api.get<Aspsp[]>('/enablebanking/aspsps', { params: { country } })
    return data
  },
  async connect(aspspName: string, name?: string, country?: string): Promise<{ connection_id: string; auth_url: string }> {
    const { data } = await api.post('/enablebanking/connect', {
      aspsp_name: aspspName,
      name: name || undefined,
      aspsp_country: country,
    })
    return data
  },
  async listConnections(): Promise<BankConnection[]> {
    const { data } = await api.get<BankConnection[]>('/enablebanking/connections')
    return data
  },
  async sync(connectionId: string): Promise<SyncResult> {
    const { data } = await api.post<SyncResult>(`/enablebanking/connections/${connectionId}/sync`)
    return data
  },
  async setLinkedAccount(connectionId: string, linkId: string, accountId: string): Promise<BankConnection> {
    const { data } = await api.patch<BankConnection>(
      `/enablebanking/connections/${connectionId}/accounts/${linkId}`,
      { account_id: accountId },
    )
    return data
  },
  async disconnect(connectionId: string): Promise<void> {
    await api.delete(`/enablebanking/connections/${connectionId}`)
  },
}