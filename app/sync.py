"""
Pulling transactions in from Plaid and storing them.

Two rules from the brief are enforced here:

Sign normalization happens on the way in, once, in db.normalize_amount. Nothing
downstream has to think about whether an account is a card or a checking account.

Pending charges are real money that is gone, so they are stored and counted like
any other charge. When a pending charge posts, Plaid removes the pending record
and sends a new posted one carrying pending_transaction_id. We match on that and
replace the row, keeping whatever category was already assigned.
"""

import time
from . import db, plaid_client


def _utc(v):
    """Plaid's purchase time as 'YYYY-MM-DD HH:MM:SS' UTC, the same form as created_at."""
    if not v:
        return None
    from datetime import datetime, timezone
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace("Z", "+00:00"))
    if v.tzinfo:
        v = v.astimezone(timezone.utc)
    return v.strftime("%Y-%m-%d %H:%M:%S")


def _account_map(conn) -> dict[str, tuple[int, str]]:
    """Plaid's account id -> (our row id, account type)."""
    return {
        r["plaid_account_id"]: (r["id"], r["type"])
        for r in conn.execute("SELECT id, plaid_account_id, type FROM accounts")
    }


READERS = ("toast", "square", "clover")  # card readers whose logo stands in for the restaurant's


def _pictures(tx: dict) -> tuple[str, str]:
    """The merchant's logo (or the merchant counterparty's) and the category icon, '' when Plaid has none."""
    # A restaurant paid through Toast or Square gets the card reader's logo, not its own: skip those.
    skip = ("financial_institution", "payment_processor")
    readers = {c.get("logo_url") for c in tx.get("counterparties") or [] if any(k in str(c.get("type") or "") for k in skip)}
    picks = [tx.get("logo_url")] + [c.get("logo_url") for c in tx.get("counterparties") or []]
    logo = next((u for u in picks if u and u not in readers and not any(f"/{r}_" in u for r in READERS)), "")
    return logo, tx.get("personal_finance_category_icon_url") or ""


def _store(conn, tx: dict, accounts: dict) -> bool:
    entry = accounts.get(tx.get("account_id"))
    if entry is None:
        return False  # An account we do not track. Skip rather than guess.
    account_row_id, _account_type = entry

    amount = db.normalize_amount(float(tx["amount"]))
    pending = 1 if tx.get("pending") else 0
    pending_ref = tx.get("pending_transaction_id")

    # If this posted row replaces a pending one, carry the category over and drop
    # the pending row, so the charge is never counted twice.
    carried_category = None
    carried_note = None
    carried_seen = None
    if pending_ref:
        prior = conn.execute(
            "SELECT id, category_id, created_at FROM transactions WHERE plaid_transaction_id = ?",
            (pending_ref,),
        ).fetchone()
        if prior:
            carried_category = prior["category_id"]
            carried_seen = prior["created_at"]
            carried_note = conn.execute(
                "SELECT tag, note FROM transaction_notes WHERE transaction_id = ?", (prior["id"],)
            ).fetchone()
            # His answer follows the charge from pending to posted.
            conn.execute("UPDATE answers SET plaid_transaction_id = ? WHERE plaid_transaction_id = ?",
                         (tx["transaction_id"], pending_ref))
            # So does a return he added from it.
            for t in ("returns_added", "return_marks", "payment_marks"):
                conn.execute(f"UPDATE OR REPLACE {t} SET id = ? WHERE id = ?", (tx["transaction_id"], pending_ref))
            conn.execute(
                "DELETE FROM transactions WHERE plaid_transaction_id = ?", (pending_ref,)
            )

    pfc = tx.get("personal_finance_category") or {}
    logo, icon = _pictures(tx)
    stamp = _utc(tx.get("authorized_datetime") or tx.get("datetime"))
    conn.execute(
        "INSERT INTO transactions (plaid_transaction_id, account_id, amount, date,"
        " merchant_name, name, pending, pending_transaction_id, category_id,"
        " pfc_primary, pfc_detailed, authorized_date, authorized_at, logo_url, cat_icon)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(plaid_transaction_id) DO UPDATE SET"
        "   amount = excluded.amount,"
        "   date = excluded.date,"
        "   merchant_name = excluded.merchant_name,"
        "   name = excluded.name,"
        "   pending = excluded.pending,"
        "   pending_transaction_id = excluded.pending_transaction_id,"
        "   pfc_primary = excluded.pfc_primary,"
        "   pfc_detailed = excluded.pfc_detailed,"
        "   authorized_date = COALESCE(excluded.authorized_date, transactions.authorized_date),"
        "   authorized_at = COALESCE(excluded.authorized_at, transactions.authorized_at),"
        "   logo_url = COALESCE(NULLIF(excluded.logo_url, ''), transactions.logo_url, ''),"
        "   cat_icon = COALESCE(NULLIF(excluded.cat_icon, ''), transactions.cat_icon, ''),"
        "   updated_at = datetime('now')",
        (
            tx["transaction_id"],
            account_row_id,
            amount,
            str(tx["date"]),
            tx.get("merchant_name"),
            tx.get("name"),
            pending,
            pending_ref,
            carried_category,
            pfc.get("primary"),
            pfc.get("detailed"),
            str(tx.get("authorized_date") or tx["date"]),
            stamp,
            logo,
            icon,
        ),
    )
    if carried_seen:  # keeps the same-day order he made the purchases in
        conn.execute("UPDATE transactions SET created_at = ? WHERE plaid_transaction_id = ?",
                     (carried_seen, tx["transaction_id"]))
    if carried_note:
        conn.execute(
            "INSERT OR IGNORE INTO transaction_notes (transaction_id, tag, note)"
            " SELECT id, ?, ? FROM transactions WHERE plaid_transaction_id = ?",
            (carried_note["tag"], carried_note["note"], tx["transaction_id"]),
        )
    return True


def sync_item(item_row, live: bool = False) -> dict:
    """Pull every page for one bank. Returns a small summary for the page to show."""
    added = modified = removed = 0
    cursor = item_row["sync_cursor"]
    access_token = item_row["access_token"]

    with db.connect() as conn:
        accounts = _account_map(conn)

        # A stale balance is worse than no balance, so ask Plaid how the
        # connection is before trusting anything it sends back.
        try:
            health = plaid_client.get_item_status(access_token)
        except Exception as e:
            health = {"healthy": False, "error_code": "ITEM_CHECK_FAILED",
                      "error_message": str(e)[:200]}
        if not health["healthy"]:
            conn.execute(
                "UPDATE items SET status = 'broken', last_sync_error = ? WHERE id = ?",
                (f"{health['error_code']}: {health['error_message']}"[:300], item_row["id"]),
            )
            conn.commit()
            raise RuntimeError(
                f"{item_row.get('institution_name') or 'Bank'} needs reconnecting "
                f"({health['error_code']})"
            )

        if health.get("bank_seen"):
            conn.execute("UPDATE items SET bank_seen_at = ? WHERE id = ?", (str(health["bank_seen"]), item_row["id"]))

        # An investments-only connection (Fidelity) has no transactions to pull; it
        # only refreshes balances below.
        bank = "transactions" in health.get("products", {"transactions"})
        try:
            while bank:
                a, m, r, cursor, has_more = plaid_client.sync_transactions(access_token, cursor)
                for tx in a:
                    added += _store(conn, tx, accounts)
                for tx in m:
                    modified += _store(conn, tx, accounts)
                for tx in r:
                    conn.execute(
                        "DELETE FROM transactions WHERE plaid_transaction_id = ?",
                        (tx["transaction_id"],),
                    )
                    removed += 1
                if not has_more:
                    break
            # Balances only arrived at link time before; refresh them every sync. The
            # cached balance from /accounts/get costs nothing extra on Plaid. When he
            # taps refresh, read them live from the bank instead (a small Plaid fee).
            accts = None
            if live:
                try:
                    accts = plaid_client.get_live_balances(access_token)
                except Exception:
                    accts = None  # not enabled or the bank is slow: fall back to the cached copy
            try:
                for a in accts or plaid_client.get_accounts(access_token):
                    b = a.get("balances") or {}
                    conn.execute(
                        "UPDATE accounts SET current_balance = ?, available_balance = ?,"
                        " last_synced_at = datetime('now') WHERE plaid_account_id = ?",
                        (b.get("current"), b.get("available"), a.get("account_id")),
                    )
            except Exception:
                pass  # a stale balance is shown with its date; transactions still count
            conn.execute(
                "UPDATE items SET sync_cursor = ?, last_sync_at = datetime('now'),"
                " status = 'healthy', last_sync_error = NULL WHERE id = ?",
                (cursor, item_row["id"]),
            )
            conn.commit()
        except Exception as e:
            conn.execute(
                "UPDATE items SET status = 'error', last_sync_error = ? WHERE id = ?",
                (str(e)[:300], item_row["id"]),
            )
            conn.commit()
            raise

    return {"added": added, "modified": modified, "removed": removed}


def backfill_purchase_dates(days: int = 60) -> int:
    """Rows stored before authorized_date existed get it once from /transactions/get."""
    from datetime import date, timedelta
    with db.connect() as conn:
        since = (date.today() - timedelta(days=days)).isoformat()
        if not conn.execute("SELECT 1 FROM transactions WHERE authorized_date IS NULL AND date >= ? LIMIT 1",
                            (since,)).fetchone():
            return 0
        fixed = 0
        for item in conn.execute("SELECT access_token FROM items WHERE status = 'healthy'").fetchall():
            try:
                txs = plaid_client.get_transactions(item["access_token"], date.today() - timedelta(days=days), date.today())
            except Exception:
                continue
            for tx in txs:
                fixed += conn.execute(
                    "UPDATE transactions SET authorized_date = ? WHERE plaid_transaction_id = ? AND authorized_date IS NULL",
                    (str(tx.get("authorized_date") or tx["date"]), tx["transaction_id"])).rowcount
        # Anything Plaid no longer returns keeps its posted date, so this never runs twice.
        conn.execute("UPDATE transactions SET authorized_date = date WHERE authorized_date IS NULL")
        conn.commit()
        return fixed


def backfill_logos(days: int = 60) -> int:
    """Rows stored before logos were kept get them once from /transactions/get."""
    from datetime import date, timedelta
    with db.connect() as conn:
        since = (date.today() - timedelta(days=days)).isoformat()
        # Card-reader logos stored before readers were filtered out get asked again (once: then they're '').
        for r in READERS:
            conn.execute("UPDATE transactions SET logo_url = NULL WHERE logo_url LIKE ? AND date >= ?", (f"%/{r}_%", since))
        if not conn.execute("SELECT 1 FROM transactions WHERE logo_url IS NULL AND date >= ? LIMIT 1",
                            (since,)).fetchone():
            return 0
        fixed = 0
        for item in conn.execute("SELECT access_token FROM items WHERE status = 'healthy'").fetchall():
            try:
                txs = plaid_client.get_transactions(item["access_token"], date.today() - timedelta(days=days), date.today())
            except Exception:
                continue
            for tx in txs:
                logo, icon = _pictures(tx)
                fixed += conn.execute(
                    "UPDATE transactions SET logo_url = ?, cat_icon = ? WHERE plaid_transaction_id = ? AND logo_url IS NULL",
                    (logo, icon, tx["transaction_id"])).rowcount
        # Whatever Plaid no longer returns goes without, so this never runs twice.
        conn.execute("UPDATE transactions SET logo_url = '' WHERE logo_url IS NULL")
        conn.execute("UPDATE transactions SET cat_icon = '' WHERE cat_icon IS NULL")
        conn.commit()
        return fixed


LIVE_WAIT = 30  # seconds


def sync_all(live: bool = False) -> dict:
    """live: he tapped refresh, so have Plaid check each bank now before syncing."""
    with db.connect() as conn:
        items = [dict(r) for r in conn.execute("SELECT * FROM items")]
    totals = {"added": 0, "modified": 0, "removed": 0, "banks": 0, "errors": [], "rechecked": 0}
    if live:
        for item in items:
            try:
                plaid_client.refresh_transactions(item["access_token"])
                totals["rechecked"] += 1
            except Exception:
                pass  # not enabled on the Plaid plan, or the bank refused: the normal sync still runs
        if totals["rechecked"]:
            time.sleep(LIVE_WAIT)  # Plaid fetches in the background; give it a moment
    for item in items:
        try:
            out = sync_item(item, live)
            for k in ("added", "modified", "removed"):
                totals[k] += out[k]
            totals["banks"] += 1
        except Exception as e:
            totals["errors"].append(f"{item.get('institution_name') or 'bank'}: {e}")
    return totals
