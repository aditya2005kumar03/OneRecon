# Demo data (generated)

Made by `scripts/make_demo_data.py` (seed 2026, 5000 base transactions per month). Every ID, account and amount is invented; nothing comes from the hackathon dataset. The formats match it, so the same mapping and reconciliation steps apply.

| File | System |
|---|---|
| `gl_report_YYYYMM.xml` | General Ledger (the anchor) |
| `ma_YYYYMM.json` | Management Accounting (also served at `/api/demo/ma/transactions`) |
| `fa_report_YYYYMM.csv` | Financial Accounting |
| `join_map_YYYYMM.txt` | Account mapping across the three systems |
| `fa_report_202608_rekeyed.csv`, `truth_rekeyed.csv` | August FA with 8% new keys and 1% empty keys, and its answer key |

Injected breaks per system and month:

```
{
 "202607": {
  "records": 5000,
  "MA": {
   "amount_minor": 42,
   "amount_major": 28,
   "amount_sign": 15,
   "amount_decimal_shift": 36,
   "amount_zero": 4,
   "timing": 60,
   "currency": 30,
   "missing": 40,
   "duplicate": 20,
   "unexpected": 3
  },
  "FA": {
   "amount_major": 10,
   "amount_minor": 28,
   "amount_decimal_shift": 11,
   "amount_sign": 7,
   "amount_zero": 4,
   "timing": 40,
   "currency": 20,
   "missing": 40,
   "duplicate": 20,
   "unexpected": 2
  },
  "unmapped_accounts": 4,
  "gl_rows_unmapped": 51
 },
 "202608": {
  "records": 5000,
  "MA": {
   "amount_major": 28,
   "amount_sign": 10,
   "amount_decimal_shift": 42,
   "amount_minor": 34,
   "amount_zero": 11,
   "timing": 60,
   "currency": 30,
   "missing": 40,
   "duplicate": 20,
   "unexpected": 3
  },
  "FA": {
   "amount_decimal_shift": 19,
   "amount_minor": 17,
   "amount_major": 17,
   "amount_sign": 5,
   "amount_zero": 2,
   "timing": 40,
   "currency": 20,
   "missing": 40,
   "duplicate": 20,
   "unexpected": 2
  },
  "unmapped_accounts": 4,
  "gl_rows_unmapped": 33
 },
 "rekeyed": {
  "date": 67,
  "date+desc": 66,
  "desc": 67,
  "empty": 50,
  "none": 199
 }
}
```
