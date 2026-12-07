import { api } from './client'

export type TxType = 'expense' | 'income' | 'transfer'

export interface Transaction {
  id: string
  account_id: string
  to_account_id?: string | null
  category_id: string | null
  amount: number
  type: TxType
  note: string | null
  date: string
  voucher_quantity?: number | null
  source?: 'manual' | 'csv' | 'enable_banking' | string
  reconciled?: boolean
}

export interface TransactionCreate {
  account_id: string
  to_account_id?: string
  category_id?: string
  amount: number
  type: TxType
  note?: string
  date?: string
  voucher_quantity?: number | null
}

export interface TransactionUpdate {
  account_id?: string
  to_account_id?: string | null
  category_id?: string | null
  amount?: number
  type?: TxType
  note?: string | null
  date?: string
  voucher_quantity?: number | null
}

export const transactionsApi = {
  async listRange(start: string, end: string, accountId?: string | null): Promise<Transaction[]> {
    const { data } = await api.get<Transaction[]>('/transactions/', {
      params: { start, end, account_id: accountId ?? undefined },
    })
    return data
  },
  async create(body: TransactionCreate): Promise<Transaction> {
    const { data } = await api.post<Transaction>('/transactions/', body)
    return data
  },
  async update(id: string, body: TransactionUpdate): Promise<Transaction> {
    const { data } = await api.patch<Transaction>(`/transactions/${id}`, body)
    return data
  },
  async remove(id: string): Promise<void> {
    await api.delete(`/transactions/${id}`)
  },
}
