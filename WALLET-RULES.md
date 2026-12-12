# Wallet rules and backlog

The rules Eddie has set for the wallet, in plain words. The code lives in `app/wallet.py`; when a rule
changes, change it here too.

## Rules

### Paychecks and the wallet
- Payday is every other Friday (Nov 27, Dec 11, Dec 25, ...). A "paycheck" runs from payday to the
  day before the next payday, so the Dec 11 paycheck covers Dec 11 to Dec 24.
- Spending money is $1,700 a month, $784.62 a paycheck. It doesn't change when bills or budget lines change.
- **Leftovers roll over.** Whatever is left in the wallet at the end of a paycheck carries into the next one
  in full, and an overspend comes out of the next one in full. Nothing drops off (Nov 24).
- Money people pay back to him goes back into spending money.
- The wallet counts card balances, so the cards get paid out of it. Nothing is "free" because it's on a card.
- Cash isn't counted until it's deposited.

### Envelopes inside spending money
- Groceries and gas get $300 a paycheck, set aside off the top. Only going over that touches the wallet.

### Bills
- From the Dec 11 paycheck on, every paycheck carries half of each monthly bill, so no paycheck is heavier
  than another. Rent's half ($275) goes to Chase Savings; the other halves stay in checking as bills money.
- Ally is only for bills more than a month apart (Dec 12): $140 a paycheck for the quarterly and yearly bills (it was $250 with car insurance in it).
- Bills due within about a month park in Chase Savings instead, an instant transfer back: half of rent ($275) and half of GEICO ($113.09) each paycheck.
- Student loan: the $327.26 minimum until he has a new job, so $165 a paycheck goes to Ally for it (Dec 4).
- Car insurance: GEICO, $226.18 a month on the Sapphire from Jan 3 (switched from State Farm Dec 3).

### Black Friday Fund
- It's fun money, kept in Chase Savings. Closed to new purchases (Dec 5), except the Philips shaver
  (already ordered, $218.18) and a Secret Santa gift (about $50).
- Refunds for fund items go back to the fund, not to spending money.
- If the fund goes over, the money freed from the student loan ($185 a paycheck) refills it until it's back
  to $0, then stops. None of his paycheck goes in.
- If it goes over by more than that loan money covers, the rest comes out of spending money right away,
  so the main screen never shows money he doesn't have (Dec 4).
- Whatever is left when the fund closes (Feb 5) goes back into spending money.

### Business expenses
- The business start date is Jan 1, 2026. Costs paid before then (Canva Pro 2025) are startup costs and count in 2026.
- Itemize: one row per item or per monthly charge, never a lumped order or a "Jan to Nov" total. Split an order's tax, points and discounts across its items by price.
- Shared ledger with the Shopping chat: side-session-notes/local_a945f32a-f7aa-4295-9a4e-61883bedcc45/shared-ledger.md (under AppData/Local/Claude-Data/claude_pzs8sxrjxfjjc). Read it first; add a dated Log line for anything logged; keep its business table matching this list. Duet is only a cross-check.
- The app keeps the year's business write-offs (Business expenses screen). Amounts are the business share
  (for example 50% of the phone). He tells the wallet chat and it gets added; he doesn't log them anywhere else (Dec 6).
- Bank data comes from Plaid only. Monarch is canceled (Dec 6).

## Backlog

- [ ] **Move part of the leftover wallet money to savings (talk it through first).** When a paycheck ends with
  money left in the wallet above a threshold, the app adds a transfer task (like the existing transfer
  tasks) that moves part of it to savings or an emergency fund, so the leftover doesn't all get spent.
  He keeps part of it as a reward for not overspending. To decide: the threshold, what share gets moved
  vs. kept, and which account it goes to.
- [x] Velocity ($29.55) and Manscaped ($104.73) returns dropped off (Dec 5): counted as fund credits, loan-money
  refills cut to $142.09 on Dec 11 only. Check the refunds post on the 4713 Visa by about Dec 13.
- [ ] When the Micro Center $409.14 refund posts on the Samsung card, check that it matches.
- [ ] Business expenses: add December Claude and Verizon (home internet is on the Verizon bill) once they charge.
- [x] Car insurance left the Ally money (Dec 12); GEICO's half goes to Chase Savings each paycheck.
