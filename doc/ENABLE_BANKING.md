# Enable Banking

[Enable Banking](https://enablebanking.com) gives read-only access to bank accounts under PSD2. The integration is per user: everyone registers their own API application and enters its credentials in Moneto.

## Setup

1. In the Enable Banking Control Panel, register an application and keep its application ID and RSA private key (`.pem`). Add as redirect URL the address shown in Moneto settings.
2. To use your real accounts without a contract, use a production application in restricted mode and link your own accounts to it in the Control Panel. Only linked accounts return data. Check Enable Banking's current terms: this mode is meant for evaluation and individual non-commercial use. Use a sandbox application for testing.
3. In **Impostazioni → Enable Banking**, enable the switch and paste ID and key.
4. Press **Collega banca**, choose the bank and authorize on the bank's site.
5. For each bank account, choose the Moneto account that receives it. **This cannot be changed after the first sync.** Choose your existing account if you already record transactions by hand.
6. Press **Sincronizza**.

## How the sync works

- Only booked transactions are imported; currencies different from the account's are skipped.
- A bank transaction matching a manual, CSV or recurring entry (same amount and type, close date, compatible description) confirms that entry instead of adding one.
- A movement between two of your connected accounts, recognised by the counterparty IBAN, becomes a transfer. If one bank omits the IBAN, the second side is matched by amount and date within 3 days, so an unrelated movement of the same amount could be mistaken for it.
- The last 7 days are read again at every sync; already known transactions are skipped.
- The bank's identifier (`entry_reference`) is stored hashed. Deleting an imported transaction that is still inside the read window brings it back at the next sync.

## Automatic sync

With `ENABLE_BANKING_AUTO_SYNC=true`, active connections are synced daily at 00:05. Accounts never synced by hand are skipped. Banks often limit background access (commonly 4 times a day); a manual sync tells the bank you are present.

## Consent and disconnection

Consent expires (the date is shown). Press **Ricollega** to authorize again: the same Moneto accounts are reused. **Disconnetti** closes the consent and keeps accounts and transactions; if you connect again later, choose the same account before the first sync.

## Troubleshooting

| Message | What to do |
|---|---|
| «Consenso scaduto o revocato» | press **Ricollega** |
| «Limite di accessi della banca raggiunto» | retry after about 6 hours |
| «Chiave privata non utilizzabile» / «Impossibile leggere la chiave» | paste the RSA key again; check that the server encryption key did not change |
| Redirect rejected by Enable Banking | the redirect URL is not whitelisted in your application |
| No accounts after authorizing | the accounts are not linked to your restricted application |

## Verification status

The integration is covered by automated tests with a simulated bank. It has not yet been validated against the Enable Banking sandbox or a real bank.
