"""
Runs the wallet in GitHub Actions, so the phone can read it without a login.

    python -m app.cloud open    finance.db.enc -> finance.db   (DB_KEY)
    python -m app.cloud run     sync Plaid, match transfers, write docs/wallet.enc (WALLET_KEY)
    python -m app.cloud seal    finance.db -> finance.db.enc   (DB_KEY)

Both files are AES-GCM encrypted, so the public repo and its public page show nothing.
The page decrypts wallet.enc with a key the phone keeps in the link's #fragment, which
browsers never send to a server.
"""

import base64
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config, db, wallet

HOME = ZoneInfo("America/Phoenix")
ROOT = config.PROJECT_ROOT
SEALED_DB = ROOT / "finance.db.enc"
OUT = ROOT / "docs" / "wallet.enc"
# Store logos the bank doesn't have (his ask, Dec 24). The names say where he shops, so the plain file is
# private like wallet.py, and the page gets the pictures sealed.
BRANDS = ROOT / "app" / "brands.json"
LOGOS = ROOT / "docs" / "logos.enc"
# Money people owe him, sealed with DB_KEY so names and amounts stay out of the public repo.
# Edit owed.json (kept on this computer only), then `python -m app.cloud owe` to reseal it.
OWED_PLAIN = ROOT / "owed.json"
OWED = ROOT / "owed.enc"
# Under this much left, a request counts as paid (split rounding can leave a cent).
OWED_SLACK = 0.50


def _key(name: str) -> bytes:
    raw = os.environ[name].strip()
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def seal(data: bytes, key: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, None)


def unseal(blob: bytes, key: bytes) -> bytes:
    return AESGCM(key).decrypt(blob[:12], blob[12:], None)


PRETTY = {
    "FOOD_AND_DRINK": "Food & drink", "GENERAL_MERCHANDISE": "Shopping",
    "TRANSPORTATION": "Transportation", "ENTERTAINMENT": "Entertainment",
    "PERSONAL_CARE": "Personal care", "GENERAL_SERVICES": "Services",
    "HOME_IMPROVEMENT": "Home", "MEDICAL": "Medical", "TRAVEL": "Travel",
    "TRANSFER_IN": "Money back", "GOVERNMENT_AND_NON_PROFIT": "Government & giving",
}


def owed(conn) -> dict | None:
    return _owed(conn)[0]


def _charges_for(conn, spec) -> list[dict]:
    """
    The charge(s) a payback request was for. owed.json names them by a piece of the
    merchant name and the purchase day ({"match": "luv sushi", "on": "2026-11-13"}), which
    still finds the charge after a pending one posts under a new id; app splits name the id.
    """
    out = []
    for f in spec or []:
        if f.get("pid"):
            r = conn.execute("SELECT plaid_transaction_id AS pid, -amount AS amt FROM transactions"
                             " WHERE plaid_transaction_id = ?", (f["pid"],)).fetchone()
        else:
            r = conn.execute(
                "SELECT plaid_transaction_id AS pid, -amount AS amt FROM transactions"
                " WHERE amount < 0 AND COALESCE(authorized_date, date) = ?"
                " AND LOWER(COALESCE(merchant_name, '') || ' ' || name) LIKE ? ORDER BY pending, id DESC LIMIT 1",
                (f["on"], f"%{f['match'].lower()}%")).fetchone()
        if r:
            out.append(dict(r))
    return out


def _owed(conn, log: list | None = None) -> tuple[dict | None, dict, dict, dict]:
    """
    What people still owe him, shown as possible money back, never counted in the wallet.

    Requests clear as Zelles come in on or after the day they were made, oldest first.
    A request naming someone only takes that person's Zelles; a split he answered in
    the app names no one (he may have split with anyone), so it takes any Zelle left
    over. The Zelles themselves already count as paybacks.

    `log` collects every request between people, open or done, for the Pending payments screen.
    """
    asks = []
    log = [] if log is None else log
    if OWED.exists() and "DB_KEY" in os.environ:
        asks = json.loads(unseal(OWED.read_bytes(), _key("DB_KEY")))
    # Claude's corrections after reading his notes: {"answer_for": <Plaid id>, "share": .., "who": .., "what": ..}
    fixes = {a["answer_for"]: a for a in asks if a.get("answer_for")}
    asks = [a for a in asks if not a.get("answer_for")]
    for a in asks:  # a steady name for each, so he can mark one settled
        a.setdefault("id", "ask-" + hashlib.sha1(f'{a.get("who")}|{a["what"]}|{a["since"]}'.encode()).hexdigest()[:12])
    asks += [{**dict(r), "since": r["added_on"], "added": True} for r in conn.execute(
        "SELECT id, who, what, amount, added_on FROM payments_added WHERE dir = 'in'")]
    marked = {r["id"]: r["marked_on"] for r in conn.execute("SELECT id, marked_on FROM payment_marks")}
    # A charge someone already has a request on is settled by that request: answering "split" for it
    # in the app too must not ask for the same half twice.
    asked = {r["pid"] for a in asks if not a.get("card") for r in _charges_for(conn, a.get("for"))}
    # Charges he answered "split" in the app: half is owed, tip estimate included
    # until the charge posts with the real tip.
    for r in conn.execute(
            "SELECT t.amount, t.pending, t.pfc_primary, t.pfc_detailed, t.is_transfer, t.transfer_kind,"
            " COALESCE(t.merchant_name, t.name) AS what, t.name AS raw_name, NULL AS tag,"
            " COALESCE(t.authorized_date, t.date) AS date, ans.who, ans.answered_on, ans.share,"
            " ans.plaid_transaction_id AS pid, ans.reply"
            " FROM answers ans JOIN transactions t ON t.plaid_transaction_id = ans.plaid_transaction_id"
            " WHERE ans.answer = 'split'"):
        r = dict(r)
        fix = fixes.get(r["pid"], {})
        if r["pid"] in asked and not fix:
            continue
        if fix.get("share") is not None:
            r["share"] = fix["share"]
        r["who"] = fix.get("who", r["who"])
        if fix.get("what"):
            r["what"] = fix["what"]
        full = -float(r["amount"]) + wallet._tip(r)
        asks.append({"id": r["pid"], "split": True, "who": r["who"], "what": r["what"] or "Shared charge",
                     "amount": round(r["share"] if r["share"] is not None else full / 2, 2),
                     "since": r["answered_on"],
                     "note": "; ".join(x for x in ("pending, tip estimated" if r["pending"] else "",
                                                     f"Claude: {r['reply']}" if r["reply"] else "") if x),
                     "for": [{"pid": r["pid"]}]})
    paid_for: dict[str, list[str]] = {}  # Zelle id -> what it paid for
    # Charge id -> {"paid": paid back so far, "due": still owed}, so a charge can show its payback.
    back: dict[str, dict] = {}
    # Zelle id -> how much of it went to requests tied to a charge. That part already shows
    # on the charge, so the where-it-went screen doesn't count it a second time.
    linked: dict[str, float] = {}
    if not asks:
        return None, paid_for, back, linked

    items = []
    def keep(a, left, rows=()):
        if left >= OWED_SLACK:
            items.append({"who": a.get("who") or "", "what": a["what"], "amount": a["amount"],
                          "left": round(left, 2), "since": a["since"], "note": a.get("note", ""),
                          **({"pids": [r["pid"] for r in rows]} if rows else {}),
                          **({"bill": True} if a.get("bill") else {})})

    # A card credit he is expecting (rewards redeemed as a statement credit) clears
    # when a credit of that amount lands on a card; it then counts as money back.
    for a in (a for a in asks if a.get("card")):
        landed = conn.execute(
            "SELECT 1 FROM transactions t JOIN accounts ac ON ac.id = t.account_id"
            " WHERE ac.type = 'credit' AND ABS(t.amount - ?) < 0.01 AND t.date >= ?",
            (a["amount"], a["since"])).fetchone()
        if not landed:
            keep(a, a["amount"])

    people = sorted((a for a in asks if not a.get("card")), key=lambda a: (not a.get("who"), a["since"], bool(a.get("bill"))))
    if people:
        pool = [dict(r) for r in conn.execute(
            "SELECT plaid_transaction_id AS pid, LOWER(name) AS name, date, COALESCE(authorized_date, date) AS day, amount AS left FROM transactions"
            " WHERE amount > 0 AND date >= ? AND LOWER(name) LIKE '%zelle%' ORDER BY date",
            (min(a["since"] for a in people),))]
        for a in people:  # named requests first, then the open splits
            need, took = a["amount"], []
            entry = {"id": a["id"], "dir": "in", "who": a.get("who") or "", "what": a["what"], "amount": round(a["amount"], 2),
                     "since": a["since"], "note": "" if a.get("split") else a.get("note", ""), "paid": None, "how": "",
                     **{k: True for k in ("bill", "added", "split") if a.get(k)}}
            log.append(entry)
            if a["id"] in marked:  # settled some other way: no Zelle to look for
                entry.update(left=0.0, paid=marked[a["id"]], how="mark")
                continue
            match = (a.get("match") or a.get("who") or "").lower()
            rows = _charges_for(conn, a.get("for"))
            fits = [z for z in pool if z["date"] >= a["since"] and z["left"] > 0 and match in z["name"]]
            # A Zelle for exactly this amount is the one that paid it, even if another came first.
            fits.sort(key=lambda z: abs(z["left"] - need) >= 0.01)
            for z in fits:
                if need < OWED_SLACK:
                    break
                take = min(need, z["left"])
                z["left"] -= take
                need -= take
                took.append((z["pid"], take))
                sender = re.search(r"payment from ([a-z]+)", z["name"])
                entry.update(paid=max(entry["paid"] or "", z["day"]), how="zelle", who=entry["who"] or (sender.group(1).title() if sender else ""))
                paid_for.setdefault(z["pid"], []).append(a["what"])
                if rows:
                    linked[z["pid"]] = linked.get(z["pid"], 0.0) + take
            keep(a, need, rows)
            entry["left"] = round(need, 2) if need >= OWED_SLACK else 0.0
            due = need if need >= OWED_SLACK else 0.0
            whole = sum(r["amt"] for r in rows)
            for r in rows:  # a request covering two charges is shared by their size
                part = r["amt"] / whole if whole else 1 / len(rows)
                b = back.setdefault(r["pid"], {"paid": 0.0, "due": 0.0})
                b["paid"] += (a["amount"] - due) * part
                b["due"] += due * part
                b.setdefault("by", []).extend([p, round(x * part, 2)] for p, x in took)  # which Zelles, for the day each landed
                if due:
                    b["who"] = a.get("who") or ""
    # "total" is what would go back into spending money. "all" adds money coming back for a bill, which only helps checking.
    return ({"total": round(sum(i["left"] for i in items if not i.get("bill")), 2),
             "all": round(sum(i["left"] for i in items), 2), "items": items} if items else None), paid_for, back, linked


def payments(conn, log: list) -> dict:
    """
    Pending payments (his ask, Dec 23): money people owe him and money he owes people, the open ones
    first and the finished ones after. What he owes clears when his Zelle to that person goes out.
    """
    marked = {r["id"]: r["marked_on"] for r in conn.execute("SELECT id, marked_on FROM payment_marks")}
    outs = [dict(r) for r in conn.execute("SELECT id, who, what, amount, added_on FROM payments_added WHERE dir = 'out' ORDER BY added_on, rowid")]
    pool = [dict(r) for r in conn.execute(
        "SELECT LOWER(name) AS name, date, -amount AS left FROM transactions WHERE amount < 0 AND date >= ?"
        " AND LOWER(name) LIKE '%zelle%' ORDER BY date", (min((o["added_on"] for o in outs), default="9999"),))]
    log = list(log)
    for o in outs:
        e = {"id": o["id"], "dir": "out", "who": o["who"], "what": o["what"], "amount": round(o["amount"], 2), "left": round(o["amount"], 2),
             "since": o["added_on"], "note": "", "paid": None, "how": "", "added": True}
        log.append(e)
        if o["id"] in marked:
            e.update(left=0.0, paid=marked[o["id"]], how="mark")
            continue
        fits = [z for z in pool if z["date"] >= o["added_on"] and z["left"] > 0 and o["who"].split()[0].lower() in z["name"]]
        # His Zelles to someone can be for rent too, so only one for exactly this amount clears it.
        hit = next((z for z in fits if abs(z["left"] - o["amount"]) < 0.01), None)
        if hit:
            hit["left"] = 0.0
            e.update(left=0.0, paid=hit["date"], how="zelle")
    names = [e["who"] for e in log if e["who"]]
    done = sorted((e for e in log if not e["left"]), key=lambda e: e["paid"] or "", reverse=True)
    return {"open": sorted((e for e in log if e["left"]), key=lambda e: e["since"]), "done": done[:40],
            "people": sorted(set(names), key=lambda n: -names.count(n))}


# Reads his popup notes with Claude, paid from the API credit that comes with his plan.
# Haiku is plenty for "she pays 13.18": one short call per note, a fraction of a cent.
NOTE_MODEL = "claude-haiku-5-5"
NOTE_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "enum": ["keep", "split", "solo", "settled"]},
        "change_share": {"type": "boolean"},
        "share": {"type": "number"},
        "change_who": {"type": "boolean"},
        "who": {"type": "string"},
        "reply": {"type": "string"},
    },
    "required": ["answer", "change_share", "share", "change_who", "who", "reply"],
    "additionalProperties": False,
}
NOTE_RULES = """You read one short note Eddie typed when his budgeting app asked whether a charge was split.
Decide what the note changes about money owed back to him for that charge, nothing else.

- answer: "split" if someone owes him part of it, "solo" if it was just him, "settled" if it was split but
  already paid back (cash, they paid him already), "keep" to leave his original answer as is.
- share: what the OTHER person owes him in dollars, only when the note gives or implies an amount
  (e.g. "I'm paying 17, she pays 13.18" -> 13.18; "she owes a third" -> a third of the total). Otherwise
  set change_share false and share 0.
- who: the other person's first name if the note names them, else change_who false and who "".
- reply: one short sentence to Eddie saying what you changed, or that the note was just noted.
If the note is only context or unclear, change nothing ("keep", both flags false)."""


def read_notes(limit: int = 10) -> None:
    """In the workflow: turn new popup notes into share/who/answer changes. Needs ANTHROPIC_API_KEY."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return
    import anthropic

    db.migrate()
    client = anthropic.Anthropic()
    done = 0
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT a.plaid_transaction_id AS pid, a.answer, a.share, a.who, a.note,"
            " COALESCE(t.merchant_name, t.name) AS what, t.name AS raw_name, t.amount, t.pending,"
            " t.pfc_primary, t.pfc_detailed, t.is_transfer, t.transfer_kind, NULL AS tag"
            " FROM answers a JOIN transactions t ON t.plaid_transaction_id = a.plaid_transaction_id"
            " WHERE a.note IS NOT NULL AND TRIM(a.note) <> '' AND a.note_done = 0 LIMIT ?", (limit,))]
        for r in rows:
            full = round(-float(r["amount"]) + wallet._tip(r), 2)
            pending = " (pending, tip estimated)" if r["pending"] else ""
            share = f"${r['share']:.2f}" if r["share"] is not None else "half"
            ask = (f"Charge: {r['what']}, ${full:.2f}{pending}.\n"
                   f"His answer: {r['answer']}, other person's share: {share}.\n"
                   f"His note: {r['note']}")
            try:
                res = client.messages.create(
                    model=NOTE_MODEL, max_tokens=4000, system=NOTE_RULES,
                    output_config={"effort": "low", "format": {"type": "json_schema", "schema": NOTE_SCHEMA}},
                    messages=[{"role": "user", "content": ask}],
                )
            except anthropic.APIError:
                continue  # tried again next run
            if res.stop_reason != "end_turn":
                conn.execute("UPDATE answers SET note_done = 1, reply = ? WHERE plaid_transaction_id = ?",
                             ("Couldn't read this note; Claude will look at it with you.", r["pid"]))
                continue
            out = json.loads(next(b.text for b in res.content if b.type == "text"))
            answer = r["answer"] if out["answer"] == "keep" else out["answer"]
            share = r["share"]
            if out["change_share"] and 0 <= out["share"] <= full + 0.01:
                share = round(out["share"], 2)
            who = out["who"][:40] if out["change_who"] and out["who"].strip() else r["who"]
            conn.execute("UPDATE answers SET answer = ?, share = ?, who = ?, reply = ?, note_done = 1"
                         " WHERE plaid_transaction_id = ?",
                         (answer, share, who if answer == "split" else None, out["reply"][:300], r["pid"]))
            done += 1
        conn.commit()
    print(f"notes read: {done}")  # the log is public: counts only


NOTES_SEEN = ROOT / "notes_seen.json"


def notes() -> None:
    """
    For Claude's hourly check, run on his computer: print the notes he typed in the
    popup that Claude hasn't handled yet, or "none". Reads the live database from
    the release, so it never touches the copy the workflow owns.
    """
    import sqlite3
    import tempfile
    import urllib.request

    blob = urllib.request.urlopen("https://github.com/edsolano1/wallet/releases/download/db/finance.db.enc").read()
    seen = set(json.loads(NOTES_SEEN.read_text())) if NOTES_SEEN.exists() else set()
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "f.db"
        path.write_bytes(unseal(blob, _key("DB_KEY")))
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute(
            "SELECT a.plaid_transaction_id AS id, a.answer, a.share, a.note, a.answered_on,"
            " COALESCE(t.merchant_name, t.name) AS merchant, t.amount, t.pending"
            " FROM answers a LEFT JOIN transactions t ON t.plaid_transaction_id = a.plaid_transaction_id"
            " WHERE a.note IS NOT NULL AND TRIM(a.note) <> ''")]
        rows += [dict(r) for r in conn.execute(  # notes on any charge he tapped
            "SELECT t.plaid_transaction_id AS id, 'note' AS answer, NULL AS share, n.note, n.updated_at AS answered_on,"
            " COALESCE(t.merchant_name, t.name) AS merchant, t.amount, t.pending"
            " FROM transaction_notes n JOIN transactions t ON t.id = n.transaction_id"
            " WHERE n.note IS NOT NULL AND TRIM(n.note) <> ''")]
        for q, kind in (("SELECT id, future AS answer, NULL AS share, note, answered_on FROM category_choices"
                         " WHERE note IS NOT NULL AND TRIM(note) <> ''", "category"),
                        ("SELECT 'msg-' || id AS id, 'message' AS answer, NULL AS share, body AS note,"
                         " created_at AS answered_on FROM messages", "message")):
            try:
                rows += [dict(r, merchant=kind, amount=None, pending=0) for r in conn.execute(q)]
            except sqlite3.OperationalError:
                pass
        conn.close()
    new = [r for r in rows if f'{r["id"]}|{r["note"]}' not in seen]
    print(json.dumps(new, indent=1) if new else "none")
    if "--mark" in sys.argv:
        NOTES_SEEN.write_text(json.dumps(sorted(seen | {f'{r["id"]}|{r["note"]}' for r in rows})))


BILL_MARKS = {"bill_paid": "paid", "bill_skip": "skip", "bill_open": None}
RETURN_MARKS = {"return_send": "send", "return_sent": "sent", "return_kept": "kept", "return_back": "back"}


def _day(s) -> str | None:
    try:
        return date.fromisoformat(str(s)).isoformat()
    except ValueError:
        return None


def _mark(conn, a: dict) -> bool:
    """The things he marks by hand: a bill, a return, or taking back a split answer. True when it was one."""
    kind, key, today = a.get("answer"), str(a.get("id") or "")[:120], datetime.now(HOME).date().isoformat()
    if kind == "undo":  # the question comes back, and nothing is owed on it
        conn.execute("DELETE FROM answers WHERE plaid_transaction_id = ?", (key,))
    elif kind in BILL_MARKS:
        what, _, due = key.rpartition("|")
        if what in {b["what"] for b in wallet.BILLS + wallet.OTHER_BILLS} and _day(due):
            conn.execute("DELETE FROM bill_marks WHERE what = ? AND due = ?", (what, due))
            if BILL_MARKS[kind]:
                conn.execute("INSERT INTO bill_marks (what, due, how, marked_on) VALUES (?, ?, ?, ?)", (what, due, BILL_MARKS[kind], today))
    elif kind in RETURN_MARKS:
        added = conn.execute("SELECT 1 FROM returns_added WHERE id = ?", (key,)).fetchone()
        if added or key in {r["id"] for r in wallet.RETURNS}:
            conn.execute("INSERT INTO return_marks (id, state, marked_on) VALUES (?, ?, ?)"
                         " ON CONFLICT(id) DO UPDATE SET state = excluded.state, marked_on = excluded.marked_on",
                         (key, RETURN_MARKS[kind], today))
    elif kind == "payment_add":
        who, what = (re.sub(r"\s+", " ", str(a.get(k) or "")).strip() for k in ("who", "what"))
        amount = a.get("amount")
        if key.startswith("pay-") and who and isinstance(amount, (int, float)) and 0 < amount < 10000:
            conn.execute("INSERT OR IGNORE INTO payments_added (id, dir, who, what, amount, added_on) VALUES (?, ?, ?, ?, ?, ?)",
                         (key, "out" if a.get("dir") == "out" else "in", who[:40], what[:80] or "Payment", round(float(amount), 2), today))
    elif kind == "payment_settled":
        conn.execute("INSERT OR IGNORE INTO payment_marks (id, marked_on) VALUES (?, ?)", (key, today))
    elif kind == "payment_open":  # not settled after all
        conn.execute("DELETE FROM payment_marks WHERE id = ?", (key,))
    elif kind == "payment_remove":
        conn.execute("DELETE FROM payments_added WHERE id = ?", (key,))
        conn.execute("DELETE FROM payment_marks WHERE id = ?", (key,))
    elif kind == "needs_undo":  # he took back what to do with the leftover groceries & gas money
        conn.execute("DELETE FROM needs_cashins WHERE month = ?", (key,))
    elif kind == "return_add":
        t = conn.execute("SELECT COALESCE(t.merchant_name, t.name) AS what, -t.amount AS amount, COALESCE(t.authorized_date, t.date) AS day,"
                         " a.mask, t.logo_url FROM transactions t JOIN accounts a ON a.id = t.account_id"
                         " WHERE t.plaid_transaction_id = ? AND t.amount < 0", (key,)).fetchone()
        if t:
            part = a.get("amount")  # only some of the order is going back
            back = float(part) if isinstance(part, (int, float)) and 0 < part <= t["amount"] else t["amount"]
            conn.execute("INSERT INTO returns_added (id, what, amount, bought, mask, logo, by_date, added_on) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                         " ON CONFLICT(id) DO UPDATE SET by_date = excluded.by_date, amount = excluded.amount",
                         (key, t["what"], round(back, 2), t["day"], t["mask"], t["logo_url"], _day(a.get("by")), today))
            conn.execute("DELETE FROM return_marks WHERE id = ?", (key,))  # adding one again starts it over
    else:
        return False
    return True


def answer(raw: str) -> None:
    """
    Store answers sent from the page: a JSON list of {"id", "answer", "who"?, "note"?}.
    The note is for Claude to read; it never changes the arithmetic. "note" is a note on
    any charge he tapped, with no split answer; it goes to transaction_notes.
    It arrives as a workflow input, so anything malformed is dropped, not trusted.
    """
    # The page encrypts them before sending. Plain ones still
    # work, for a copy of the page saved before that.
    try:
        if raw.startswith("enc:"):
            b = raw[4:].strip()
            raw = unseal(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)), _key("WALLET_KEY")).decode()
        given = json.loads(raw or "[]")
    except Exception:  # malformed or made with another key; never print it
        print("answers: unreadable, skipped")
        return
    db.migrate()
    with db.connect() as conn:
        for a in given if isinstance(given, list) else []:
            # The page keeps each answer and sends it again until it sees its receipt in the
            # snapshot, so a run that GitHub cancels can't lose one. A receipt also means done:
            # the same answer arriving twice is only applied once.
            rid = str(a.get("rid") or "")[:40] if isinstance(a, dict) else ""
            if rid:
                if conn.execute("SELECT 1 FROM receipts WHERE rid = ?", (rid,)).fetchone():
                    continue
                conn.execute("INSERT INTO receipts (rid) VALUES (?)", (rid,))
            if isinstance(a, dict) and a.get("answer") == "route":
                cid = str(a.get("id", ""))[:40]
                note = str(a.get("note") or "").strip()[:500] or None
                future = a.get("future") if a.get("future") in wallet.ROUTES or a.get("future") == "later" else None
                leftover = a.get("leftover") if a.get("leftover") in wallet.ROUTES else None
                if cid not in {e["id"] for e in wallet.ENDED} or not future:
                    continue
                if future == "later":  # keep asking; just keep what he wrote
                    if note:
                        conn.execute("INSERT INTO messages (body) VALUES (?)", (f"[{cid}, deciding later] {note}",))
                    continue
                conn.execute("INSERT INTO category_choices (id, future, leftover, note, answered_on) VALUES (?, ?, ?, ?, ?)"
                             " ON CONFLICT(id) DO UPDATE SET future = excluded.future, leftover = excluded.leftover,"
                             " note = COALESCE(excluded.note, category_choices.note), answered_on = excluded.answered_on",
                             (cid, future, leftover, note, datetime.now(HOME).date().isoformat()))
                continue
            if isinstance(a, dict) and a.get("answer") in ("needs_add", "needs_keep"):
                key = str(a.get("id", ""))[:10]
                today = datetime.now(HOME).date()
                amount = wallet.leftover_for(conn, key, today) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", key) else None
                if amount is not None:
                    conn.execute("INSERT OR IGNORE INTO needs_cashins (month, answer, amount, answered_on) VALUES (?, ?, ?, ?)",
                                 (key, a["answer"][6:], amount, today.isoformat()))
                continue
            if isinstance(a, dict) and _mark(conn, a):
                continue
            if not isinstance(a, dict) or a.get("answer") not in ("split", "solo", "settled", "note"):
                continue
            pid = str(a.get("id", ""))[:80]
            row = conn.execute("SELECT id FROM transactions WHERE plaid_transaction_id = ?", (pid,)).fetchone()
            if not row:
                continue
            if a["answer"] == "note":
                text = str(a.get("note") or "").strip()[:500]
                if text:
                    conn.execute("INSERT INTO transaction_notes (transaction_id, note) VALUES (?, ?)"
                                 " ON CONFLICT(transaction_id) DO UPDATE SET note = excluded.note,"
                                 " updated_at = datetime('now')", (row[0], text))
                continue
            who = str(a["who"])[:40] if a.get("who") and a["answer"] == "split" else None
            note = str(a.get("note") or "").strip()[:500] or None
            try:  # what they owe, when it isn't half
                share = round(float(a["share"]), 2) if a.get("share") not in (None, "") and a["answer"] == "split" else None
            except (TypeError, ValueError):
                share = None
            if share is not None and not 0 < share < 10000:
                share = None
            conn.execute("INSERT INTO answers (plaid_transaction_id, answer, who, answered_on, note, share)"
                         " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(plaid_transaction_id) DO UPDATE SET"
                         " answer = excluded.answer, who = excluded.who, share = excluded.share,"
                         " note = COALESCE(excluded.note, answers.note)",
                         (pid, a["answer"], who, datetime.now(HOME).date().isoformat(), note, share))
        conn.commit()


def _paycheck(conn, start: date) -> dict | None:
    """The pay deposit that started this pay period, so the bar can show the whole check."""
    r = conn.execute(
        "SELECT t.amount, t.date FROM transactions t JOIN accounts a ON a.id = t.account_id"
        " WHERE a.mask = ? AND t.amount > 0 AND t.pfc_detailed = 'INCOME_SALARY'"
        " AND t.date BETWEEN ? AND ? ORDER BY t.amount DESC LIMIT 1",
        (wallet.BILLS_ACCOUNT, (start - timedelta(days=3)).isoformat(), (start + timedelta(days=3)).isoformat())).fetchone()
    return {"amount": round(float(r[0]), 2), "date": r[1]} if r else None


def bank_slug(name) -> str:
    """Which logo the page shows for an account, from the bank's name at Plaid."""
    n = (name or "").lower()
    if "omaha" in n or "fnbo" in n:
        return "fnbo"
    return next((k for k in ("chase", "ally", "barclays", "fidelity", "empower") if k in n), "")


# What the Story needs from a finished paycheck (a full copy would double the download).
RECAP_SKIPS = ("history", "calendar", "business", "budget", "paychecks", "accounts", "moves", "banks", "payments", "questions", "to_move", "recap")


def snapshot(conn, today: date, recap: bool = True) -> dict:
    s = wallet.summary(conn, today)
    start = date.fromisoformat(s["period_start"])
    s["rolled_over"], s["fund_over"] = wallet.carried(conn, s)
    three = today - timedelta(days=2)
    rows = wallet._rows(conn, min(start, three), today + timedelta(days=1))
    counted = [r for r in rows if wallet._is_spending(r)]

    def cost(rs):
        return round(wallet._cost(rs) - wallet._paid_back(rs), 2)

    # Newest first: by purchase day, then by when the charge first showed up that day.
    counted.sort(key=lambda r: (r["date"], r.get("seen") or ""), reverse=True)
    asked_log: list[dict] = []
    owing, paid_for, back, linked = _owed(conn, asked_log)
    # A refund that landed the same paycheck as its charge goes on that charge, like a payback does.
    rets, orders, bought = wallet.returns(conn, today), wallet.orders(conn), {r["pid"]: r for r in counted}
    for x in rets:
        c, z = bought.get(x.get("under")), bought.get(x.get("pid"))
        if c and z and x["bought"] == c["date"] and min(c["date"], z["date"]) >= start.isoformat():
            b = back.setdefault(c["pid"], {"paid": 0.0, "due": 0.0})
            b["paid"] += float(z["amount"])
            b.setdefault("by", []).append([z["pid"], round(float(z["amount"]), 2)])
            linked[z["pid"]] = linked.get(z["pid"], 0.0) + float(z["amount"])

    def label(r):
        """A Zelle back says who sent it and what for, not the bank's raw line."""
        m = re.search(r"zelle payment from ([a-z]+)", r["what"] or "", re.I)
        if float(r["amount"]) <= 0 or not m:
            name = r["what"] or "Charge"
            if "nayax" in name.lower():
                name = "Water machine (Nayax)"
            return name, None
        why = paid_for.get(r["pid"])
        return f"Zelle from {m.group(1).title()}", "Paid back · " + (" + ".join(why) if why else "what for? tell Claude")

    said = {r["pid"]: {"a": r["answer"], **({"share": r["share"]} if r["share"] else {})} for r in conn.execute(
        "SELECT plaid_transaction_id AS pid, answer, share FROM answers")}
    notes_by_pid = {r[0]: r[1] for r in conn.execute(
        "SELECT t.plaid_transaction_id, n.note FROM transaction_notes n JOIN transactions t ON t.id = n.transaction_id"
        " WHERE n.note IS NOT NULL AND TRIM(n.note) <> ''")}
    def entry(r):
        return {
        "id": r["pid"],
        "merchant": label(r)[0],
        "amount": round(float(r["amount"]), 2),
        "date": r["date"],
        "category": label(r)[1] or ("Groceries" if wallet.is_grocery(r) else "Gas" if wallet.is_gas_station(r) and abs(float(r["amount"])) >= wallet.GAS_MIN_FILLUP
                    else PRETTY.get(r["pfc_primary"] or "", (r["pfc_primary"] or "").replace("_", " ").title())),
        "pending": bool(r["pending"]),
        "tip": round(wallet._tip(r), 2),
        # Paid back on this charge so far, and what's still coming (from the owed list).
        "back": round(back.get(r["pid"], {}).get("paid", 0.0), 2),
        "back_due": round(back.get(r["pid"], {}).get("due", 0.0), 2),
        "linked": round(linked.get(r["pid"], 0.0), 2),  # on a Zelle back: the part shown on its charge
        "back_who": back.get(r["pid"], {}).get("who"),  # who still owes on it, for the story
        "back_by": back.get(r["pid"], {}).get("by"),  # the Zelles that paid it back, and how much of each
        "logo": r.get("logo") or None,  # the merchant's logo from Plaid, for the story
        "icon": r.get("cat_icon") or None,  # Plaid's category icon when there's no logo
        "raw": r.get("raw_name"),  # the bank's own line, for the story's details
        "mask": r.get("mask"),  # which card or account it was on
        "posted": r.get("posted"),
        "ans": said.get(r["pid"]),  # how he answered "was it split?", so he can take it back
        "part": r.get("split_note"),  # set when only part of the charge is spending money
        "note": notes_by_pid.get(r["pid"]),  # what he told Claude about it, so he can see it was saved
        # what the charge bought, with a small picture of each
        **({"items": [{"what": a, "amount": b, "pic": "brand:" + pic, "short": short} for a, b, pic, short in orders[r["pid"]]["items"]],
            **({"face": True} if orders[r["pid"]].get("face") else {})} if r["pid"] in orders else {}),
        }

    charges = [entry(r) for r in counted]  # the whole paycheck (and at least 3 days), for the where-it-went screen
    # The Charges screen's search: everything bought in the last four months, bills included. "x" marks
    # what doesn't come out of spending money. Transfers and card payments aren't purchases.
    have, history = {c["id"] for c in charges}, []
    for r in sorted(wallet._rows(conn, today - timedelta(days=120), today + timedelta(days=1)),
                    key=lambda r: (r["date"], r.get("seen") or ""), reverse=True):
        spends = wallet._is_spending(r)
        if r["pid"] in have or not r["pid"] or not (spends or (
                float(r["amount"]) < 0 and not r["is_transfer"] and r["transfer_kind"] not in ("card_payment", "self_transfer"))):
            continue
        have.add(r["pid"])
        e = {k: v for k, v in entry(r).items() if v not in (None, 0, 0.0, False, "") and k != "icon"}
        e["merchant"] = re.sub(r"(?i)^(zelle payment (?:to|from) .*?)\s+\w*\d{4,}\w*$", r"\1", e["merchant"])
        for k, same in (("posted", "date"), ("raw", "merchant")):  # nothing new to say
            if e.get(k) == e[same]:
                e.pop(k)
        history.append({**e, "amount": round(float(r["amount"]), 2), **({} if spends else {"x": True})})

    period = [r for r in counted if r["date"] >= start.isoformat() and not wallet._counts_as_payback(r)]
    ask_from = max(wallet.SPLIT_ASK_FROM, today - timedelta(days=14)).isoformat()
    questions = [{"id": r["pid"], "merchant": r["what"] or "Charge", "date": r["date"], "why": why,
                  "amount": round(-float(r["amount"]) + wallet._tip(r), 2), "pending": bool(r["pending"])}
                 for r in wallet._rows(conn, date.fromisoformat(ask_from), today + timedelta(days=1))
                 if (why := wallet.split_question(r))]
    needs = []
    env = s.get("needs_env")
    if env:  # the envelope era: this month so far against the monthly budget
        m0, m1 = wallet.needs_month(today)
        for l in wallet.needs_month_lines(conn, m0, m1, today):
            l["trips"] = [{"what": w, "gas": g} for w, g in wallet.trip_gas(m0, m1, today, lambda a, b: wallet.needs_spent(conn, "Gas", a, b + timedelta(days=1)))] if l["name"] == "Gas" else []
            l["month"] = "this paycheck"
            l["period"] = m0.isoformat()
            needs.append(l)
    for name, (budget, cats) in ([] if env else wallet.NEEDS.items()):
        if name == "Gas":  # small gas-station charges are snacks, not fill-ups
            hits = [r for r in period if wallet.is_gas_station(r) and abs(float(r["amount"])) >= wallet.GAS_MIN_FILLUP]
        else:
            hits = [r for r in period if wallet.is_grocery(r)]
        used = wallet._cost(hits)
        on = lambda a, b: wallet._cost([r for r in hits if a.isoformat() <= r["date"] <= b.isoformat()])
        trips = wallet.trip_gas(start, start + timedelta(days=14), today, on) if name == "Gas" else []
        budget += sum(g for _, g in trips)
        needs.append({"name": name, "budget": budget, "spent": round(used, 2),
                      "left": round(max(budget - used, 0), 2),
                      "trips": [{"what": w, "gas": g} for w, g in trips]})
    still_needed = 0.0 if env else sum(n["left"] for n in needs)  # the envelope already holds it

    fund_buys = wallet.fund_spent(conn)
    used_fund = sum(a for _, a in fund_buys)
    held = sum(a for _, a in wallet.FUND_HELD)
    credit = sum(a for _, a in wallet.FUND_CREDIT_TO_CONFIRM)
    back = sum(a for _, a in wallet.FUND_CREDITS)
    saved = wallet.FUND_SAVED + sum(x for d, x in wallet.FUND_REFILLS if d <= today)  # a refill counts from its payday
    left = wallet.fund_left(today, conn)
    fund = {"name": "Black Friday Fund", "saved": saved, "planned": saved,
            "spent": round(used_fund, 2), "held": round(held, 2), "credit": round(credit, 2),
            "added": wallet.fund_added(today),
            "left": round(left, 2), "left_planned": round(left, 2), "closes": wallet.FUND_CLOSE.isoformat(),
            "items": [{"what": w, "amount": a, "kind": "spent", **wallet.fund_look(w), **wallet.fund_info(w)} for w, a in fund_buys]
                     + [{"what": w, "amount": a, "kind": "held", **wallet.fund_info(w)} for w, a in wallet.FUND_HELD]
                     + [{"what": w, "amount": a, "kind": "back", **wallet.fund_look(w)} for w, a in wallet.FUND_CREDITS]
                     + [{"what": w, "amount": a, "kind": "credit"} for w, a in wallet.FUND_CREDIT_TO_CONFIRM]
                     + [{"what": w, "amount": a, "kind": "earlier", "note": n} for w, a, n in wallet.FUND_EARLIER],
            "watch": [{"what": w, "price": a, "note": n, "img": wallet.fund_info(w).get("img")} for w, a, n in wallet.FUND_WATCH],
            "show": today <= wallet.FUND_SHOW_UNTIL}

    banks = [dict(r) for r in conn.execute(
        "SELECT institution_name AS name, status, last_sync_at, last_sync_error, bank_seen_at FROM items")]
    flight = wallet.in_flight_adjust(conn, today)
    bills = wallet.upcoming_bills(conn, today, s, (owing or {}).get("all", 0.0))
    # Payday morning: the new cycle's bills are up but the deposit may not have reached Plaid. Count it.
    if today <= start + timedelta(days=5) and not _paycheck(conn, start):
        pay = bills["next"]["paycheck"]
        bills["now"]["pay_coming"] = pay
        for part in ("now", "next"):
            for k in ("left", "left_if_owed"):
                bills[part][k] = round(bills[part][k] + pay, 2)
    # Pay can land a day or two early (Dec 24, before a holiday Friday). It's in the balance already, so the
    # next cycle doesn't add it again, and payday's transfers can be made right away.
    nxt = date.fromisoformat(s["next_payday"])
    early = _paycheck(conn, nxt) if today < nxt else None
    if early:
        bills["next"].update(landed=early["date"], **{k: round(bills["next"][k] - bills["next"]["paycheck"], 2) for k in ("left", "left_if_owed")})
        bills["next"]["paycheck"] = early["amount"]
    # Charges since payday that never touched spending money, and what paid for each: the Story shows them all (Dec 24).
    by_pid, aside = {r["pid"]: r for r in rows}, []
    for h in history:
        if h.get("x") and h["amount"] < 0 and start.isoformat() <= h["date"] and h["id"] in by_pid:
            aside.append({**h, "by": wallet.paid_by(by_pid[h["id"]], fund_buys, bills["now"]["items"])})
    for r in counted:  # the fund's part of a split charge
        if r.get("fund_part") and r["date"] >= start.isoformat():
            aside.append({"id": r["pid"], "merchant": label(r)[0], "date": r["date"], "amount": -r["fund_part"], "logo": r.get("logo") or None, "whole": r["split_of"],
                          "by": {"src": "fund", "what": next((w for f, x, _, _, _, w in wallet.SPLITS if x == r["split_of"] and f in (r["what"] or "").lower()), "")}})
    # Card payments and moves to savings since payday: the Story shows them in their own spot, and they never move the number.
    moved_out = wallet.moved_out(conn, start, today + timedelta(days=1))
    to_move = wallet.money_moves(conn, today)
    cover = wallet.checking_cover(conn, today, bills, to_move)
    to_move += cover.pop("moves")
    if early:
        to_move += [m for m in wallet.money_moves(conn, nxt) if m["kind"] == "payday"]
    if cover["short"]:
        cover["why"] = wallet.short_why(conn, today, s, owing, bills, cover["short"], PRETTY)
    return {
        **s,
        "today": today.isoformat(),
        # Spending money on payday if nothing else is bought before it: the open dot at the end of the day line.
        "next_start": wallet.summary(conn, date.fromisoformat(s["next_payday"]))["allowance"],
        "fund_change": wallet.fund_change(conn, start),
        # The finished paycheck's story, for its first three days after (all three reviewers, Dec 24).
        "recap": {k: v for k, v in snapshot(conn, start - timedelta(days=1), False).items() if k not in RECAP_SKIPS} | {"ended": [], "done": True}
        if recap and (today - start).days < 3 else None,
        "spent_today": cost([r for r in counted if r["date"] == today.isoformat()]),
        "spent_3d": cost([r for r in counted if r["date"] >= three.isoformat()]),
        "charges": charges,
        "history": history,
        "aside": aside,
        "moved_out": moved_out,
        # Answers this run has: the page can stop sending these.
        "got": [r[0] for r in conn.execute("SELECT rid FROM receipts WHERE at >= datetime('now', '-14 days')")],
        "cover": cover,
        "cushion": wallet.cushion(today),  # money he's holding back: shown, never spendable
        "needs": needs,
        "accounts": [{"name": wallet.NICKNAMES.get(r["mask"], r["name"]), "mask": r["mask"], "type": r["type"],
                      "bank": bank_slug(r["bank"]),
                      # As it will be once the money on the way lands (his ask, Nov 28).
                      # Cards: pending charges count too (his rule: pending is spent).
                      "balance": round((r["available_balance"] if r["type"] == "depository" and r["available_balance"] is not None
                                        else r["current_balance"] or 0) + flight["adj"].get(r["mask"], 0.0)
                                       + (wallet.card_pending(conn, r["id"], r["mask"])["add"] if r["type"] == "credit" else 0.0), 2),
                      "on_way": flight["notes"].get(r["mask"], []),
                      "as_of": r["last_synced_at"], **({"pending": wallet.card_pending(conn, r["id"], r["mask"])}
                                                      if r["type"] == "credit" else {})}
                     for r in conn.execute(
                         "SELECT a.id, a.name, a.mask, a.type, a.current_balance, a.available_balance, a.last_synced_at,"
                         " i.institution_name AS bank FROM accounts a LEFT JOIN items i ON i.id = a.item_id"
                         " WHERE a.type = 'depository' OR COALESCE(a.current_balance, 0) <> 0"
                         " ORDER BY a.type, a.current_balance DESC")],
        "moves": [{"date": r["date"], "amount": round(float(r["amount"]), 2), "what": r["what"], "account": r["acct"]}
                  for r in conn.execute(
                      "SELECT t.date, t.amount, COALESCE(t.merchant_name, t.name) AS what, a.name || ' ' || a.mask AS acct"
                      " FROM transactions t JOIN accounts a ON a.id = t.account_id"
                      " WHERE t.date >= ? AND t.transfer_kind = 'self_transfer' AND t.amount < 0"
                      " ORDER BY t.date DESC LIMIT 8", ((today - timedelta(days=21)).isoformat(),))],
        "free": round(s["left"] - still_needed, 2),
        "fund": fund,
        "returns": rets,
        "business": wallet.business(),
        "needs_leftover": wallet.needs_leftover(conn, today),
        "ended": wallet.ended_open(conn),
        "calendar": [{**e, "done": True, "amount": early["amount"]} if early and e["kind"] == "payday" and e["date"] == s["next_payday"] else e
                     for e in wallet.money_calendar(conn, today)],
        "needs_from": wallet.NEEDS_FROM.isoformat(),
        "owed": owing,
        "payments": payments(conn, asked_log),
        "bills": bills,
        "budget": wallet.monthly_budget(conn, today),
        "paychecks": wallet.paycheck_flow(conn, today),
        "to_move": to_move,
        "paycheck": _paycheck(conn, start),
        # Even bills (his rule, Nov 28): this paycheck's halves, set aside on payday.
        "even": {"era": start >= wallet.EVEN_FROM,
                 "lines": [{"what": re.sub(r" \(.*\)$", "", x["what"]) + " (half)", "amount": x["amount"]}
                           for x in wallet.even_bills(start)]
                          + ([{"what": n.replace(", your half", "") + " (half)", "amount": round(x / 2, 2)}
                              for n, x in wallet.OTHER_MONTHLY] if wallet.even_bills(start) else [])
                          + ([{"what": "Bills money for December", "amount": wallet.EVEN_START_BILLS}]
                             if start == wallet.EVEN_START else [])},
        "questions": questions,
        # "login" needs him to sign in to the bank again; anything else is a hiccup the next run retries.
        "banks": [{"name": b["name"], "slug": bank_slug(b["name"]), "ok": b["status"] == "healthy", "seen": b["bank_seen_at"],
                   **({} if b["status"] == "healthy" else {"login": bool(re.match(
                       r"ITEM_LOGIN_REQUIRED|PENDING_|ACCESS_NOT_GRANTED|USER_PERMISSION|ITEM_NOT_FOUND", b["last_sync_error"] or ""))})}
                  for b in banks],
        "updated": datetime.now(HOME).isoformat(timespec="seconds"),
    }


def add_logos(data: dict) -> bytes:
    """Give every purchase its store's logo: the bank's, else the same store's from another charge, else
    ours as "brand:name". Returns the pictures; data["logos"] is their version."""
    have = json.loads(BRANDS.read_text(encoding="utf-8")) if BRANDS.exists() else {}

    def ours(name, raw=""):
        name = (name or "").lower()
        text = name + " " + (raw or "").lower()
        return next((k for k, b in have.items() for n in b["names"] if (name == n[1:] if n[0] == "=" else n in text)), None)

    looks = (data, data.get("recap") or {})
    rows = [t for w in looks for part in ("charges", "history", "aside") for t in w.get(part) or []]
    same = {}
    for t in rows:
        if t.get("logo"):
            same.setdefault(t["merchant"].lower(), t["logo"])
    for t in rows:
        k = ours(t["merchant"], t.get("raw"))
        if k and have[k].get("first"):  # the bank only knows the delivery app
            t["logo"] = "brand:" + k
        elif not t.get("logo") and (pic := same.get(t["merchant"].lower()) or (k and "brand:" + k)):
            t["logo"] = pic
    for t in (t for w in looks for t in w.get("aside") or []):  # a Zelle or Cash App that paid a bill shows the bill's own logo
        if re.match(r"(?i)zelle|cash app|venmo", t["merchant"]) and t["by"]["what"]:
            t["logo"] = "brand:" + k if (k := ours(t["by"]["what"])) else None
            t["named"] = True
    bills = [e for e in data.get("calendar") or [] if e["kind"] == "bill"]
    for w in looks:
        b = w.get("bills") or {}
        bills += [i for part in ("now", "next") for i in (b.get(part) or {}).get("items") or [] if not i.get("move")] + ((w.get("even") or {}).get("lines") or [])
        why = [p for part in ("now", "next") for i in (b.get(part) or {}).get("items") or [] for p in i.get("why") or [] if not p.get("total")]
        bills += why + [q for p in why for q in p.get("parts") or []]
    for e in bills:
        if k := ours(e.get("what") or e.get("t")):
            e["logo"] = "brand:" + k
    pics = json.dumps({k: b["pic"] for k, b in have.items()}, sort_keys=True).encode()
    data["logos"] = hashlib.sha256(pics).hexdigest()[:12] if have else None
    return pics


def run() -> None:
    from . import sync, transfers

    db.migrate()
    out = sync.sync_all(live=os.environ.get("LIVE") == "1")
    sync.backfill_purchase_dates()
    sync.backfill_logos()
    out["transfers"] = transfers.run()
    print(json.dumps({k: v for k, v in out.items() if k != "transfers"}))  # counts only, no money
    with db.connect() as conn:
        data = snapshot(conn, datetime.now(HOME).date())
    data["errors"] = out["errors"]
    LOGOS.write_text(base64.b64encode(seal(add_logos(data), _key("WALLET_KEY"))).decode())
    # The page's own version. An app left open keeps running the page it started with, so when this
    # doesn't match the one it has, it reloads itself (Dec 23: an old page showed new numbers wrong).
    page = ROOT / "docs" / "index.html"
    html = page.read_text(encoding="utf-8")
    data["page"] = hashlib.sha256(html.encode()).hexdigest()[:12]
    if os.environ.get("GITHUB_ACTIONS"):
        page.write_text(html.replace('data-page="local"', f'data-page="{data["page"]}"', 1), encoding="utf-8")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(base64.b64encode(seal(json.dumps(data).encode(), _key("WALLET_KEY"))).decode())


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "open":
        config.DATABASE_PATH.write_bytes(unseal(SEALED_DB.read_bytes(), _key("DB_KEY")))
    elif cmd == "seal":
        SEALED_DB.write_bytes(seal(config.DATABASE_PATH.read_bytes(), _key("DB_KEY")))
    elif cmd == "run":
        run()
    elif cmd == "answer":
        answer(os.environ.get("ANSWERS", ""))
    elif cmd == "readnotes":
        read_notes()
    elif cmd == "notes":
        notes()
    elif cmd == "owe":
        OWED.write_bytes(seal(OWED_PLAIN.read_bytes(), _key("DB_KEY")))
