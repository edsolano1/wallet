"""
The spending money number, as Eddie actually defines it.

This mirrors his "Eddie's Wallet" page, which until now read from Monarch. The
whole point of this project is to stop paying Monarch, so the same arithmetic
runs here on Plaid data instead.

His model, in his words, is NOT "balance minus commitments". It is an allowance:

  - $1,700 a month of flexible spending money. That is his $1,905 budget less
    $175 of subscriptions and the $30 parking spot, both of which are bills.
  - Paid every other Friday, so each paycheck carries 1700 * 12 / 26 = $784.62.
  - Rent, student loans, insurance, subscriptions, the parking spot, card
    payments, transfers and paybacks NEVER count against it. They are covered
    before this number exists.
  - Gas, groceries, restaurants and the rest of day to day life DO count.
  - Whatever is left at the end of a pay period rolls into the next one, and an
    overspend is carried forward as a debt against the next one.
  - Money set aside for the Black Friday Fund comes off the top.
"""

import re
from datetime import date, timedelta

from . import db

MONTHLY_BUDGET = 1700.00
PER_PERIOD = MONTHLY_BUDGET * 12 / 26          # 784.62, fortnightly pay
PAY_ANCHOR = date(2026, 10, 30)                # a known payday, Vertex pays alternate Fridays
TIP_RATE = 0.20
TIP_MIN = 30.00

# Set aside off the top, by the payday that period starts on.
# Refill from the Nov 27 paycheck's spending money (Nov 24): he's buying the Black Friday clothes,
# board, heater and bins now and letting the fund go negative; the cushion stays untouched.
# Exact: the orders came to $224.44 against $114.45 left.
# Nov 26 (his answer): $450 more for Black Friday buys.
# Nov 28 (his words): the transfer is $450 flat, not $559.99. The $109.99 the fund was over comes out
# of that $450; he won't top it up, because the fund is fun money and nothing breaks if it runs short.
# It's the last Black Friday transfer; what's left rolls into the wallet when the fund closes.
FUND_REFILLS = [(date(2026, 11, 27), 450.00)]
# Short lines for the Set aside screen: what the refill is.
FUND_REFILL_WHY = {date(2026, 11, 27): ["Last Black Friday transfer", "($109.99 already spent)"]}
SET_ASIDE = {date(2026, 10, 30): 425.00, date(2026, 11, 13): 425.00, **{d: x for d, x in FUND_REFILLS}}
SET_ASIDE_LABEL = "for the Black Friday Fund"
# The $425 a paycheck that went to Black Friday stays in spending money from Nov 27 on, unassigned,
# until he picks a home for it (his words, Nov 24). Set "home" when he decides; the flag then goes.
FREED = {"amount": 425.00, "from": date(2026, 11, 27), "home": None}

# When a category ends, the app asks where its money goes (his feature, Nov 24): the money left in it
# and the per-paycheck amount it used to take. Answers live in `category_choices`; "later" re-asks
# each payday. A route other than "wallet" comes off the top of each paycheck from the one he answered in.
ENDED = [{"id": "black-friday", "name": "Black Friday", "per_check": FREED["amount"], "from": FREED["from"], "left": 0.0}]
ROUTES = {"loan": "Student loan saving", "cushion": "Cushion", "ally": "Ally Savings", "wallet": "Keep in spending money"}
ROUTE_TO = {"loan": ("Ally Savings ··2617", r"ally"), "cushion": ("Chase Savings ··6725", r"to sav|6725"),
            "ally": ("Ally Savings ··2617", r"ally")}


def category_choices(conn) -> dict:
    try:
        return {r["id"]: dict(r) for r in conn.execute("SELECT * FROM category_choices")}
    except Exception:  # an older database without the table
        return {}


def routed(conn, payday: date) -> list[dict]:
    """Per-paycheck money from ended categories he sent somewhere, for the paycheck starting `payday`."""
    ch, out = category_choices(conn), []
    for e in ENDED:
        c = ch.get(e["id"])
        if not c or c["future"] not in ROUTE_TO:
            continue
        if payday >= max(e["from"], period_for(date.fromisoformat(c["answered_on"]))[0]):
            out.append({"id": e["id"], "what": ROUTES[c["future"]], "from_name": e["name"], "amount": e["per_check"],
                        "to": ROUTE_TO[c["future"]][0], "pattern": ROUTE_TO[c["future"]][1]})
    return out


def ended_open(conn) -> list[dict]:
    """Ended categories still waiting for his answer."""
    ch = category_choices(conn)
    return [{"id": e["id"], "name": e["name"], "per_check": e["per_check"], "left": e["left"], "routes": ROUTES}
            for e in ENDED if e["id"] not in ch]

# The Black Friday Fund as he runs it (his update, 2026-11-20). The real money is the $450 he
# moved Chase -> Ally Spending on Nov 16 and back to Chase checking on Nov 20 (lands Nov 23);
# that transfer is not spending money. The first $450 bought the monitor and is done.
# SET_ASIDE above is only what came off his spending money; this is what the fund holds.
# Plus $75 he added on Nov 22 from unassigned checking (to Chase Savings) for two more items.
FUND_SAVED = 525.00
# Dec 4 (his call): the loan drops to the minimum, so $185 a paycheck ($350 - $165) stops going to Ally.
# It goes to the fund to cover the watch until the fund is back to $0, then stops. It doesn't come
# out of spending money. Cash from selling stuff goes in FUND_CREDITS when it comes in.
# Dec 5: Dec 25 grew to $91.37 for the Secret Santa gift. Dec 5: both returns dropped off (Amazon emails),
# so the $134.28 in refunds covers that much and the loan money needed drops by the same; the rest stays in the wallet.
FUND_FROM_LOAN = [(date(2026, 12, 11), 142.09)]
FUND_SPENT = [
    # Two Amazon orders on Nov 20 (order emails): 114-5226929-2324258 and 114-8570827-7062625.
    ("Trimmer, Amazon", 104.73),
    ("Feetures quarter socks, 3-pack, Amazon", 38.56),
    ("Prime, one month (ends Dec 20)", 14.99),
    # Order sp-5798420, $37.64: $34.68 on a MicroPerfumes gift card, the rest on Sapphire.
    ("MicroPerfumes, after the gift card", 2.96),
    # Order 114-3562857-5901814 (Nov 24), Prime Visa: $43.20 + $3.93 tax, charged when it ships.
    ("Feetures crew socks, 3 pairs, Amazon", 47.13),
    # Nov 24, Prime Visa, $224.44 in four Amazon orders charged as they ship; tax split by price.
    ("SoliSnug desk heater (business expense), Amazon", 68.72),  # 114-5359773-1945839
    ("RAINHOL ironing board, Amazon", 52.85),                    # 114-5359773-1945839
    ("Rolling under-bed bins, 2-pack, Amazon", 36.16),           # 114-0739792-1372252
    ("UA Storm Liner gloves, Amazon", 17.58),                    # 114-0739792-1372252
    ("UA Velocity quarter-zip, Amazon", 29.55),                  # 114-9989667-9882661
    ("UA Tech 2.0 half-zip, Amazon", 19.58),                     # 114-3420614-6446634, arrives Dec 1
    # Nov 26, logitech.com order US05227819 (refurbished): $89.99 - $18 educator code + $6.55 tax, on a Visa.
    ("Logitech MX Master 4 mouse (business expense), Logitech", 78.54),
    # Nov 29, feetures.com through the Shop app, Sapphire: $56.52 + $5.14 tax - $15 Shop welcome promo.
    ("Feetures crew socks, 4 pairs, feetures.com", 46.66),
    # Nov 30, order 114-6345976-5971402, $60.78 for two items; tax split by price ($38.22 and $17.49).
    # Both are the fund's: face products bought in the Black Friday window go here, like the trimmer (Dec 1).
    ("Dracula throw (white elephant gift), Amazon", 41.70),
    ("La Roche-Posay moisturizer, Amazon", 19.08),
    # Nov 30, order 114-3989009-6832242: the same quarter-zip for $17.48 + tax. The first one
    # ($29.55) goes back, so the fund saves $8.89 once that refund lands.
    ("UA Velocity, replacement, Amazon", 20.66),
    # Dec 3, Samsung order US261125-56152307 on the Samsung card (..1271): $354.92 edu price - $100 Classic 6
    # trade-in + $29.82 tax - $10.07 points. For testing the app. If the Classic 6 isn't mailed back, Samsung charges $100.
    ("Galaxy Watch Ultra2 (business expense), Samsung", 384.74),
]
# Ordered but charged only when it ships: kept out of what's left so the fund doesn't look bigger.
# Dec 5 (his words): the fund is over; nothing more gets bought from it except a Secret Santa gift, ~$50.
FUND_HELD = [("Philips i9000 shaver", 218.18), ("Secret Santa gift", 50.00)]
# Money back into the fund that he has confirmed. The ~$16 Amazon card overpayment credit
# was used against the $143.30 Amazon order (confirmed Nov 20).
FUND_CREDITS = [("Amazon card credit, used on the order", 16.00),
                # Dec 3 monitor re-buy: $25 of it went on a gift card, so $25 of the $300 cash back is the fund's (Dec 4).
                ("Monitor re-buy, gift card part (cash)", 25.00),
                # Dec 5: both dropped off; Amazon refunds them to the 4713 Visa by Dec 6 (drop-off emails).
                ("UA Velocity return, Amazon", 29.55),  # order 114-9989667-9882661
                ("Manscaped trimmer return, Amazon", 104.73)]  # order 114-5226929-2324258, defective
# Money he expects back into the fund but hasn't seen land.
FUND_CREDIT_TO_CONFIRM = []
# The Dec 3 monitor return gave back $300 in cash; the re-buy put that $300 on the cards instead,
# so depositing it just covers those cards. Not a fund credit (Dec 4).
# Bought with the first $450 (closed), shown for the record only; not in the $525.
# Receipt Nov 8: $709.14 = $409.14 on the Samsung card + $300 cash from the Costco returns.
FUND_EARLIER = [("Acer X32 X monitor, Micro Center", 709.14, "$409.14 on the Samsung card + $300 cash")]
# Watching for a price (from the Shopping chat, Nov 23): (what, price now, note). From the fund unless noted.
FUND_WATCH = [
    ("Acer X32 X monitor", 649.99, "Paid $709.14 at Micro Center. Amazon is $649.99 now; if it drops below that, reorder on Amazon and return by Dec 8."),
    ("Philips i9000 shaver", 199.99, "Ordered on Amazon for $218.19; switch if it's under $199.99 elsewhere."),
    ("Babbel Lifetime", 199.20, "Buy at $159 or less. Probably won't fit the fund."),
]
# The fund is temporary: its home tile goes away after this day.
FUND_SHOW_UNTIL = date(2027, 1, 31)
# Whatever is left in the fund goes back into spending money (his rule, Nov 26). It closes on the
# first payday after the Jan 31 return window, so late refunds land in the fund first.
FUND_CLOSE = date(2027, 2, 5)


# A picture and where each item stands, for the fund screen (his ask, Nov 28). Matched on a piece of
# the item's name; "img" is the product photo from the order email, "status" replaces the small line.
FUND_INFO = [
    # Pictures from his Amazon order history and the Logitech, MicroPerfumes and Micro Center emails;
    # delivery from the Delivered emails and the Shopping chat's check of the order pages, as of Nov 29.
    ("trimmer", {"img": "https://m.media-amazon.com/images/I/71yC0jXOtZL._SS160_.jpg", "delivered": True, "status": "Returned (defective), $104.73 refund to the 4713 Visa"}),
    ("feetures quarter", {"img": "https://m.media-amazon.com/images/I/71spzRQA4DL._SS160_.jpg", "delivered": True, "status": "Delivered Nov 23"}),
    ("feetures.com", {"status": "Ordered Nov 29, not shipped yet, due about Dec 8"}),
    ("feetures crew", {"img": "https://m.media-amazon.com/images/I/71LtJFLcFDL._SS160_.jpg", "delivered": True, "status": "Delivered Nov 25"}),
    ("solisnug", {"img": "https://m.media-amazon.com/images/I/71LP+b7ymLL._SS160_.jpg", "delivered": True, "status": "Delivered Nov 27"}),
    ("rainhol", {"img": "https://m.media-amazon.com/images/I/61SFj1A7vLL._SS160_.jpg", "delivered": True, "status": "Delivered Nov 27"}),
    ("under-bed bins", {"img": "https://m.media-amazon.com/images/I/71MiJvCkMOL._SS160_.jpg", "delivered": True, "status": "Delivered Nov 25"}),
    ("storm liner", {"img": "https://m.media-amazon.com/images/I/41aDehYgDzL._SS160_.jpg", "delivered": True, "status": "Delivered Nov 25"}),
    ("velocity, replacement", {"img": "https://m.media-amazon.com/images/I/41woFzWfA8L._SS160_.jpg", "status": "Ordered Nov 30"}),
    ("velocity", {"img": "https://m.media-amazon.com/images/I/41woFzWfA8L._SS160_.jpg", "delivered": True, "status": "Returned, $29.55 refund to the 4713 Visa"}),
    ("dracula", {"status": "Ordered Nov 30"}),
    ("galaxy watch", {"status": "Ordered Dec 3. Mail the Classic 6 back or Samsung charges $100"}),
    ("la roche-posay", {"status": "Ordered Nov 30"}),
    ("tech 2.0", {"img": "https://m.media-amazon.com/images/I/81dcY+R-l2L._SS160_.jpg", "status": "Shipped, UPS, arriving Tue Dec 1"}),
    ("mx master", {"img": "https://resource.logitech.com/content/dam/logitech/en/products/refurbished/mx-master-4-refurbished/graphite/mx-master-4-refurb-graphite-top-angle-gallery-1.png", "status": "Shipped Nov 27, FedEx, on the way"}),
    ("microperfumes", {"img": "https://cdn.shopify.com/s/files/1/0755/3607/2955/files/mp-4532-1000px-005_compact_cropped.jpg?v=1771543702", "delivered": True, "status": "Delivered Nov 27"}),
    ("i9000", {"img": "https://m.media-amazon.com/images/I/71Fc-pUr38L._SS160_.jpg"}),
    ("acer x32", {"img": "https://90a1c75758623581b3f8-5c119c3de181c9857fcb2784776b17ef.ssl.cf2.rackcdn.com/0680741_707018.jpg"}),
]


# The business started Jan 1, 2026 (his decision). Business write-offs for the year (Dec 6, his ask: a section in the app, so he doesn't keep them in a chat).
# Amounts are what he writes off: the business share, not the full price. From his Duet list, Dec 6.
# Gift cards and card points count as paid (his rule, Dec 11: "that's my money that should go into the
# expense report for the business"). Coupons, promo codes and trade-ins still come out.
# (group, date or None, what, where, write-off, note)
BUSINESS_YEAR = 2026
BUSINESS_EXPENSES = [
    # One row per item or charge (his rule, Dec 6: no lumped items, bookkeeping is itemized).
    ("Office equipment", "2026-02-05", "Logitech MX Brio webcam (refurbished)", "Logitech", 98.18,
     "$89.99 + its share of the $17.06 tax, order US02943490. Order paid through PayPal (Global-e): $140.76 MGM card + $63.78 PayPal balance"),
    ("Office equipment", "2026-02-05", "Logitech Litra Beam LX light", "Logitech", 106.36, "$97.49 + its share of the tax, same order as the webcam"),
    ("Office equipment", "2026-02-09", "Aloudy chair armrest pads", "Amazon", 20.72, "Order 111-4265770-7907452: $18.99 + 9.09% tax, points counted (the $14.72 card charge was after points, with dish pods)"),
    ("Office equipment", "2026-02-11", "ErgoFocus monitor-top camera mount", "Amazon", 25.08, "Order 111-8995442-3528252, with tax"),
    ("Office equipment", "2026-02-24", "VIVO standing desk", None, 364.57, None),
    ("Office equipment", "2026-03-04", "VIVO pneumatic monitor pole arm", "Amazon", 54.53, "Order 111-3331235-3672230: $49.99 + 9.09% tax, points counted (the $50.05 card charge for 3 items was after points)"),
    ("Office equipment", "2026-04-18", "Univivi under-desk cable tray", "Amazon", 55.95, "Order 114-4773240-4122630, its share of the $170.97 total with tax"),
    ("Office equipment", "2026-04-18", "UGREEN Cat 8 ethernet cable", "Amazon", 10.7, "Same order as the cable tray, with tax"),
    ("Office equipment", "2026-05-02", "MOJAY chair", None, 152.72, None),
    ("Office equipment", "2026-06-26", "HDMI cables, 2-pack", None, 8.09, None),
    ("Office equipment", "2026-07-02", "UGREEN 7-in-1 docking station", "Amazon", 31.63, "Order 114-0127254-0304218, with tax"),
    ("Office equipment", "2026-09-11", "KDD vertical laptop stand (with drawer)", "Amazon", 16.30, "Order 114-2579055-0784229: $26.75 paid for both after discounts and tax, split by price ($24.95 list)"),
    ("Office equipment", "2026-09-11", "Logitech G440 mouse pad", "Amazon", 10.45, "Same order as the stand ($15.99 list)"),
    ("Office equipment", "2026-11-24", "SoliSnug desk heater", "Amazon", 68.72, None),
    ("Office equipment", "2026-11-26", "Logitech MX Master 4 mouse (refurbished)", "Logitech", 78.54, "Black Friday Fund"),
    ("Office equipment", "2026-12-03", "Acer Predator monitor", "Micro Center", 709.14,
     "Re-bought Dec 3 ($684.14 Sapphire + $25 gift card) after returning the Nov 8 one"),
    ("Office equipment", "2026-12-11", "FIFINE BM66T mic arm", "Amazon", 63.81, "Order 114-0009070-2514648, with tax. Paid with gift card + Prime Visa points"),
    ("Office equipment", "2026-12-11", "Amazon Basics 10 ft USB-C cable (mic)", "Amazon", 11.44, "Same order as the mic arm"),
    ("Office equipment", "2026-12-11", "SUNGUY 2 ft USB-C cable (webcam)", "Amazon", 9.26, "Order 114-0835950-3377805, with tax. Gift card + 4713 Prime Visa"),
    ("Phones & devices", "2026-07-28", "Galaxy Z Fold8 Ultra", "Samsung", 536.25,
     "50% of $1,072.50, its share of the $1,092.27 order (after the S25 Ultra trade-in), order US260707-57118369"),
    ("Phones & devices", "2026-07-28", "360 Stand Magnet", "Samsung", 9.89, "50% of $19.77, same order as the Fold"),
    ("Phones & devices", None, "Fold screen protector", None, 9.54, "50%"),
    ("Phones & devices", None, "Fold case", None, 16.36, "50%"),
    ("Phones & devices", None, "Anker charging station", None, 32.72, "50%"),
    ("Phones & devices", "2026-10-07", "SHOKZ OpenDots 2 headphones", "Amazon", 69.80, "40%"),
    ("Phones & devices", "2026-12-03", "Galaxy Watch Ultra2", "Samsung", 394.81, "For testing. $384.74 on the Samsung card + $10.07 in Samsung points"),
    ("Software & subscriptions", "2026-01-29", "ChatGPT Plus", "OpenAI", 21.82, None),
    ("Software & subscriptions", "2026-03-28", "ChatGPT Plus", "OpenAI", 21.82, None),
    ("Software & subscriptions", "2026-05-14", "Jefit", None, 17.50, "50%"),
    ("Software & subscriptions", None, "Claude, May to Jul", "Anthropic", 24.03,
     "40%, from Duet. Not split by month yet: the receipts aren't in Gmail and the bank data starts Aug 10"),
    ("Software & subscriptions", "2026-08-16", "Claude Pro", "Anthropic", 17.46, "80% of $21.82"),
    ("Software & subscriptions", "2026-08-20", "Claude Max (upgrade)", "Anthropic", 71.98, "80% of $89.97"),
    ("Software & subscriptions", "2026-09-20", "Claude Max", "Anthropic", 87.28, "80% of $109.10"),
    ("Software & subscriptions", "2026-10-20", "Claude Max", "Anthropic", 87.28, "80% of $109.10"),
    ("Software & subscriptions", "2026-11-20", "Claude Max", "Anthropic", 87.28, "80% of $109.10"),
    ("Phone & internet", "2026-01-19", "Verizon (phone)", "Verizon", 52.66, "50% of $105.32 paid"),
    ("Phone & internet", "2026-02-19", "Verizon (phone)", "Verizon", 52.66, "50% of $105.32 paid"),
    ("Phone & internet", "2026-03-19", "Verizon (phone)", "Verizon", 52.66, "50% of $105.32 paid"),
    ("Phone & internet", "2026-04-19", "Verizon (phone)", "Verizon", 52.64, "50% of $105.27 paid"),
    ("Phone & internet", "2026-05-19", "Verizon (phone)", "Verizon", 52.65, "50% of $105.29 paid"),
    ("Phone & internet", "2026-06-21", "Verizon (phone)", "Verizon", 52.65, "50% of $105.29 paid"),
    ("Phone & internet", "2026-07-19", "Verizon (phone)", "Verizon", 27.67, "50% of $55.33 paid"),
    ("Phone & internet", "2026-08-19", "Verizon (phone + home internet)", "Verizon", 53.02, "50% of $106.03 paid"),
    ("Phone & internet", "2026-09-21", "Verizon (phone + home internet)", "Verizon", 51.78, "50% of $103.55 paid"),
    ("Phone & internet", "2026-10-19", "Verizon (phone + home internet)", "Verizon", 51.12, "50% of $102.23 paid"),
    ("Phone & internet", "2026-11-19", "Verizon (phone + home internet)", "Verizon", 50.95, "50% of $101.90 paid"),
    ("Office supplies", "2026-05-04", "Gueevin 4x6 sticky notes, 6-pack", "Amazon", 12.89, "$11.99 + its share of tax, order 114-6427779-4157068"),
    ("Office supplies", "2026-05-04", "GETHPEN fine-point gel pens, 3 colors", "Amazon", 5.79, "$5.38 + its share of tax, same order"),
    ("Office supplies", "2026-12-11", "HP 48A toner", "Amazon", 17.34, "Order 114-0835950-3377805, with tax. 100% business"),
    ("Office supplies", "2026-12-11", "Packing tape", "Amazon", 15.49, "Same order as the toner, with tax. 100% business"),
    ("Startup costs", None, "Canva Pro (2025)", "Canva", 30.00, "Paid before the Jan 1, 2026 start, so it counts in 2026"),
]
# Business costs not on the list yet, or to check. None = amount not known.
BUSINESS_TO_ADD = [
    ("Office supplies, the rest of Duet's $24.36", 5.68, "The May 4 order shows only the sticky notes and pens ($18.68). Was there another office item?"),
    ("Claude, December", None, "About $87.28 (80% of $109.10), charged around Dec 20"),
    ("Verizon (phone + home internet), December", None, "About $53.08 (50% of $106.16), charged around Dec 19"),
]


def _bill_amt(bill, due):
    """A bill's expected amount for the month it's due (`months` overrides the usual amount)."""
    return bill.get("months", {}).get(due.strftime("%Y-%m"), bill["amount"])


def business() -> dict:
    groups = []
    for g in dict.fromkeys(x[0] for x in BUSINESS_EXPENSES):
        items = [{"date": d, "what": w, "where": wh, "amount": a, "note": n}
                 for gg, d, w, wh, a, n in BUSINESS_EXPENSES if gg == g]
        items.sort(key=lambda i: i["date"] or "9999")
        groups.append({"name": g, "total": round(sum(i["amount"] for i in items), 2), "items": items})
    return {"year": BUSINESS_YEAR, "total": round(sum(x[4] for x in BUSINESS_EXPENSES), 2), "groups": groups,
            "to_add": [{"what": w, "amount": a, "note": n} for w, a, n in BUSINESS_TO_ADD]}


def fund_info(what: str) -> dict:
    low = what.lower()
    for key, info in FUND_INFO:
        if key in low:
            return dict(info)
    return {}


def fund_left(today: date) -> float:
    """What the fund has left: saved plus refills so far, less spent and held, plus money back."""
    saved = (FUND_SAVED + sum(x for d, x in FUND_REFILLS if d <= today)
             + sum(x for d, x in FUND_FROM_LOAN if d <= today))
    return (saved - sum(a for _, a in FUND_SPENT) - sum(a for _, a in FUND_HELD)
            + sum(a for _, a in FUND_CREDITS))


def fund_over_uncovered() -> float:
    """How far over the fund still ends up after every refill planned for it, loan money included.
    His rule (Dec 4): that part comes out of spending money right away, so the main screen never
    shows money he doesn't have. Taken once, from the paycheck on screen; at FUND_CLOSE fund_back
    settles it instead."""
    return max(0.0, -round(fund_left(FUND_CLOSE), 2))

# Needs, not wants (his words, 2026-11-11): groceries and gas have to happen every month,
# so each gets a soft envelope per paycheck. They are INSIDE spending money, not on top of
# it; the page shows how much of each is left and what is free once they are covered.
# Costco and Walmart are filed as superstores, so they count as groceries.
# Gas-station charges under this are snacks; only bigger ones count against the Gas need.
GAS_MIN_FILLUP = 20.00
# Gas stations the bank labels as something else. Morongo's travel center on I-10 in
# Cabazon has slot machines, so its pumps come through as "casinos and gambling".
GAS_STATIONS_LIKE = ("morongo band of missio", "costco gas")


def is_gas_station(row) -> bool:
    if (row.get("pfc_detailed") or "") == "TRANSPORTATION_GAS":
        return True
    raw = ((row.get("raw_name") or "") + " " + (row.get("what") or "")).lower()
    return any(x in raw for x in GAS_STATIONS_LIKE)

# Online grocery orders the bank files elsewhere (Beyond's Shopify store).
# Watermill Express: drinking water. Its machines bill through Nayax, the card reader company.
GROCERY_LIKE = ("beyond plant", "beyond meat", "beyondmeat", "watermill", "nayax")

# Pending holds bigger than the real charge: (merchant fragment, hold, what it really costs).
# Watermill Express holds $3.00 and settles at $1.75.
HOLDS = [("watermill", 3.00, 1.75), ("nayax", 3.00, 1.75)]


# One charge that pays for things from different places (his idea, Dec 1). Only `spending` of it
# is spending money; the rest is already on the fund's list. (merchant, charge, spending part, first day, last day)
# (Dec 1: the moisturizer moved to the fund, so the Nov 30 Amazon order no longer needs one.)
SPLITS = []


def _real_amount(row: dict) -> dict:
    """Swap a known pending hold for what the charge will actually settle at."""
    if row.get("pending"):
        name = ((row.get("what") or "") + " " + (row.get("raw_name") or "")).lower()
        for frag, hold, real in HOLDS:
            if frag in name and abs(-float(row["amount"]) - hold) < 0.01:
                row["amount"] = -real
    return row


def _split(row: dict) -> dict:
    """For spending money only: keep just his part of a split charge. Card balances still
    owe the whole charge, so this is never used for them."""
    name = ((row.get("what") or "") + " " + (row.get("raw_name") or "")).lower()
    for frag, whole, part, first, last in SPLITS:
        if (frag in name and abs(-float(row["amount"]) - whole) < 0.01
                and first.isoformat() <= row["date"] <= last.isoformat()):
            row["amount"] = -part
            row["split_of"] = whole
            if not row.get("tag"):
                row["tag"] = "spending"
            break
    return row


# Refunds that go back into the groceries money, not the wallet (his call): matched by store name
# or, if the bank names it oddly, by card and exact amount. (fragment, card, amount, earliest day)
NEEDS_REFUNDS = [
    ("beyond", "9203", 69.93, date(2026, 11, 24)),  # order #47138, thawed in shipping; Shopify says up to 10 days
]


def _is_needs_refund(row) -> bool:
    if float(row["amount"]) <= 0:
        return False
    name = ((row.get("what") or "") + " " + (row.get("raw_name") or "")).lower()
    return any(abs(float(row["amount"]) - amt) < 0.01 and row["date"] >= after.isoformat()
               and (frag in name or row.get("mask") == card) for frag, card, amt, after in NEEDS_REFUNDS)


def is_grocery(row) -> bool:
    if _is_needs_refund(row):
        return True
    if (row.get("pfc_detailed") or "") in NEEDS["Groceries"][1]:
        return True
    raw = ((row.get("raw_name") or "") + " " + (row.get("what") or "")).lower()
    if any(x in raw for x in GROCERY_LIKE):
        return True
    # Small gas-station charges are snacks and drinks: food, so they count as groceries (Nov 23).
    return is_gas_station(row) and abs(float(row.get("amount") or 0)) < GAS_MIN_FILLUP


# Charges he made that the bank hasn't sent yet (found in an order email), counted
# now so the number is honest. Each drops out on its own once a real charge of the
# same amount shows up on that card within a week.
EXPECTED = [
    {"id": "beyond-47138", "what": "Beyond (online order)", "amount": 120.35, "date": date(2026, 11, 16),
     "mask": "9203", "pfc_primary": "FOOD_AND_DRINK", "pfc_detailed": "FOOD_AND_DRINK_GROCERIES"},
    # Was pending on Samsung on Nov 15, then dropped out of the feed; it posts with the tip.
    {"id": "ramen-1115", "what": "Ramen Hub & Sushi", "amount": 38.79, "date": date(2026, 11, 15), "tol": 12.00, "like": "ramen",
     "mask": "1271", "pfc_primary": "FOOD_AND_DRINK", "pfc_detailed": "FOOD_AND_DRINK_RESTAURANT"},
]

# ---- Upcoming bills: cash in checking against what has to come out before payday ----
# The account bills and card payoffs come out of.
BILLS_ACCOUNT = "7372"
# Cards whose reported balance already includes pending charges (most report posted only).
BALANCE_HAS_PENDING = {"2098"}
# His bills, from his Monarch budget and what has actually billed. `day` is the day of the
# month it usually lands, `every`+`anchor` a fixed cycle, `once` a one-off. A bill counts as
# paid when a charge matching `match` (a regex on the merchant) for between lo and hi lands
# from 12 days before to 5 days after it's due. `card` bills land on a card, not checking.
# `sum` bills are paid in pieces (gas and electric go to Denisse as two Zelles, $11.28 and
# $43.15 on Nov 13), so every matching payment up to `each_hi` in that window adds up.
BILLS = [
    {"what": "Rent", "amount": 542.00, "day": 20, "match": r"zelle payment to denisse", "lo": 541, "hi": 543},
    {"what": "Gas & electric (your half)", "amount": 110.00, "day": 16, "match": r"zelle payment to denisse", "lo": 30, "hi": 250,
     "sum": True, "each_hi": 200, "est": True},
    # Phone moved to Simplicity on Dec 10, 2026 (order 211968476): $81.98/mo ongoing. December
    # still bills the old $106.16; `months` overrides the amount for a given due month.
    {"what": "Verizon", "amount": 81.98, "months": {"2026-12": 106.16}, "day": 19, "match": r"verizon",
     "lo": 60, "hi": 140},
    {"what": "Anthropic", "amount": 109.10, "day": 20, "match": r"anthropic", "lo": 15, "hi": 250, "card": True},
    {"what": "Spotify", "amount": 14.17, "day": 24, "match": r"spotify", "lo": 5, "hi": 30, "card": True},
    # Two Ring plans, $10.90 each, both his (not split). Paid once both have landed.
    {"what": "Ring (two plans)", "amount": 21.80, "day": 1, "match": r"^ring\b", "lo": 20, "hi": 25,
     "sum": True, "each_lo": 5, "each_hi": 15, "card": True},
    # From Ally Spending after Nov 28 (paid with the $350 a paycheck sent to Ally), so checking only owes this one.
    # Nov 28 at the $327.26 minimum (his call, Nov 25: get his bearings this month, ramp up after).
    {"what": "Student loan autopay", "amount": 327.26, "day": 28, "start": date(2026, 11, 28), "end": date(2026, 11, 30), "match": r"aidvantage|dept ?of ?ed|nelnet|mohela", "lo": 300, "hi": 760},
    # Switched to GEICO Dec 3 (State Farm canceled, no Dec 6 payment). GEICO bills the Sapphire monthly:
    # $226.58 down on Dec 2, then $226.18 on the 3rd, Jan 3 to May 3 (GEICO email, Dec 4).
    {"what": "State Farm", "amount": 253.80, "day": 6, "match": r"state farm", "lo": 200, "hi": 270, "end": date(2026, 11, 30)},
    {"what": "GEICO", "amount": 226.18, "day": 3, "start": date(2027, 1, 3), "end": date(2027, 5, 31), "match": r"geico", "lo": 200, "hi": 240, "card": True},
    {"what": "Parking", "amount": 30.00, "day": 9, "match": r"cash app\*gee", "lo": 25, "hi": 35},
    {"what": "Car wash", "amount": 21.00, "every": 28, "anchor": date(2026, 11, 13), "match": r"cobblestone", "lo": 15, "hi": 30, "card": True},
]
# His names for his accounts.
NICKNAMES = {"7372": "Chase Checking", "9203": "Sapphire", "2098": "MGM Card", "1271": "Samsung Card", "4713": "Amazon Card"}
LATER_MIN = 200.00  # past the next payday, only bills this big are worth a heads-up


def _due_dates(b, start: date, end: date) -> list[date]:
    if "once" in b:
        return [b["once"]] if start <= b["once"] < end else []
    if "every" in b:
        k = max(0, -(-(start - b["anchor"]).days // b["every"]))
        out, d = [], b["anchor"] + timedelta(days=k * b["every"])
        while d < end:
            out.append(d)
            d += timedelta(days=b["every"])
        return out
    out, y, m = [], start.year, start.month
    while date(y, m, 1) < end:
        d = date(y, m, min(b["day"], 28))
        if start <= d < end and b.get("start", d) <= d <= b.get("end", d):
            out.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def upcoming_bills(conn, today: date, s: dict, owed_total: float) -> dict:
    """Checking, less every card balance (pending and not-yet-sent charges included) and
    the bills due before the next payday, then the same for the pay cycle after."""
    start, nxt = period_for(today)
    after = nxt + timedelta(days=14)
    acct = conn.execute("SELECT name, mask, COALESCE(available_balance, current_balance) AS bal FROM accounts"
                        " WHERE mask = ?", (BILLS_ACCOUNT,)).fetchone()
    adj = in_flight_adjust(conn, today)["adj"]
    cash = (float(acct["bal"] or 0) if acct else 0.0) + adj.get(BILLS_ACCOUNT, 0.0)

    cards = []
    for a in conn.execute("SELECT id, name, official_name, mask, current_balance FROM accounts WHERE type = 'credit'"):
        pend = [dict(r) for r in conn.execute(
            "SELECT amount, pfc_primary, pfc_detailed, COALESCE(merchant_name, name) AS what, name AS raw_name,"
            " 1 AS pending FROM transactions WHERE account_id = ? AND pending = 1", (a["id"],))]
        held = sum(float(p["amount"]) for p in pend)
        pend = [_real_amount(p) for p in pend]
        owe = float(a["current_balance"] or 0) + adj.get(a["mask"], 0.0)
        if a["mask"] not in BALANCE_HAS_PENDING:
            owe -= held
        owe -= sum(float(p["amount"]) for p in pend) - held  # a hold that will settle smaller
        owe += sum(_tip(p) for p in pend)
        waiting = [e for e in _expected(conn, today - timedelta(days=21), today + timedelta(days=1)) if e["mask"] == a["mask"]]
        owe += sum(-float(e["amount"]) + _tip(e) for e in waiting)
        if abs(owe) >= 0.01:
            cards.append({"name": NICKNAMES.get(a["mask"], a["official_name"] or a["name"]), "mask": a["mask"], "owe": round(owe, 2),
                          "pending": len(pend) + len(waiting)})
    cards.sort(key=lambda c: -c["owe"])
    card_total = round(sum(c["owe"] for c in cards), 2)

    lands = [dict(r) for r in conn.execute(
        "SELECT t.plaid_transaction_id AS pid, -t.amount AS amt, COALESCE(t.authorized_date, t.date) AS day,"
        " LOWER(COALESCE(t.merchant_name, '') || ' | ' || t.name) AS what FROM transactions t"
        " WHERE t.amount < 0 AND COALESCE(t.authorized_date, t.date) >= ?", ((start - timedelta(days=20)).isoformat(),))]
    used = set()

    def cycle(a: date, b: date) -> list[dict]:
        items = []
        for bill in BILLS:
            for due in _due_dates(bill, a, b):
                lo, hi = (due - timedelta(days=12)).isoformat(), (due + timedelta(days=5)).isoformat()
                like = [t for t in lands if t["pid"] not in used and lo <= t["day"] <= hi
                        and any(re.search(bill["match"], part.strip()) for part in t["what"].split("|"))]
                if bill.get("sum"):
                    parts = [t for t in like if t["amt"] <= bill["each_hi"]]
                    total = sum(t["amt"] for t in parts)
                    hit = {"amt": total} if bill["lo"] <= total <= bill["hi"] else None
                    if hit:
                        used.update(t["pid"] for t in parts)
                else:
                    hit = next((t for t in like if bill["lo"] <= t["amt"] <= bill["hi"]), None)
                    if hit:
                        used.add(hit["pid"])
                # Rent and the loan wait in Chase Savings until he moves them back for the bill.
                saved = (bill["what"] in SAVED_BILLS and due >= SAVED_FROM and not hit
                         and not _moved(conn, BILLS_ACCOUNT, r"from sav|6725", SAVED_BILLS[bill["what"]] - 1,
                                        due - timedelta(days=10), today, 1))
                items.append({"what": bill["what"], "due": due.isoformat(), "card": bool(bill.get("card")),
                              "amount": round(hit["amt"] if hit else _bill_amt(bill, due), 2), "paid": bool(hit),
                              "est": bool(bill.get("est")) and not hit, "saved": saved})
        # Each payday's two moves out of checking count like bills until they're made.
        for payday in (a + timedelta(days=14 * k) for k in range(3) if a + timedelta(days=14 * k) < b):  # a is a payday
            if payday >= MOVES_FROM and not _bonus_check(payday):
                for m in [m for m in money_moves(conn, payday) if m["kind"] == "payday"]:
                    items.append({"what": "To " + ("Chase Savings" if "Chase Savings" in m["to"] else "Ally"),
                                  "due": payday.isoformat(), "card": False, "amount": m["amount"],
                                  "paid": m["done"] and payday <= today, "est": False, "saved": False, "move": True})
        items.sort(key=lambda i: i["due"])
        return items

    now_items, next_items = cycle(start, nxt), cycle(nxt, after)
    later = [i for i in cycle(after, after + timedelta(days=28)) if i["amount"] >= LATER_MIN and not i.get("move")]
    due_now = sum(i["amount"] for i in now_items if not i["paid"] and not i["saved"])
    spend_now = max(s["left"], 0.0)  # what's still his to spend before payday
    left_now = cash - card_total - due_now - spend_now

    pay = conn.execute("SELECT amount FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE a.mask = ?"
                       " AND t.pfc_detailed = 'INCOME_SALARY' AND t.amount > 0 ORDER BY t.date DESC LIMIT 1",
                       (BILLS_ACCOUNT,)).fetchone()
    paycheck = float(pay["amount"]) if pay else 0.0
    spend_next = PER_PERIOD - SET_ASIDE.get(nxt, 0.0) - sum(r["amount"] for r in routed(conn, nxt))
    due_next = sum(i["amount"] for i in next_items if not i["paid"] and not i["saved"])
    left_next = left_now + paycheck - due_next - spend_next
    return {
        "account": f'{NICKNAMES.get(acct["mask"], acct["name"].title())} ··{acct["mask"]}' if acct else "Checking",
        "cash": round(cash, 2), "cards": cards, "card_total": card_total,
        "now": {"from": start.isoformat(), "to": (nxt - timedelta(days=1)).isoformat(), "items": now_items,
                "due": round(due_now, 2), "spend": round(spend_now, 2), "left": round(left_now, 2),
                "left_if_owed": round(left_now + owed_total, 2)},
        "next": {"from": nxt.isoformat(), "to": (after - timedelta(days=1)).isoformat(), "items": next_items,
                 "paycheck": round(paycheck, 2), "due": round(due_next, 2), "spend": round(spend_next, 2),
                 "left": round(left_next, 2), "left_if_owed": round(left_next + owed_total, 2)},
        "later": later,
    }


NEEDS = {
    # $225 since Nov 23: $175 ran short (Aug-Nov paychecks ran $38 to $268, most over $200).
    "Groceries": (225.00, {"FOOD_AND_DRINK_GROCERIES", "GENERAL_MERCHANDISE_SUPERSTORES"}),
    "Gas": (75.00, {"TRANSPORTATION_GAS"}),
}

# Driving trips: their gas is added to the Gas budget of the paycheck they fall in.
# Check his calendar and email for trips he'll drive to and add them here.
# (first day, last day, what, gas for the trip)
TRIPS = [
    (date(2026, 11, 15), date(2026, 11, 16), "California drive", 100.00),  # fill-ups $95.65
]


def trip_gas(start: date, end: date, today: date, spent_on=lambda a, b: 0.0) -> list[tuple[str, float]]:
    """Trips whose first day falls in [start, end), with the gas to budget for each.
    A trip still ahead (or under way) gets its full estimate. Once it's over, it only
    covers the gas it really used, so nothing is left "still needed" for it (his call, Nov 23)."""
    out = []
    for a, b, w, g in TRIPS:
        if start <= a < end:
            out.append((w, round(min(g, spent_on(a, b)), 2) if b < today else g))
    return out

# ---- Groceries & gas envelope (his rules, Nov 23) --------------------------------------
# From the Nov 27 paycheck on, groceries and gas come off the top of every paycheck like an
# envelope, $225 and $75 a paycheck (NEEDS) plus gas for any drive. Their charges come out of
# the envelope, not the wallet. Going over takes the overage from the wallet as it happens (the
# page asks him to okay it); a paycheck that comes in under asks, once it's over, whether to add
# what's left to the wallet. "Keep it saved" leaves it in his accounts. Per paycheck, not per
# month (his call, Nov 23).
NEEDS_FROM = date(2026, 11, 27)
NEEDS_MONTHLY = {n: b for n, (b, _) in NEEDS.items()}  # per paycheck, despite the name
NEEDS_PER_CHECK = round(sum(NEEDS_MONTHLY.values()), 2)  # 300.00


def is_need(row, name: str) -> bool:
    if name == "Groceries":
        return is_grocery(row)
    return is_gas_station(row) and abs(float(row["amount"])) >= GAS_MIN_FILLUP


def needs_month(d: date) -> tuple[date, date]:
    """The envelope period holding day d: its paycheck, [payday, next payday)."""
    return period_for(d)


def needs_spent(conn, name: str, a: date, b: date) -> float:
    return _cost([r for r in _rows(conn, a, b) if is_need(r, name)])


def needs_budget(conn, name: str, m0: date, m1: date, today: date) -> float:
    base = NEEDS_MONTHLY[name]
    if name == "Gas":
        base += sum(g for _, g in trip_gas(m0, m1, today, lambda a, b: needs_spent(conn, "Gas", a, b + timedelta(days=1))))
    return round(base, 2)


def _over(conn, name: str, m0: date, m1: date, upto: date, today: date) -> float:
    end = min(upto, m1)
    if end <= m0:
        return 0.0
    return max(needs_spent(conn, name, m0, end) - needs_budget(conn, name, m0, m1, today), 0.0)


def _cashins(conn, a: date, b: date) -> float:
    try:
        return float(conn.execute("SELECT COALESCE(SUM(amount), 0) FROM needs_cashins WHERE answer = 'add'"
                                  " AND answered_on >= ? AND answered_on < ?", (a.isoformat(), b.isoformat())).fetchone()[0])
    except Exception:  # an older database without the table
        return 0.0


def needs_effect(conn, a: date, b: date, today: date) -> dict | None:
    """What the envelope does to the wallet in paycheck [a, b): what it sets aside, the
    charges it pays instead of the wallet, the overage the wallet pays, and leftover added back."""
    if a < NEEDS_FROM:
        return None
    spent = sum(needs_spent(conn, n, a, b) for n in NEEDS_MONTHLY)
    over = 0.0
    for m0, m1 in {needs_month(a), needs_month(b - timedelta(days=1))}:
        for n in NEEDS_MONTHLY:
            over += _over(conn, n, m0, m1, b, today) - _over(conn, n, m0, m1, max(a, m0), today)
    # What comes off the top is this paycheck's budget: $300 plus gas for any drive in it.
    cut = sum(needs_budget(conn, n, a, a + timedelta(days=14), today) for n in NEEDS_MONTHLY)
    return {"set_aside": round(cut, 2), "spent": round(spent, 2), "over": round(over, 2),
            "cashin": round(_cashins(conn, a, b), 2)}


def envelope_balance(conn, at: date, today: date) -> float:
    """Groceries & gas money still sitting in his accounts on the morning of `at`."""
    bal, a = 0.0, NEEDS_FROM
    while a < at:
        e = needs_effect(conn, a, min(a + timedelta(days=14), at), today)
        bal += e["set_aside"] - e["spent"] + e["over"] - e["cashin"]
        a += timedelta(days=14)
    return round(bal, 2)


def needs_month_lines(conn, m0: date, m1: date, today: date) -> list[dict]:
    out = []
    for n in NEEDS_MONTHLY:
        budget = needs_budget(conn, n, m0, m1, today)
        spent = needs_spent(conn, n, m0, min(m1, today + timedelta(days=1)))
        out.append({"name": n, "budget": budget, "spent": round(spent, 2), "left": round(max(budget - spent, 0), 2),
                    "over": round(max(spent - budget, 0), 2)})
    return out


def leftover_for(conn, key: str, today: date) -> float | None:
    """What a finished paycheck's envelope (its payday, "YYYY-MM-DD") left unspent; None if it isn't over yet."""
    m0, m1 = needs_month(date.fromisoformat(key))
    if m1 > today or m0 < NEEDS_FROM:
        return None
    return round(sum(l["left"] for l in needs_month_lines(conn, m0, m1, today)), 2)


def needs_leftover(conn, today: date) -> dict | None:
    """The paycheck that just ended, with what its envelope left, until he answers the pop-up."""
    m0, _ = needs_month(today)
    p0, p1 = needs_month(m0 - timedelta(days=1))
    if p0 < NEEDS_FROM:
        return None
    key = p0.isoformat()
    try:
        if conn.execute("SELECT 1 FROM needs_cashins WHERE month = ?", (key,)).fetchone():
            return None
    except Exception:
        pass
    lines = needs_month_lines(conn, p0, p1, today)
    total = round(sum(l["left"] for l in lines), 2)
    if total < 1:
        return None
    return {"month": key, "label": f"{p0:%b} {p0.day} paycheck", "amount": total, "lines": lines}


# Charges he decided belong to a LATER paycheck than the one they posted in: the
# Oct 26 Costco run came out of the Oct 30 check, not the Oct 16 one. Hidden in
# the period it posted in and taken off the top of the period it belongs to.
# (date, merchant fragment, amount) -> the payday it should land on.
MOVED = [
    ((date(2026, 10, 27), "costco", 227.92), date(2026, 10, 30)),
]
MOVED_LABEL = "for the Oct 26 Costco run"

# What a paycheck's leftover (not bills, not spending money) is for, when he names it.
# Nov 13: kept as a cushion while he gets used to the first $699.33 loan autopay (Nov 23).
EXTRA_LABELS = {date(2026, 11, 13): "Cushion"}
# A paycheck's leftover he chose to spend: it goes into that paycheck's spending money.
# Nov 28 (his call): the Nov 27 paycheck's $335.60, this paycheck only.
EXTRA_IN = {date(2026, 11, 27): 335.60}

# Charges the bank files as transfers that he says were really spending.
# (date, merchant fragment, amount). The Oct 13 Venmo to his brother Cristian was
# his share of the Florida trip (Nov 20).
COUNTED = [
    (date(2026, 10, 13), "venmo", 84.00),
    # Three doors from an Auction Nation doors auction (receipts in his email). The bank
    # files Auction Nation as automotive, which the bills rules skip. Denisse paid
    # $160 of it back ("doors", Oct 13), linked in owed.json.
    (date(2026, 10, 5), "auction nation", 12.55),
    (date(2026, 10, 7), "auction nation", 149.94),
    # His share of things Denisse paid for, sent to her by Zelle (Nov 20: "my amount is
    # spending of course"). Not her "aps" requests ($99.64 Oct 16, $43.15 Nov 13): those
    # are the electric bill. Not the $542 rent.
    (date(2026, 10, 5), "zelle payment to denisse", 9.43),
    (date(2026, 10, 19), "zelle payment to denisse", 9.50),
    (date(2026, 10, 19), "zelle payment to denisse", 25.00),
    (date(2026, 10, 30), "zelle payment to denisse", 10.00),
    (date(2026, 11, 13), "zelle payment to denisse", 11.28),
    # $25 to Kathy toward a group retirement gift for Jenny (Nov 29, his heads-up). Not
    # posted yet, so it is listed for each day it might post on, by Zelle or Venmo.
    *((date(2026, 11, d) if d <= 30 else date(2026, 12, d - 30), m, 25.00)
      for d in (29, 30, 31, 32, 33) for m in ("kath", "venmo")),
]

# Already paid for out of money he had set aside, so it must not count twice.
# The Acer monitor: cash from his monitor returns plus money put by beforehand.
COVERED = [
    # Litter at a pet store comes out of the Kitty budget line (Nov 22), not spending money.
    # D buys the food. Litter on Amazon or at Costco can't be told apart, so it still counts.
    *({"merchant": m, "low": 1.00, "high": 80.00, "after": date(2026, 11, 22), "before": date(2099, 1, 1)}
      for m in ("petsmart", "petco", "chewy")),
    # A monthly prescription copay, budgeted as a health bill (Nov 21), not spending money.
    # Exact amount only, so an ordinary grocery run there still counts.
    {"merchant": "safeway", "low": 24.66, "high": 24.68,
     "after": date(2026, 1, 1), "before": date(2099, 1, 1)},
    {"merchant": "micro center", "low": 395.00, "high": 425.00,
     "after": date(2026, 11, 7), "before": date(2026, 11, 22)},
    # Black Friday orders on Amazon, paid from the fund (Nov 20): the trimmer and socks
    # (charged as they ship) and a month of Prime. Any Amazon charge this size in this
    # window is taken as one of them.
    # Widened Nov 24 for the Black Friday clothes, board, heater and bins (~$223, maybe one
    # order, charged as items ship, possibly after Black Friday).
    {"merchant": "amazon", "low": 1.00, "high": 300.00, "after": date(2026, 11, 19), "before": date(2026, 12, 8)},
    {"merchant": "amzn", "low": 1.00, "high": 300.00, "after": date(2026, 11, 19), "before": date(2026, 12, 8)},
    # The Logitech mouse (Nov 26, $78.54), from the fund; a business expense.
    {"merchant": "logitech", "low": 76.00, "high": 81.00, "after": date(2026, 11, 25), "before": date(2026, 12, 20)},
    # Feetures crew socks, 4 pairs (Nov 29, $46.66 on Sapphire through the Shop app), from the fund.
    {"merchant": "feetures", "low": 45.00, "high": 48.50, "after": date(2026, 11, 28), "before": date(2026, 12, 20)},
    # MicroPerfumes order (Nov 20): the $2.96 left after the gift card.
    {"merchant": "microperfumes", "low": 2.50, "high": 3.50, "after": date(2026, 11, 19), "before": date(2026, 11, 30)},
    # The shaver, charged when it ships.
    {"merchant": "amazon", "low": 200.00, "high": 240.00, "after": date(2026, 12, 20), "before": date(2027, 1, 25)},
    {"merchant": "amzn", "low": 200.00, "high": 240.00, "after": date(2026, 12, 20), "before": date(2027, 1, 25)},
    # The Nov 30 order (throw + moisturizer, 114-6345976-5971402) and the replacement Velocity, if they
    # charge after Dec 8: together ($60.78), apart ($41.70 / $19.08), or the Velocity ($20.66).
    *({"merchant": m, "low": x - 0.01, "high": x + 0.01, "after": date(2026, 11, 30), "before": date(2026, 12, 31)}
      for m in ("amazon", "amzn") for x in (60.78, 41.70, 19.08, 20.66)),
    # Refunds for fund items go back to the fund, not to spending money. The first UA Velocity
    # ($29.55), returned after the cheaper replacement (Nov 30).
    *({"merchant": m, "low": 29.54, "high": 29.56, "after": date(2026, 11, 30), "before": date(2027, 1, 31), "refund": True}
      for m in ("amazon", "amzn")),
    # The Manscaped Lawn Mower trimmer (order 114-5226929-2324258), returned as defective (Dec 2):
    # $104.73 back to the 4713 Visa within about a week of UPS drop-off (drop off by Feb 1).
    *({"merchant": m, "low": 104.72, "high": 104.74, "after": date(2026, 12, 2), "before": date(2027, 2, 28), "refund": True}
      for m in ("amazon", "amzn")),
    # Dec 3: the Acer monitor returned (205-RE-369002) and bought again (205-PO-368999) at Micro Center
    # for the warranty, $709.14 each way, so the fund doesn't change. Charges and refunds both stay out of
    # spending money. Re-buy: $684.14 on the Sapphire + a $25 gift card. Return: $409.14 back to the Samsung card + $300 cash.
    {"merchant": "micro center", "low": 300.00, "high": 720.00, "after": date(2026, 12, 2), "before": date(2027, 1, 15)},
    {"merchant": "micro center", "low": 300.00, "high": 720.00, "after": date(2026, 12, 2), "before": date(2027, 1, 15), "refund": True},
    # The Galaxy Watch Ultra2 (Dec 3, $384.74), from the fund; a business expense.
    {"merchant": "samsung", "low": 384.73, "high": 384.75, "after": date(2026, 12, 2), "before": date(2026, 12, 31)},
]

# Bills and money movement. None of this is spending money; it is handled before
# the number is worked out. Mirrors the exclusions on his Monarch page.
EXCLUDED_PRIMARY = {
    "LOAN_PAYMENTS",       # student loans and every card payment
    "RENT_AND_UTILITIES",  # rent, power, phone, internet
    "TRANSFER_IN",
    "TRANSFER_OUT",
    "BANK_FEES",
    "INCOME",
}
# Every one of these has its own line in his Monarch budget, so it is a bill with
# money already allocated, not flexible spending. Confirmed against the live
# November 2026 budget: Kitty Expenses $125 (the vet, shared with D),
# Therapy/Psych $50 (the quarterly prescription review), Fitness $25,
# Insurance $234, Auto Maintenance $100.
EXCLUDED_DETAILED = {
    "GENERAL_SERVICES_INSURANCE",
    "MEDICAL_VETERINARY_SERVICES",
    "MEDICAL_PRIMARY_CARE",
    "MEDICAL_DENTAL_CARE",
    "MEDICAL_EYE_CARE",
    "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS",
    "TRANSPORTATION_BIKES_AND_SCOOTERS",
    "GENERAL_SERVICES_AUTOMOTIVE",
}
# His parking spot, paid through Cash App, and his rent, paid by Zelle.
EXCLUDED_MERCHANT_LIKE = ("cash app", "zelle")

# Money a person sends back. Eddie's rule: "if there is a payback then it counts
# as money going back to the budget", so it is a credit against spending money
# rather than something to ignore. Only person-to-person app transfers qualify;
# moving his own money between his own accounts is matched as a transfer first
# and never reaches here, and his paycheck is INCOME, not a transfer.
PAYBACK_DETAILED = {"TRANSFER_IN_TRANSFER_IN_FROM_APPS"}

# Card rewards taken as a statement credit, and card benefit credits like the
# Known Traveler fee. Eddie confirmed on 2026-11-08 that these count: they are
# money back on spending that already came out of this budget, the same as a
# refund. Card PAYMENTS carry the identical Plaid category, so the two are told
# apart by name — anything reading like a payment is him moving his own money to
# the card, which is not money coming back.
CARD_CREDIT_DETAILED = "TRANSFER_IN_OTHER_TRANSFER_IN"
CARD_PAYMENT_LIKE = ("payment", "thank you", "autopay")

# What he can tell the app about a single transaction, overriding every rule
# below. A payback for something already budgeted (the vet, insurance) must NOT
# credit spending money, which is the whole reason PAYBACK_OTHER exists.
TAG_COUNTS = {"spending", "payback_spending"}
TAG_IGNORES = {"not_spending", "payback_other", "covered"}

# Subscriptions are bills, not spending money: his $1,700 already has $175 of them
# taken out, so counting them here would charge him twice. Plaid files them under
# no single category (Ring lands in HOME_IMPROVEMENT_SECURITY, Anthropic in
# GENERAL_SERVICES), so they are named explicitly.
#
# Only genuinely recurring charges belong here. A one-off purchase counts as
# spending money like anything else, even when the merchant looks subscription-like,
# so nothing goes on this list until it has actually billed month after month.
# His known subscriptions, confirmed 2026-11-11: Anthropic, Spotify, the Cobblestone car
# wash (every 4 weeks), Google One and Ring.
SUBSCRIPTION_MERCHANTS = ("ring", "anthropic", "spotify", "google one", "cobblestone")

# Places he does not tip: counter service, vending, water machines, apps.
NO_TIP = (
    "habit burger", "watermill", "nayax", "carl's jr", "dunkin",
    "taco bell", "domino", "someburros", "mcdonald", "burger king", "wendy",
    "jack in the box", "in-n-out", "chick-fil-a", "chipotle", "panda express",
    "subway", "sonic", "starbucks", "dutch bros", "del taco", "wingstop",
    "raising cane", "five guys", "little caesars", "pizza hut", "papa john",
    "anepalco",  # breakfast spot the bank files as a salon; he confirmed no tip
    "beyond",  # online grocery order
)
# Charges worth asking "was this split?" about, from what he told us on 2026-11-16:
# he rarely spends over $15 alone at fast food, a sit-down meal of $30+ is often for
# two, and he isn't drinking for a while, so any bar tab is worth a question.
# Detailed category -> the smallest amount (tip estimate included) that asks.
SPLIT_ASK = {
    "FOOD_AND_DRINK_FAST_FOOD": 15.01,
    "FOOD_AND_DRINK_RESTAURANT": 30.00,
    "FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR": 10.00,
}
SPLIT_ASK_FROM = date(2026, 11, 16)  # the sushi, ramen and breakfast before this are settled


def split_question(row) -> str | None:
    """Why this charge looks shared, or None if it doesn't (or he already answered)."""
    if row.get("answer") or row.get("tag") or float(row["amount"]) >= 0 or not _is_spending(row):
        return None
    low = SPLIT_ASK.get(row["pfc_detailed"] or "")
    if low is None or -float(row["amount"]) + _tip(row) < low:
        return None
    return {"FOOD_AND_DRINK_FAST_FOOD": "More than you usually spend alone at fast food",
            "FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR": "A bar tab",
            }.get(row["pfc_detailed"], "A sit-down meal over $30")


# Pending charges here may still gain a tip before they post.
TIP_PRIMARY = {"FOOD_AND_DRINK", "ENTERTAINMENT"}
TIP_ALWAYS_DETAILED = {"PERSONAL_CARE_HAIR_AND_BEAUTY"}


def period_for(day: date) -> tuple[date, date]:
    """The fortnight containing `day`: (payday it started on, next payday)."""
    k = (day - PAY_ANCHOR).days // 14
    start = PAY_ANCHOR + timedelta(days=k * 14)
    return start, start + timedelta(days=14)


def _moved_to(row) -> date | None:
    """The payday a charge was reassigned to, if Eddie moved it; otherwise None."""
    for (when, merchant, amount), payday in MOVED:
        if (when.isoformat() in (row["date"], row.get("posted"))
                and merchant in (row["what"] or "").lower()
                and abs(-float(row["amount"]) - amount) < 0.01):
            return payday
    return None


# Charges (and the paybacks tied to them) he said are a bill, not spending money (his note
# on the charge, Nov 23), with the payback that went with it.
NOT_SPENDING = [
    (date(2026, 11, 19), "safeway", 48.22),
    (date(2026, 11, 20), "zelle payment from denisse", 18.26),
]


# Nutrafol on Chase Sapphire (..9203), matched by card, amount and date (named here since Dec 11,
# his call: not a secret). A bill, never spending money. Upgraded Nov 24: $369.60 + tax on Nov 29,
# then $422 + tax every 180 days (it was ~$244 every 90).
PRIVATE_SUBS = [
    {"what": "Nutrafol (6 months)", "card": "9203", "due": date(2026, 11, 29), "amount": 403.00, "lo": 390, "hi": 415},
    {"what": "Nutrafol (6 months)", "card": "9203", "due": date(2027, 5, 28), "amount": 460.40, "lo": 440, "hi": 475},
]


def _is_private_sub(row) -> bool:
    if row.get("mask") is None or float(row["amount"]) >= 0:
        return False
    d = date.fromisoformat(row["date"])
    return any(row["mask"] == x["card"] and x["lo"] <= -float(row["amount"]) <= x["hi"]
               and abs((d - x["due"]).days) <= 5 for x in PRIVATE_SUBS)


def _is_not_spending(row) -> bool:
    if _is_private_sub(row):
        return True
    return any(when.isoformat() in (row["date"], row.get("posted"))
               and merchant in ((row["what"] or "") + " " + (row.get("raw_name") or "")).lower()
               and abs(abs(float(row["amount"])) - amount) < 0.01
               for when, merchant, amount in NOT_SPENDING)


def _is_counted(row) -> bool:
    """A transfer he said was really spending (COUNTED)."""
    return any(when.isoformat() in (row["date"], row.get("posted"))
               and merchant in (row["what"] or "").lower()
               and abs(-float(row["amount"]) - amount) < 0.01
               for when, merchant, amount in COUNTED)


def _is_covered(row) -> bool:
    """Paid with money set aside for it, so it is not spending money."""
    name = (row["what"] or "").lower()
    amount = -float(row["amount"])
    for c in COVERED:
        # A "refund" entry matches money coming back; every other entry matches a charge.
        if (c["merchant"] in name
                and c["low"] <= (-amount if c.get("refund") else amount) <= c["high"]
                and c["after"].isoformat() <= row["date"] <= c["before"].isoformat()):
            return True
    return False


def _is_card_credit(row) -> bool:
    """Cash back or a benefit credit the card gave back, not a payment he made."""
    if float(row["amount"]) <= 0 or row["is_transfer"]:
        return False
    acct = (row["account_type"] if "account_type" in row.keys() else None) or ""
    if acct != "credit":
        return False
    if (row["pfc_detailed"] or "") != CARD_CREDIT_DETAILED:
        return False
    return not any(x in (row["what"] or "").lower() for x in CARD_PAYMENT_LIKE)


def _is_payback(row) -> bool:
    """
    Money a person sent back, e.g. a Zelle repayment for a shared bill.

    The transfer matcher marks these `is_transfer` with kind 'reimbursement',
    which is right for keeping them out of income but wrong here: Eddie's rule is
    that a payback goes back into the budget, so it has to be looked at before
    the is_transfer check rather than swallowed by it. A real internal transfer
    has kind 'account_transfer' or 'card_payment' and is still ignored.
    """
    if float(row["amount"]) <= 0 or _is_needs_refund(row):
        return False
    kind = row["transfer_kind"] if "transfer_kind" in row.keys() else None
    if kind == "reimbursement":
        return True
    if _is_card_credit(row):
        return True
    if row["is_transfer"]:
        return False
    return (row["pfc_detailed"] or "") in PAYBACK_DETAILED


def _is_spending(row) -> bool:
    # What Eddie said about this exact transaction beats anything inferred.
    tag = row["tag"] if "tag" in row.keys() else None
    if tag in TAG_COUNTS:
        return True
    if tag in TAG_IGNORES:
        return False
    if _is_needs_refund(row):
        return True  # a refund that lowers what groceries cost
    if _is_not_spending(row):
        return False
    # Before the is_transfer and name rules below, either of which would drop it.
    if _is_payback(row):
        return True
    if _is_counted(row):
        return True
    if row["is_transfer"]:
        return False
    if _moved_to(row) or _is_covered(row):
        return False
    if (row["pfc_primary"] or "") in EXCLUDED_PRIMARY:
        return False
    if (row["pfc_detailed"] or "") in EXCLUDED_DETAILED:
        return False
    name = (row["what"] or "").lower()
    if any(x in name for x in EXCLUDED_MERCHANT_LIKE):
        return False
    if any(x in name for x in SUBSCRIPTION_MERCHANTS):
        return False
    return True


def _tip(row) -> float:
    """A pending restaurant or bar charge usually posts before the tip is added."""
    amount = -float(row["amount"])
    if not row["pending"] or amount <= 0 or is_gas_station(dict(row)):
        return 0.0
    name = (row["what"] or "").lower()
    if any(x in name for x in NO_TIP):
        return 0.0
    detailed = row["pfc_detailed"] or ""
    primary = row["pfc_primary"] or ""
    if detailed == "FOOD_AND_DRINK_GROCERIES" or is_grocery(dict(row)):  # nobody tips at Safeway
        return 0.0
    if detailed in TIP_ALWAYS_DETAILED:
        return amount * TIP_RATE
    if primary in TIP_PRIMARY and amount >= TIP_MIN:
        return amount * TIP_RATE
    return 0.0


def _expected(conn, start: date, end: date) -> list[dict]:
    out = []
    for e in EXPECTED:
        if not start <= e["date"] < end:
            continue
        landed = conn.execute(
            "SELECT 1 FROM transactions t JOIN accounts a ON a.id = t.account_id"
            " WHERE a.mask = ? AND ABS(t.amount + ?) < ? AND t.date BETWEEN ? AND ?"
            " AND LOWER(COALESCE(t.merchant_name, '') || t.name) LIKE ?",
            (e["mask"], e["amount"], e.get("tol", 0.01), e["date"].isoformat(),
             (e["date"] + timedelta(days=7)).isoformat(), f'%{e.get("like", "")}%')).fetchone()
        if not landed:
            out.append({"amount": -e["amount"], "date": e["date"].isoformat(), "posted": None, "pending": 1,
                        "is_transfer": 0, "pfc_primary": e["pfc_primary"], "pfc_detailed": e["pfc_detailed"],
                        "transfer_kind": None, "what": e["what"], "raw_name": e["what"], "tag": None,
                        "account_type": "credit", "pid": e["id"], "mask": e["mask"], "answer": None, "answer_who": None,
                        "answered_on": None})
    return out


def _rows(conn, start: date, end: date) -> list[dict]:
    return _expected(conn, start, end) + [
        _split(_real_amount(dict(r)))
        for r in conn.execute(
            "SELECT t.amount, COALESCE(t.authorized_date, t.date) AS date, t.date AS posted, t.pending, t.is_transfer, t.pfc_primary,"
            " t.pfc_detailed, t.transfer_kind, COALESCE(t.merchant_name, t.name) AS what, t.name AS raw_name, COALESCE(t.authorized_at, t.created_at) AS seen,"
            " n.tag AS tag, a.type AS account_type, a.mask AS mask,"
            " t.plaid_transaction_id AS pid, ans.answer AS answer, ans.who AS answer_who, ans.answered_on AS answered_on"
            " FROM transactions t"
            " JOIN accounts a ON a.id = t.account_id"
            " LEFT JOIN transaction_notes n ON n.transaction_id = t.id"
            " LEFT JOIN answers ans ON ans.plaid_transaction_id = t.plaid_transaction_id"
            " WHERE COALESCE(t.authorized_date, t.date) >= ? AND COALESCE(t.authorized_date, t.date) < ?",
            (start.isoformat(), end.isoformat()),
        )
    ]


def _counts_as_payback(row) -> bool:
    """Money coming back that belongs to spending money, by his say-so or by default."""
    tag = row["tag"] if "tag" in row.keys() else None
    if tag == "payback_spending":
        return True
    if tag is not None:
        return False  # he put it somewhere else on purpose
    return _is_payback(row)


def _cost(rows: list[dict]) -> float:
    """
    What a set of charges costs, tip estimate included. Refunds reduce it.
    Paybacks are kept out and reported on their own line, so the page can show
    the money going out and the money coming back rather than one net figure.
    """
    total = 0.0
    for r in rows:
        if not _is_spending(r) or _counts_as_payback(r):
            continue
        total += -float(r["amount"]) + _tip(r)
    return total


def _paid_back(rows: list[dict]) -> float:
    """Money people sent back that goes straight back into spending money."""
    return sum(
        float(r["amount"]) for r in rows if _is_spending(r) and _counts_as_payback(r)
    )


CHAIN_FROM = date(2026, 11, 13)


def overspend_detail(rows: list[dict], allowance: float, env: dict | None, start: date) -> dict:
    """Which charges took a paycheck below zero, in the order they happened: walking its spending
    from what it had, the ones after the money ran out (and the part of the one that crossed)."""
    running, items, back_after = allowance, [], 0.0
    for r in sorted(rows, key=lambda r: (r["date"], str(r.get("seen") or ""))):
        if not _is_spending(r):
            continue
        if env and any(is_need(r, n) for n in NEEDS_MONTHLY):
            continue  # paid from the groceries & gas envelope; only its overage counts, added below
        if _counts_as_payback(r):
            before, running = running, running + float(r["amount"])
            if before < 0:
                back_after += min(float(r["amount"]), -before)
            continue
        cost = -float(r["amount"]) + _tip(r)
        before, running = running, running - cost
        if cost < 0 and before < 0:  # a refund once it was already over
            back_after += min(-cost, -before)
        if running < 0 and cost > 0:
            items.append({"date": r["date"], "what": r["what"], "amount": round(cost, 2),
                          "over": round(min(cost, -running) if before > 0 else cost, 2)})
    if env and env["over"] > 0.005:
        items.append({"date": None, "what": "Groceries & gas over budget", "amount": env["over"], "over": env["over"]})
    return {"payday": start.isoformat(), "items": items, "paid_back_after": round(back_after, 2)}


def summary(conn, today: date | None = None, live: bool = True) -> dict:
    today = today or date.today()
    start, nxt = period_for(today)
    prev_start = start - timedelta(days=14)

    set_aside = SET_ASIDE.get(start, 0.0)
    prev_set = SET_ASIDE.get(prev_start, 0.0)
    moved_in = sum(a for (_, _, a), payday in MOVED if payday == start)
    prev_moved_in = sum(a for (_, _, a), payday in MOVED if payday == prev_start)
    route_now = routed(conn, start)
    route_prev = routed(conn, prev_start)

    # Carry over: from CHAIN_FROM on, the last paycheck's whole result carries in, so an overspend
    # comes out of the next paycheck in full and never drops off (his rule, Nov 24). Before that,
    # one paycheck of carry, as his old page did it.
    prev_rows = _rows(conn, prev_start, start)
    prev_env = needs_effect(conn, prev_start, start, today)
    if prev_start >= CHAIN_FROM:
        prev = summary(conn, prev_start, live=False)
        roll, prev_allow = prev["left"], prev["allowance"]
    else:
        prev_cap = PER_PERIOD - prev_set - prev_moved_in - sum(r["amount"] for r in route_prev)
        roll = prev_cap - _cost(prev_rows) + _paid_back(prev_rows)
        prev_allow = prev_cap
        if prev_env:
            roll += -prev_env["set_aside"] + prev_env["spent"] - prev_env["over"] + prev_env["cashin"]
            prev_allow -= prev_env["set_aside"]

    fund_back = round(fund_left(FUND_CLOSE), 2) if start == FUND_CLOSE else 0.0
    extra_in = EXTRA_IN.get(start, 0.0)
    fund_over = fund_over_uncovered() if live and start < FUND_CLOSE else 0.0
    cap = (PER_PERIOD - set_aside - moved_in + roll - sum(r["amount"] for r in route_now) + fund_back + extra_in
           - fund_over)
    rows = _rows(conn, start, nxt)
    spent = _cost(rows)
    paid_back = _paid_back(rows)
    env = needs_effect(conn, start, nxt, today)
    if env:  # groceries & gas come off the top; only going over touches the wallet
        cap -= env["set_aside"]
        spent += -env["spent"] + env["over"]
        paid_back += env["cashin"]
    left = cap - spent + paid_back

    tips = sum(_tip(r) for r in rows if _is_spending(r))
    return {
        "monthly_budget": MONTHLY_BUDGET,
        "per_period": round(PER_PERIOD, 2),
        "period_start": start.isoformat(),
        "next_payday": nxt.isoformat(),
        "days_to_payday": (nxt - today).days,
        "set_aside": round(set_aside, 2),
        "set_aside_label": SET_ASIDE_LABEL,
        "moved_in": round(moved_in, 2),
        "moved_in_label": MOVED_LABEL,
        "extra_label": EXTRA_LABELS.get(start, "Extra savings"),
        "rolled_over": round(roll, 2),
        "fund_back": fund_back,
        "fund_over": fund_over,
        "extra_in": round(extra_in, 2),
        "overspend": overspend_detail(prev_rows, prev_allow, prev_env, prev_start) if roll < -0.5 else None,
        "allowance": round(cap, 2),
        "spent": round(spent, 2),
        "paid_back": round(paid_back, 2),
        "left": round(left, 2),
        "tip_estimate": round(tips, 2),
        "needs_env": env,
        "freed": FREED["amount"] if start >= FREED["from"] and not FREED["home"] and ended_open(conn) else 0.0,
        "routed": [{"what": r["what"], "amount": r["amount"], "from": r["from_name"]} for r in route_now],
    }


# ---- Monthly budget -------------------------------------------------------------------
# His month-by-month plan (Nov 21, 2026): every month allots money to each bill, and the
# two months a year with a third paycheck are the bonus. Amounts are his Monarch lines,
# checked against his accounts on Nov 21 (Aidvantage, State Farm, Verizon, Plaid, Gmail).
# `from`/`until` bound a line to months ("YYYY-MM", inclusive). `match` (a regex on the
# merchant, or `cats` on Plaid's detailed category) finds what actually went out that
# month; a line without one is shown as planned only. `paycheck` lines come out before
# the deposit lands, so they're listed but not taken off take-home pay.
PAYCHECK = 1986.71  # usual take-home deposit (some checks run up to $2,010.65)
BUDGET = [
    {"what": "Rent", "group": "Home", "amount": 542.00, "match": r"zelle payment to denisse", "lo": 541, "hi": 543},
    {"what": "Gas & electric (your half)", "group": "Home", "amount": 110.00, "note": "varies, Denisse sends the request"},
    # Simplicity from Dec 10, 2026: December still bills $106.16, then $81.98/mo.
    {"what": "Phone (Verizon)", "group": "Home", "amount": 106.16, "until": "2026-12", "match": r"verizon", "lo": 60, "hi": 140},
    {"what": "Phone (Verizon)", "group": "Home", "amount": 81.98, "from": "2027-01", "match": r"verizon", "lo": 60, "hi": 140},
    # November at the $327.26 minimum (Aidvantage autopay confirmed Nov 26); back to $699.33 from December
    # until he sets the ramp-up amount.
    # Stays at the minimum until he has a new job (his call, Dec 4).
    {"what": "Student loan", "group": "Loans", "amount": 327.26, "from": "2026-11", "match": r"aidvantage|dept ?of ?ed", "lo": 300, "hi": 760},
    {"what": "Car insurance (State Farm)", "group": "Car", "amount": 253.80, "until": "2026-11", "match": r"state farm", "lo": 200, "hi": 270},
    # GEICO from Dec 3, paid monthly on the Sapphire (Dec 2 down payment was $226.58).
    {"what": "Car insurance (GEICO)", "group": "Car", "amount": 226.18, "from": "2026-12", "match": r"geico", "lo": 200, "hi": 240},
    {"what": "Car maintenance", "group": "Car", "amount": 100.00, "note": "set aside for repairs"},
    {"what": "Parking", "group": "Car", "amount": 30.00, "match": r"cash app\*gee", "lo": 1, "hi": 35},
    # Kitty is monthly: his half of the monthly Solensia shot ($133 from Nov 22, was $124.50) plus litter (~$23). Checkups are
    # set aside: ~$250 a year, his half. The $500 fight visit this year was a one-off (Eddie, Nov 22).
    {"what": "Kitty (monthly shot, litter)", "group": "Health", "amount": round(133.00 / 2 + 23, 2), "cats": {"MEDICAL_VETERINARY_SERVICES"},
     "match": r"petsmart|petco|chewy", "lo": 1, "hi": 80, "note": "your half of the shot; D sends the other half"},
    {"what": "Vet checkups (set aside)", "group": "Health", "amount": round(250 / 2 / 12, 2), "note": "about $250 a year, your half"},
    {"what": "Therapy (set aside)", "group": "Health", "amount": 50.00, "cats": {"MEDICAL_PRIMARY_CARE"}, "note": "$150 a quarter"},
    {"what": "Prescription", "group": "Health", "amount": 24.67, "match": r"safeway", "lo": 24.66, "hi": 24.68,
     "note": "monthly copay"},
    {"what": "Fitness", "group": "Health", "amount": 25.00, "paycheck": True, "note": "comes out of your paycheck"},
    # Small costs that come once a year or every few months, grouped (his call, Nov 21):
    # car registration $76.48 (Jun 30), lab work ~$200 (the $371 in Oct 2026 covered three years), a refill ~$30 every 3 months, Costco share ~$30.
    {"what": "Small yearly stuff", "group": "Yearly", "amount": round((76.48 + 200 + 120 + 30) / 12, 2),
     "note": "about $426 a year: car registration, lab work, a refill, Costco share"},
    {"what": "Anthropic", "group": "Subscriptions", "amount": 109.10, "match": r"anthropic", "lo": 15, "hi": 250},
    {"what": "Spotify", "group": "Subscriptions", "amount": 14.17, "match": r"spotify", "lo": 5, "hi": 30},
    {"what": "Ring", "group": "Subscriptions", "amount": 21.80, "match": r"^ring\b", "lo": 5, "hi": 25, "note": "two plans, both yours"},
    {"what": "Car wash", "group": "Subscriptions", "amount": round(21.00 * 13 / 12, 2), "match": r"cobblestone", "lo": 15, "hi": 30, "note": "every 4 weeks"},
    {"what": "Nutrafol", "group": "Subscriptions", "amount": round(460.40 * 365 / 180 / 12, 2), "from": "2026-11",
     "note": "about $403 on Nov 29, then about $460 with tax every 180 days (next late May); on Chase Sapphire"},
    {"what": "Google One", "group": "Subscriptions", "amount": 19.99, "from": "2027-02", "match": r"google", "lo": 5, "hi": 30, "note": "$19.99 a month once the free trial ends Feb 13"},
]


def paydays_in(year: int, month: int) -> list[date]:
    first = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    d, _ = period_for(first)
    if d < first:
        d += timedelta(days=14)
    out = []
    while d < nxt:
        out.append(d)
        d += timedelta(days=14)
    return out


def _month_lines(key: str) -> list[dict]:
    return [b for b in BUDGET if b.get("from", "0000-00") <= key <= b.get("until", "9999-99")]


def monthly_budget(conn, today: date, months: int = 12) -> dict:
    """This month with what actually went out, then the months after it as planned."""
    out = []
    y, m = today.year, today.month
    for i in range(months):
        key = f"{y:04d}-{m:02d}"
        first = date(y, m, 1)
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        pays = paydays_in(y, m)
        lines = []
        rows = None
        if i == 0:  # only this month has actuals worth showing
            rows = [dict(r) for r in conn.execute(
                "SELECT -t.amount AS amt, COALESCE(t.merchant_name, '') || ' | ' || t.name AS what, t.pfc_detailed AS cat"
                " FROM transactions t WHERE t.amount < 0 AND COALESCE(t.authorized_date, t.date) >= ?"
                " AND COALESCE(t.authorized_date, t.date) < ?", (first.isoformat(), nxt.isoformat()))]
        for b in _month_lines(key):
            actual = None
            if rows is not None and ("match" in b or "cats" in b):
                hits = [r["amt"] for r in rows if r["cat"] in b.get("cats", ())
                        or ("match" in b and b["lo"] <= r["amt"] <= b["hi"]
                            and any(re.search(b["match"], p.strip(), re.I) for p in r["what"].split("|")))]
                actual = round(sum(hits), 2)
            lines.append({"what": b["what"], "group": b["group"], "amount": b["amount"], "actual": actual,
                          "paycheck": bool(b.get("paycheck")), "note": b.get("note", "")})
        income = round(len(pays) * PAYCHECK, 2)
        bills = round(sum(l["amount"] for l in lines if not l["paycheck"]), 2)
        spending = round(len(pays) * PER_PERIOD, 2)
        month = {"key": key, "label": first.strftime("%B %Y"), "paydays": [p.isoformat() for p in pays],
                 "bonus": len(pays) == 3, "income": income, "bills": bills, "spending": spending,
                 "left": round(income - bills - spending, 2), "lines": lines}
        if i == 0:
            got = conn.execute(
                "SELECT COALESCE(SUM(t.amount), 0) FROM transactions t JOIN accounts a ON a.id = t.account_id"
                " WHERE a.mask = ? AND t.amount > 0 AND t.pfc_detailed = 'INCOME_SALARY' AND t.date >= ? AND t.date < ?",
                (BILLS_ACCOUNT, first.isoformat(), nxt.isoformat())).fetchone()[0]
            spent_rows = _rows(conn, first, min(nxt, today + timedelta(days=1)))
            month["income_actual"] = round(float(got), 2)
            month["spending_actual"] = round(_cost(spent_rows) - _paid_back(spent_rows), 2)
        out.append(month)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return {"paycheck": PAYCHECK, "per_check": round(PER_PERIOD, 2), "months": out}


# ---- Money moves (Eddie, Nov 22) -------------------------------------------------------
# He moves round amounts out of Chase checking himself. The first paycheck of each month
# puts rent into Chase Savings, and he moves it back before rent goes out; the loan comes
# straight out of checking after the second paycheck (Eddie, Nov 22). Every paycheck sends
# the quarterly and yearly money to Ally Savings, and when one of those bills lands on a
# card he pulls that amount back. The app reminds him; it never moves money.
MOVES_FROM = date(2026, 11, 27)   # first payday under this plan
TO_CHASE_SAVINGS = 550.00          # rent is $542; first paycheck of the month only
TO_ALLY = 140.00                   # the quarterly and yearly bills are about $139 a paycheck, rounded up
TO_ALLY_BEFORE = (date(2026, 12, 11), 250.00)  # paychecks before this sent $250 (car insurance in it)
# What the $140 is made of, per paycheck (the plan of Nov 22, less car insurance from Dec 12).
# Only bills more than a month apart go to Ally (his rule, Dec 12). Car insurance left on Dec 12:
# GEICO bills monthly, so its half goes to Chase Savings with rent's (see SAVED_BILLS).
# Shown line by line on the Set aside screen (his ask, Nov 28); the last line is the rounding.
ALLY_PARTS = [("Car repairs", 50.00), ("Nutrafol", 41.30), ("Therapy", 25.00),
              ("Small yearly stuff", 17.15), ("Checkups (not Solensia)", 5.21)]
ALLY_PARTS.append(("Rounded up", round(TO_ALLY - sum(x for _, x in ALLY_PARTS), 2)))
# The student loan moves to Ally (his plan, Nov 24): $350 a paycheck rides along to Ally Savings,
# a recurring Ally transfer moves the payment to Ally Spending before the 28th, and Aidvantage
# autopays from Ally Spending. The Nov 28 payment still comes out of Chase checking.
# Dec 4: the loan stays at the $327.26 minimum until a new job, so $165 a paycheck covers it.
LOAN_PAYMENT = 327.26
LOAN_TO_ALLY = 165.00
LOAN_ALLY_FROM = date(2026, 12, 11)  # first paycheck that sends the loan money to Ally


def to_ally(payday: date) -> float:
    base = TO_ALLY_BEFORE[1] if payday < TO_ALLY_BEFORE[0] else TO_ALLY
    return base + (LOAN_TO_ALLY if payday >= LOAN_ALLY_FROM else 0.0)


# Even bills (his rule, Nov 28): from the Dec 11 paycheck on, every paycheck carries half of each
# monthly bill, so no paycheck is heavier than another. The third paycheck in a month still carries
# none. Rent's half goes to Chase Savings ($275, was $550 on the first paycheck); the other bills'
# halves stay in checking as bills money, and the bills are paid from it, not from the wallet.
EVEN_FROM = date(2026, 12, 11)
RENT_HALF = 275.00
# The Nov 27 paycheck starts it off, so the December bills that come before Dec 25 are covered:
# half of December's rent to Chase Savings, and $155 of bills money held in checking.
EVEN_START = date(2026, 11, 27)
EVEN_START_BILLS = 155.00


def even_bills(payday: date) -> list[dict]:
    """Half of each monthly bill paid from checking or a card, for one paycheck. Bills saved in
    Chase Savings (rent, GEICO) are apart: see savings_halves."""
    if payday < EVEN_FROM or _bonus_check(payday):
        return []
    out = []
    for b in BILLS:
        if b["what"] in SAVED_BILLS or not _due_dates(b, payday, payday + timedelta(days=62)):
            continue
        monthly = b["amount"] * 365 / b["every"] / 12 if "every" in b else b["amount"]
        out.append({"what": b["what"], "amount": round(monthly / 2, 2)})
    return out


def savings_halves(payday: date) -> list[tuple[str, float]]:
    """What one paycheck puts in Chase Savings for bills: rent's half and each other saved bill's half."""
    out = [("Rent", _rent_move(payday))] if _rent_move(payday) else []
    if payday >= EVEN_FROM and not _bonus_check(payday):
        out += [(b["what"], round(SAVED_BILLS[b["what"]] / 2, 2)) for b in BILLS
                if b["what"] in SAVED_BILLS and b["what"] != "Rent" and _due_dates(b, payday, payday + timedelta(days=62))]
    return out


def _bill_hit(r, mine: set):
    """The bill a charge pays, if it's one (on a card, or from checking), else None."""
    if float(r["amount"]) >= 0 or _is_spending(r) or r["is_transfer"] or r["transfer_kind"] in ("card_payment", "self_transfer"):
        return None
    if r["account_type"] != "credit" and r["pid"] not in mine:
        return None  # Ally pays its own bills from the money moved there
    amt = -float(r["amount"])
    name = (r["what"] or "").lower() + " | " + (r["raw_name"] or "").lower()
    return next((x for x in BILLS if any(re.search(x["match"], part.strip()) for part in name.split("|"))
                 and x.get("each_lo", x["lo"]) <= amt <= x.get("each_hi", x["hi"])), None)


def _checking_pids(conn) -> set:
    acct = conn.execute("SELECT id FROM accounts WHERE mask = ?", (BILLS_ACCOUNT,)).fetchone()
    return {r[0] for r in conn.execute("SELECT plaid_transaction_id FROM transactions WHERE account_id = ?",
                                       (acct["id"],))} if acct else set()


def bills_money(conn, upto: date) -> float:
    """The bills money held in checking on the morning of `upto`: what the paychecks put in,
    less the even bills paid from it (rent lives in Chase Savings and is counted there)."""
    if upto <= EVEN_START:
        return 0.0
    held, p = EVEN_START_BILLS, EVEN_FROM
    while p < upto:
        held += sum(x["amount"] for x in even_bills(p))
        p += timedelta(days=14)
    if upto > EVEN_FROM:
        mine = _checking_pids(conn)
        for r in _rows(conn, EVEN_FROM, upto):
            bill = _bill_hit(r, mine)
            if bill and bill["what"] not in SAVED_BILLS:
                held += float(r["amount"])
    return round(held, 2)


def _rent_move(payday: date) -> float:
    if payday >= EVEN_FROM or payday == EVEN_START:
        return RENT_HALF
    return TO_CHASE_SAVINGS if _first_check(payday) else 0.0
CHASE_SAVINGS, ALLY_SPENDING, ALLY_SAVINGS = "6725", "2628", "2617"
# Monthly bills whose halves sit in Chase Savings, an instant transfer back (his rule, Dec 12: bills
# due within about a month go to Chase Savings, longer ones to Ally). bill -> amount to move back.
SAVED_BILLS = {"Rent": 542.00, "GEICO": 226.18}
SAVED_FROM = date(2026, 12, 1)     # bills due before this were paid from checking as before
MOVE_BACK_DAYS = 6                 # start asking this many days before the bill is due
# Quarterly and yearly bills that land on a card and come back out of Ally.
FROM_ALLY = [
    # Only the GEICO down payment (Dec 2): the monthly charges come out of Chase Savings.
    {"what": "Car insurance", "cats": {"GENERAL_SERVICES_INSURANCE"}, "until": date(2026, 12, 31)},
    {"what": "Therapy", "cats": {"MEDICAL_PRIMARY_CARE"}},
    # Not the monthly Solensia shot: that was $124.50 and is $133 from Nov 22 (D sent her $66.50 half
    # the same day). It's a monthly bill in the budget, so it never comes back from Ally.
    {"what": "Vet visit", "cats": {"MEDICAL_VETERINARY_SERVICES"}, "lo": 140.00},
    {"what": "Lab work", "match": r"sonora quest|labcorp|quest diag"},
    {"what": "Car registration", "match": r"az mvd|mvd fee|servicearizona"},
]
FROM_ALLY_SINCE = date(2026, 11, 22)
# Big ones on a card the app can't see yet (the new card isn't linked): date, what, amount.
# (GEICO was going to be $1,257.50 up front from savings; it ended up monthly, so nothing here now.)
FROM_ALLY_KNOWN = []


def _tx(conn, mask: str, a: date, b: date):
    return conn.execute(
        "SELECT t.amount, LOWER(COALESCE(t.merchant_name, '') || ' | ' || t.name) AS what FROM transactions t"
        " JOIN accounts acc ON acc.id = t.account_id WHERE acc.mask = ?"
        " AND COALESCE(t.authorized_date, t.date) BETWEEN ? AND ?", (mask, a.isoformat(), b.isoformat())).fetchall()


def _moved(conn, mask: str, pattern: str, lo: float, a: date, b: date, sign: int) -> bool:
    """Whether account `mask` shows a matching transfer of at least `lo` between a and b.
    sign -1 looks for money leaving the account, +1 for money arriving."""
    return any(float(r["amount"]) * sign >= lo and re.search(pattern, r["what"]) for r in _tx(conn, mask, a, b))


def _first_check(payday: date) -> bool:
    return paydays_in(payday.year, payday.month)[:1] == [payday]


def _bonus_check(payday: date) -> bool:
    """The third paycheck in a month: the bills are already covered by the other two."""
    return payday in paydays_in(payday.year, payday.month)[2:]


# ---- On the way (his ask, Nov 28) -------------------------------------------------------
# Money he has sent that the banks don't show yet, from his word or a confirmation email.
# Each one counts on both accounts until that bank shows it, then drops out by itself.
# (date sent, from mask, to mask, amount, what)
IN_FLIGHT = [
    (date(2026, 11, 27), "7372", "9203", 477.20, "Sapphire payment"),         # Chase email, Nov 27
    (date(2026, 11, 27), "7372", "1271", 391.96, "Samsung card payment"),     # Barclays email, from Chase ..7372
    (date(2026, 11, 27), "7372", "2098", 95.65, "MGM card payment"),          # FNBO email; source account assumed
    (date(2026, 11, 28), "7372", "6725", 450.00, "Black Friday Fund refill"), # his word, Nov 28
    (date(2026, 11, 28), "7372", "2617", 250.00, "Bills to Ally Savings"),    # his word, Nov 28
]
IN_FLIGHT_DAYS = 10  # one the banks never show stops counting after this long


def _shows(conn, mask: str, amount: float, sign: int, since: date) -> bool:
    """Whether account `mask` shows this amount arriving (sign +1) or leaving (-1) since `since`."""
    return any(abs(float(r["amount"]) * sign - amount) < 0.5
               for r in _tx(conn, mask, since, since + timedelta(days=IN_FLIGHT_DAYS + 7)))


def in_flight(conn, today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    for d, src, dst, amt, what in IN_FLIGHT:
        if today > d + timedelta(days=IN_FLIGHT_DAYS):
            continue
        since = d - timedelta(days=2)
        src_open = not _shows(conn, src, amt, -1, since)
        dst_open = not _shows(conn, dst, amt, 1, since)
        if src_open or dst_open:
            out.append({"date": d.isoformat(), "from": src, "to": dst, "amount": amt, "what": what,
                        "src_open": src_open, "dst_open": dst_open})
    return out


def in_flight_adjust(conn, today: date | None = None) -> dict:
    """Mask -> what to add to the balance the bank reports. Cards report what's owed, so a
    payment arriving lowers it."""
    kinds = {r["mask"]: r["type"] for r in conn.execute("SELECT mask, type FROM accounts")}
    adj, notes = {}, {}
    for f in in_flight(conn, today):
        for mask, sign, open_ in ((f["from"], -1, f["src_open"]), (f["to"], 1, f["dst_open"])):
            if open_:
                delta = -sign * f["amount"] if kinds.get(mask) == "credit" else sign * f["amount"]
                adj[mask] = round(adj.get(mask, 0.0) + delta, 2)
                notes.setdefault(mask, []).append({"what": f["what"], "amount": round(delta, 2)})
    return {"adj": adj, "notes": notes}


def _flight_sent(conn, dst_masks: tuple, a: date, b: date, amount: float | None = None) -> float:
    """In-flight money out of checking to these accounts, sent between a and b, that neither bank shows yet."""
    return sum(f["amount"] for f in in_flight(conn)
               if f["from"] == BILLS_ACCOUNT and f["to"] in dst_masks and a <= date.fromisoformat(f["date"]) <= b
               and f["src_open"] and f["dst_open"] and (amount is None or abs(f["amount"] - amount) < 0.5))


def _usd(x: float) -> str:
    return f"${x:,.0f}" if abs(x - round(x)) < 0.005 else f"${x:,.2f}"


def _sent_to_ally(conn, a: date, b: date) -> float:
    """Money that left Chase checking for Ally between a and b, as either bank shows it."""
    if b < a:
        return 0.0
    chase = sum(-float(r["amount"]) for r in _tx(conn, BILLS_ACCOUNT, a, b)
                if float(r["amount"]) < 0 and re.search(r"ally", r["what"]))
    ally = sum(float(r["amount"]) for mask in (ALLY_SAVINGS, ALLY_SPENDING) for r in _tx(conn, mask, a, b)
               if float(r["amount"]) > 0 and re.search(r"jpmorgan|chase", r["what"]))
    return max(chase, ally) + _flight_sent(conn, (ALLY_SAVINGS, ALLY_SPENDING), a, b)


def money_moves(conn, today: date) -> list[dict]:
    """What he should move by hand right now. Each is done once the bank shows it."""
    start, nxt = period_for(today)
    moves = []
    payday_period = start >= MOVES_FROM and not _bonus_check(start)
    if payday_period:
        a, b = start - timedelta(days=1), nxt - timedelta(days=1)
        rent = _rent_move(start)
        if rent:
            # Matched on the amount, so the $450 fund refill to the same account isn't taken for it.
            sent = any(abs(-float(r["amount"]) - rent) < 1 and re.search(r"to sav|6725", r["what"])
                       for r in _tx(conn, BILLS_ACCOUNT, a, b))
            moves.append({"id": f"pay-{start}-chase", "kind": "payday", "bank": "chase", "date": start.isoformat(),
                          "what": "Rent" + (", half" if rent == RENT_HALF else ""), "amount": rent,
                          "why": ("Half of December's rent, so every paycheck from Dec 11 carries the same" if start == EVEN_START
                                  else "Half of rent, parked until it's due" if rent == RENT_HALF else "Parked until rent is due"),
                          "from": "Chase checking ··7372", "to": "Chase Savings ··6725",
                          "how": "Chase → Pay & transfer → Transfer between your accounts. It's instant.",
                          "done": sent or _flight_sent(conn, (CHASE_SAVINGS,), a, b, rent) > 0})
        for what, half in savings_halves(start):
            if what == "Rent":
                continue
            label = "Car insurance" if what == "GEICO" else what
            sent = any(abs(-float(r["amount"]) - half) < 1 and re.search(r"to sav|6725", r["what"])
                       for r in _tx(conn, BILLS_ACCOUNT, a, b))
            moves.append({"id": f"pay-{start}-chase-{what.lower()}", "kind": "payday", "bank": "chase", "date": start.isoformat(),
                          "what": f"{label}, half", "amount": half,
                          "why": f"Half of the monthly {what} bill, parked until it's due (a month or less, so not Ally)",
                          "from": "Chase checking ··7372", "to": "Chase Savings ··6725",
                          "how": "Chase → Pay & transfer → Transfer between your accounts. It's instant.",
                          "done": sent or _flight_sent(conn, (CHASE_SAVINGS,), a, b, half) > 0})
    for r in routed(conn, start):
        sent = any(abs(-float(t["amount"]) - r["amount"]) < 1 and re.search(r["pattern"], t["what"])
                   for t in _tx(conn, BILLS_ACCOUNT, start - timedelta(days=1), nxt))
        moves.append({"id": f"route-{r['id']}-{start}", "kind": "fund", "bank": "chase", "date": start.isoformat(),
                      "what": f"{r['what']} (was {r['from_name']})", "amount": r["amount"], "why": "Freed-up money you assigned",
                      "from": "Chase checking ··7372", "to": r["to"],
                      "how": "Chase → Pay & transfer. Moves to Chase Savings are instant; to Ally take 1–3 days.",
                      "done": sent})
    back = round(fund_left(FUND_CLOSE), 2)
    if start == FUND_CLOSE and back > 0:
        moves.append({"id": f"fund-close-{FUND_CLOSE}", "kind": "fund", "bank": "chase", "date": FUND_CLOSE.isoformat(),
                      "what": "Black Friday Fund leftover back to spending money", "amount": back, "why": "The fund is closing",
                      "from": "Chase Savings ··6725", "to": "Chase checking ··7372",
                      "how": "Chase → Pay & transfer → Transfer between your accounts. It's instant.",
                      "done": _moved(conn, BILLS_ACCOUNT, r"from sav|6725", back - 1, FUND_CLOSE - timedelta(days=1), nxt, 1)})
    for d, x in FUND_REFILLS:
        if start <= d < nxt:
            moves.append({"id": f"fund-{d}", "kind": "fund", "bank": "chase", "date": d.isoformat(),
                          "what": "Black Friday Fund refill", "amount": x, "why": FUND_REFILL_WHY.get(d, "Top-up for the fund"),
                          "from": "Chase checking ··7372", "to": "Chase Savings ··6725",
                          "how": "Chase → Pay & transfer → Transfer between your accounts. It's instant.",
                          "done": _moved(conn, BILLS_ACCOUNT, r"to sav|6725", x - 1, d - timedelta(days=1), nxt, -1)
                                  or _flight_sent(conn, (CHASE_SAVINGS,), d - timedelta(days=1), nxt, x) > 0})
    # Before rent and the loan come out of checking, their money comes back from Chase Savings.
    for bill in BILLS:
        back = SAVED_BILLS.get(bill["what"])
        if not back:
            continue
        for due in _due_dates(bill, today - timedelta(days=5), today + timedelta(days=MOVE_BACK_DAYS + 1)):
            if due < SAVED_FROM:
                continue
            w0, w1 = due - timedelta(days=12), due + timedelta(days=5)
            if any(bill["lo"] <= -float(r["amount"]) <= bill["hi"] and re.search(bill["match"], r["what"])
                   for r in _tx(conn, BILLS_ACCOUNT, w0, w1)):
                continue  # already paid
            moves.append({"id": f"back-{bill['what']}-{due}", "kind": "back", "bank": "chase", "date": due.isoformat(),
                          "what": bill["what"].replace(" autopay", "") + f", due {due:%b} {due.day}", "amount": back,
                          "why": "Back to checking so it can be paid",
                          "from": "Chase Savings ··6725", "to": "Chase checking ··7372",
                          "how": "Chase → Pay & transfer → Transfer between your accounts. It's instant.",
                          "done": _moved(conn, BILLS_ACCOUNT, r"from sav|6725", back - 1, due - timedelta(days=10), today, 1)})
    # No reminder to pay checking back for envelope buys: Chase checking, Chase Savings and Ally
    # Spending are one pool to him (Nov 23), so the wallet just counts that money as owed back.
    # Quarterly and yearly bills that landed on a card: that much comes back from Ally.
    hits = []
    for r in conn.execute(
            "SELECT -t.amount AS amt, COALESCE(t.authorized_date, t.date) AS day, t.pfc_detailed AS cat,"
            " COALESCE(t.merchant_name, t.name) AS what FROM transactions t JOIN accounts acc ON acc.id = t.account_id"
            " WHERE acc.type = 'credit' AND t.amount < 0 AND t.pending = 0 AND COALESCE(t.authorized_date, t.date) >= ?"
            " ORDER BY day", (FROM_ALLY_SINCE.isoformat(),)):
        for f in FROM_ALLY:
            ok = (r["cat"] in f.get("cats", ())) or ("match" in f and re.search(f["match"], (r["what"] or "").lower()))
            if ok and float(r["amt"]) >= f.get("lo", 0) and r["day"] <= f.get("until", date.max).isoformat():
                hits.append((r["day"], f["what"], round(float(r["amt"]), 2)))
                break
    for when, what, amt, pat in FROM_ALLY_KNOWN:
        seen = any(re.search(pat, (r["what"] or "").lower()) for r in conn.execute(
            "SELECT COALESCE(t.merchant_name, t.name) AS what FROM transactions t WHERE t.amount < 0"
            " AND COALESCE(t.authorized_date, t.date) BETWEEN ? AND ?",
            ((when - timedelta(days=30)).isoformat(), (when + timedelta(days=10)).isoformat())))
        if not seen and today >= when - timedelta(days=MOVE_BACK_DAYS):
            hits.append((when.isoformat(), what, amt))
    hits.sort()
    pulled = 0.0
    for mask in (ALLY_SPENDING, ALLY_SAVINGS):
        pulled += sum(-float(r["amount"]) for r in _tx(conn, mask, FROM_ALLY_SINCE, today + timedelta(days=1))
                      if float(r["amount"]) < 0 and re.search(r"jpmorgan|chase", r["what"]) and "6725" not in r["what"])
    # What this paycheck still owes Ally. An earlier paycheck that sent less than its share was a
    # bill coming back the short way (see below), so that shortfall counts as pulled.
    day1 = timedelta(days=1)
    due_prev, p = 0.0, MOVES_FROM
    while p < start:
        due_prev += 0.0 if _bonus_check(p) else to_ally(p)
        p += timedelta(days=14)
    cur_due = to_ally(start) if payday_period else 0.0
    pulled += max(due_prev - _sent_to_ally(conn, MOVES_FROM - day1, start - 2 * day1), 0.0)
    cur_out = max(cur_due - _sent_to_ally(conn, start - day1, nxt - day1), 0.0)
    owed = []  # (day, label, still to come back), oldest first, each paid back in turn
    for day_, what, amt in hits:
        if pulled >= amt - 0.5:
            pulled -= amt
            continue
        d = date.fromisoformat(day_)
        owed.append((day_, what, f"{what}, {'charged' if d <= today else 'due'} {d:%b} {d.day}", round(amt - pulled, 2)))
        pulled = 0.0
    bills_lines = [{"t": t, "a": _usd(x)} for t, x in ALLY_PARTS] + (
        [{"t": "Student loan", "a": _usd(LOAN_TO_ALLY)}] if payday_period and start >= LOAN_ALLY_FROM else [])
    # One line for the paycheck's bills; the page opens it to show each bill.
    bills_line = {"t": "Each paycheck", "a": _usd(cur_due), "parts": bills_lines}
    send = {"id": f"pay-{start}-ally", "kind": "payday", "bank": "ally", "date": start.isoformat(),
            "what": "Quarterly and yearly bills" + (" + student loan" if payday_period and start >= LOAN_ALLY_FROM else ""),
            "why": [bills_line],
            "from": "Chase checking ··7372", "to": "Ally Savings ··2617",
            "how": "Ally → Transfers → from your Chase checking into Ally Savings. Takes 1–3 days."}
    pull = {"kind": "ally", "bank": "ally", "from": "Ally Savings ··2617", "to": "Chase checking ··7372",
            "how": "Ally → Transfers → Savings to your Chase checking. Takes 1–3 days, so do it before the card is due."}
    if cur_out >= 1 and owed:
        # Money owed both ways between the same two accounts is one transfer for the difference
        # (his ask, Nov 28): $250 to Ally and $133 back is just $117 to Ally.
        back_out = sum(x for *_, x in owed)
        net = round(cur_out - back_out, 2)
        if net >= 1:
            moves.append({**send, "amount": net, "done": False,
                          "why": ([bills_line] if abs(cur_out - cur_due) < 1 else [{"t": "Bills, still to send", "a": _usd(cur_out)}])
                                 + [{"t": label, "a": "−" + _usd(x)} for _, _, label, x in owed]
                                 + [{"t": "Total", "a": _usd(net), "total": True}]})
        elif net <= -1:
            moves.append({**pull, "id": f"ally-net-{start}", "date": start.isoformat(), "what": "Back from Ally", "amount": -net,
                          "why": [{"t": label, "a": _usd(x)} for _, _, label, x in owed]
                                 + [{"t": "This paycheck's bills", "a": "−" + _usd(cur_out)}, {"t": "Total", "a": _usd(-net), "total": True}],
                          "done": False})
        else:
            moves.append({**send, "amount": cur_due, "done": True})
    else:
        if payday_period:
            moves.append({**send, "amount": cur_out if cur_out >= 1 else cur_due, "done": cur_out < 1})
        for day_, what, label, x in owed:
            moves.append({**pull, "id": f"ally-{day_}-{what}", "date": day_, "what": label, "amount": x,
                          "why": "Went on a card, so it comes back", "done": False})
    # No interest sweeps: he only moves money to put it aside for a bill, like rent (Nov 23).
    return moves


# ---- Money calendar (his ask, Nov 24) ----------------------------------------------------
# Paydays, bills, money moves and drives by date, for the page's calendar.
def _paid_near(conn, bill: dict, due: date) -> bool:
    for r in conn.execute("SELECT -t.amount AS amt, COALESCE(t.merchant_name, '') || ' | ' || t.name AS what FROM transactions t"
                          " WHERE t.amount < 0 AND COALESCE(t.authorized_date, t.date) BETWEEN ? AND ?",
                          ((due - timedelta(days=12)).isoformat(), (due + timedelta(days=5)).isoformat())):
        if bill.get("each_lo", bill["lo"]) <= r["amt"] <= bill.get("each_hi", bill["hi"]) and                 any(re.search(bill["match"], part.strip().lower()) for part in r["what"].split("|")):
            return True
    return False


def money_calendar(conn, today: date, ahead: int = 90) -> list[dict]:
    # From the first of last month, so the page's calendar never shows a half-empty month.
    a = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    b = today + timedelta(days=ahead)
    out = []
    d, _ = period_for(a)
    while d < b:  # paydays
        if d >= a:
            out.append({"date": d.isoformat(), "what": "Payday" + (" (bonus check)" if _bonus_check(d) else ""),
                        "amount": PAYCHECK, "kind": "payday", "done": d <= today})
            if d >= MOVES_FROM:
                for m in money_moves(conn, d):
                    if m["kind"] in ("payday", "fund"):
                        out.append({"date": d.isoformat(), "what": f'Move: {m["what"]}', "amount": m["amount"],
                                    "kind": "move", "note": f'{m["from"]} → {m["to"]}', "done": bool(m["done"]) and d <= today})
        d += timedelta(days=14)
    for bill in BILLS:
        for due in _due_dates(bill, a, b):
            back = SAVED_BILLS.get(bill["what"])
            if back and due >= SAVED_FROM:  # its money comes back from Chase Savings a few days before
                out.append({"date": (due - timedelta(days=3)).isoformat(), "what": f'Move: {bill["what"]} back to checking',
                            "amount": back, "kind": "move", "note": "Chase Savings ··6725 → Chase checking ··7372",
                            "done": due < today})
            out.append({"date": due.isoformat(), "what": bill["what"].replace(" autopay", ""), "amount": _bill_amt(bill, due),
                        "kind": "bill", "note": "on a card" if bill.get("card") else "",
                        "done": due <= today + timedelta(days=1) and _paid_near(conn, bill, due)})
    y, m = a.year, a.month
    while date(y, m, 1) < b:
        loan = date(y, m, 28)
        if loan > date(2026, 11, 30) and a <= loan < b:  # from Ally Spending after Nov
            out.append({"date": loan.isoformat(), "what": "Student loan", "amount": LOAN_PAYMENT, "kind": "bill",
                        "note": "autopay from Ally Spending", "done": loan < today})
        mid = date(y, m, 20)
        if a <= mid < b:
            for w, x in OTHER_MONTHLY:
                out.append({"date": mid.isoformat(), "what": w, "amount": x, "kind": "bill", "note": "around the 20th",
                            "done": mid < today})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    for when, what, amt, _ in FROM_ALLY_KNOWN:
        if a <= when < b:
            out.append({"date": when.isoformat(), "what": what, "amount": amt, "kind": "bill", "note": "on a card; Ally pays it back",
                        "done": when < today})
    for x in PRIVATE_SUBS:
        if a <= x["due"] < b:
            out.append({"date": x["due"].isoformat(), "what": x["what"], "amount": x["amount"], "kind": "bill",
                        "note": "on Chase Sapphire; a bill, not spending money", "done": x["due"] < today})
    for t0, t1, what, gas in TRIPS:
        if a <= t0 < b:
            out.append({"date": t0.isoformat(), "what": f"Drive: {what}", "amount": gas, "kind": "trip", "note": "gas budgeted",
                        "done": t1 < today})
    out.sort(key=lambda e: (e["date"], {"payday": 0, "move": 1, "bill": 2, "trip": 3}[e["kind"]]))
    return out


# ---- Paycheck by paycheck ---------------------------------------------------------------
# His wallet rules (Nov 22-23):
#  - Whatever a paycheck leaves stays in the wallet and carries into the next one. Negative is
#    allowed: it means cut back until the wallet is green again.
#  - A card charge leaves the wallet the moment it hits, pending or not. Paying a card is not a
#    wallet event; card payments are never money in. Card rewards and statement credits are.
#  - Envelopes come out of the wallet: Black Friday Fund transfers ($450), student loan saving
#    ($350), the payday moves ($550 rent, $250 Ally). What an envelope buys is shown on its own
#    and never taken from the wallet twice. When checking fronts an envelope's purchase, the
#    envelope pays checking back from Chase Savings; that transfer isn't wallet money either.
#  - Each actual card ends with a check against the bank: checking less cards, plus what the
#    envelopes still owe checking, should equal the wallet.
WALLET_FROM = date(2026, 10, 30)  # October's bonus paycheck; the chain starts that morning
# Samsung: the Galaxy Watch (Dec 3) is the fund's, not a wallet charge; only covered charges count.
FUND_MERCHANTS = ("amazon", "micro center", "microperfume", "logitech", "feetures", "samsung")
FUND_TOPUPS = [(date(2026, 11, 22), 75.00), *FUND_REFILLS, *FUND_FROM_LOAN]  # decided in chat; counts until the transfer shows up
# Fund buys paid partly in cash, which no bank sees. The Micro Center receipt (Nov 8) totals $709.14:
# $409.14 on the Samsung card and $300 in cash from the Costco returns. Shown only; no bank effect.
FUND_CASH = [(date(2026, 11, 8), "Micro Center, cash part", 300.00)]
OTHER_MONTHLY = [("Kitty shot, your half", 66.50), ("Prescription", 24.67)]  # not in BILLS; due around the 20th
FROM_CHASE_SAVINGS = r"from sav|6725"


def _move_kind(amount: float) -> str:
    """What a transfer out of checking was for, by his amounts."""
    for target, kind in ((450, "fund"), (425, "fund"), (350, "Saved for the student loan"),
                         (TO_CHASE_SAVINGS, "To Chase Savings for rent"), (RENT_HALF, "To Chase Savings for rent"),
                         (SAVED_BILLS["GEICO"] / 2, "To Chase Savings for car insurance"),
                         (TO_ALLY, "To Ally Savings"), (TO_ALLY_BEFORE[1], "To Ally Savings"),
                         (TO_ALLY + LOAN_TO_ALLY, "To Ally Savings (bills + loan)")):
        if abs(amount - target) < 1:
            return kind
    return "Moved to savings"


def _real(conn, day: date) -> float:
    """Checking less every card balance (pending included) on the morning of `day`."""
    since = day.isoformat()
    total = 0.0
    for a in conn.execute("SELECT id, mask, type, current_balance, available_balance FROM accounts"
                          " WHERE mask = ? OR type = 'credit'", (BILLS_ACCOUNT,)).fetchall():
        moved = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE account_id = ?"
                             " AND COALESCE(authorized_date, date) >= ?", (a["id"], since)).fetchone()[0]
        if a["type"] == "credit":
            held = 0.0 if a["mask"] in BALANCE_HAS_PENDING else conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE account_id = ? AND pending = 1",
                (a["id"],)).fetchone()[0]
            total -= float(a["current_balance"] or 0) - held + moved
        else:
            bal = a["available_balance"] if a["available_balance"] is not None else a["current_balance"]
            total += float(bal or 0) - moved
    return total


def _is_fund_buy(r) -> bool:
    name = (r["what"] or "").lower() + " | " + (r["raw_name"] or "").lower()
    return float(r["amount"]) < 0 and _is_covered(r) and any(m in name for m in FUND_MERCHANTS)


def _is_fund_refund(r) -> bool:
    name = (r["what"] or "").lower() + " | " + (r["raw_name"] or "").lower()
    return float(r["amount"]) > 0 and _is_covered(r) and any(m in name for m in FUND_MERCHANTS)


def _envelope_owed(conn, upto: date) -> float:
    """What envelopes owe checking on the morning of `upto`: Black Friday buys on the cards and rent
    paid from checking once it's saved in Chase Savings, less what Chase Savings has sent back."""
    rows = _rows(conn, WALLET_FROM, upto)
    acct = conn.execute("SELECT id FROM accounts WHERE mask = ?", (BILLS_ACCOUNT,)).fetchone()
    mine = {r[0] for r in conn.execute("SELECT plaid_transaction_id FROM transactions WHERE account_id = ?", (acct["id"],))}
    rent = next(b for b in BILLS if b["what"] == "Rent")
    saved_cards = [b for b in BILLS if b["what"] in SAVED_BILLS and b.get("card")]
    owed = sum(-float(r["amount"]) for r in rows if _is_fund_buy(r))
    # A covered fund buy that came back (the Micro Center return, Dec 3) owes nothing for that part.
    owed -= sum(float(r["amount"]) for r in rows if _is_fund_refund(r))
    for r in rows:
        if r["pid"] not in mine:
            continue
        amt, name = float(r["amount"]), (r["what"] or "").lower() + " | " + (r["raw_name"] or "").lower()
        if amt < 0 and r["date"] >= SAVED_FROM.isoformat() and rent["lo"] <= -amt <= rent["hi"] and re.search(rent["match"], name):
            owed += -amt
        if amt > 0 and r["transfer_kind"] == "self_transfer" and re.search(FROM_CHASE_SAVINGS, name):
            owed -= amt
    for r in rows:  # GEICO lands on the Sapphire, paid off from checking, so it owes checking too
        amt, name = float(r["amount"]), (r["what"] or "").lower() + " | " + (r["raw_name"] or "").lower()
        for b in saved_cards:
            if (amt < 0 and r["account_type"] == "credit" and b["lo"] <= -amt <= b["hi"] and re.search(b["match"], name)
                    and r["date"] >= max(SAVED_FROM, b.get("start", SAVED_FROM)).isoformat()):
                owed += -amt
    return round(owed, 2)


def _flow(conn, a: date, b: date, today: date, carried: float) -> dict:
    """One paycheck's money in and out. Past days are actual; days still ahead are planned."""
    past = a <= today
    lines_in = [["Carried over in the wallet", round(carried, 2), False]]
    lines_out = []
    fund_in, env = 0.0, []
    s = summary(conn, a, live=False)
    bills = upcoming_bills(conn, a, s, 0.0)["now"]["items"]
    even = round(sum(x["amount"] for x in even_bills(a)), 2)
    tops = [x for d, x in FUND_TOPUPS if a <= d < b]
    if past:
        rows = _rows(conn, a, b)
        acct = conn.execute("SELECT id FROM accounts WHERE mask = ?", (BILLS_ACCOUNT,)).fetchone()
        mine = {r["plaid_transaction_id"] for r in conn.execute(
            "SELECT plaid_transaction_id FROM transactions WHERE account_id = ? AND COALESCE(authorized_date, date) >= ?"
            " AND COALESCE(authorized_date, date) < ?", (acct["id"], a.isoformat(), b.isoformat()))} if acct else set()
        chk = [r for r in rows if r["pid"] in mine]
        pay = sum(float(r["amount"]) for r in chk if r["pfc_detailed"] == "INCOME_SALARY")
        # Payroll is often authorized the day before payday, so a paycheck can land in the paycheck
        # before. If this payday's paycheck already posted (counted there), don't estimate it again
        # here: that doubled Nov 27's (Dec 5).
        early = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE account_id = ? AND pfc_detailed = 'INCOME_SALARY'"
            " AND date >= ? AND date < ?", (acct["id"], a.isoformat(), b.isoformat())).fetchone()[0] if acct else 0
        back = sum(float(r["amount"]) for r in chk if float(r["amount"]) > 0 and r["pfc_detailed"] != "INCOME_SALARY"
                   and r["transfer_kind"] not in ("self_transfer", "card_payment"))
        rewards = sum(float(r["amount"]) for r in rows if r["account_type"] == "credit" and float(r["amount"]) > 0
                      and _is_spending(r) and _counts_as_payback(r))
        from_ally = sum(float(r["amount"]) for r in chk if float(r["amount"]) > 0 and r["transfer_kind"] == "self_transfer"
                        and not re.search(FROM_CHASE_SAVINGS, (r["what"] or "").lower() + (r["raw_name"] or "").lower()))
        if pay or not early:
            lines_in.append(["Paycheck", round(pay or PAYCHECK, 2), not pay])
        if back:
            lines_in.append(["Paid back to you", round(back, 2), False])
        if rewards:
            lines_in.append(["Card rewards and credits", round(rewards, 2), False])
        if from_ally:
            lines_in.append(["Back from Ally for a bill it covers", round(from_ally, 2), False])
        moves = [-float(r["amount"]) for r in chk if float(r["amount"]) < 0 and r["transfer_kind"] == "self_transfer"]
        for rt in routed(conn, a):
            hit = next((m for m in moves if abs(m - rt["amount"]) < 1), None)
            if hit is not None:
                moves.remove(hit)
            lines_out.append(["To " + rt["what"], rt["amount"], hit is None])
        for x in list(tops):  # a top-up he has already made shows up as a transfer
            if any(abs(m - x) < 0.01 for m in moves):
                tops.remove(x)
        other_moves = {}
        for m in moves:
            k = _move_kind(m) if m not in [t for _, t in FUND_TOPUPS] else "fund"
            if k == "fund":
                fund_in += m
            else:
                other_moves[k] = other_moves.get(k, 0) + m
        lines_out += [[k, round(v, 2), False] for k, v in other_moves.items()]
        for i in bills:
            if i.get("move") and not i["paid"]:
                lines_out.append([i["what"], i["amount"], True])
        # Bills by what actually hit in these dates; ones not here yet are added only if still due.
        hit, other = {}, 0.0
        for r in rows:
            if _is_fund_buy(r):
                env.append({"what": r["what"], "envelope": "Black Friday Fund", "date": r["date"],
                            "amount": round(-float(r["amount"]), 2), "est": False})
                continue
            if float(r["amount"]) >= 0 or _is_spending(r) or r["is_transfer"] or r["transfer_kind"] in ("card_payment", "self_transfer"):
                continue
            if r["account_type"] != "credit" and r["pid"] not in mine:
                continue  # Ally pays its own bills from the money moved there
            amt = -float(r["amount"])
            bill = _bill_hit(r, mine)
            if not bill:
                other += amt
            elif bill["what"] in SAVED_BILLS and r["date"] >= max(SAVED_FROM, bill.get("start", SAVED_FROM)).isoformat():
                env.append({"what": bill["what"], "envelope": "Chase Savings", "date": r["date"], "amount": amt, "est": False})
            elif even:
                env.append({"what": bill["what"], "envelope": "Bills money", "date": r["date"], "amount": amt, "est": False})
                hit[bill["what"]] = None
            else:
                hit[bill["what"]] = hit.get(bill["what"], 0) + amt
        lines_out += [[w, round(x, 2), False] for w, x in hit.items() if x is not None]
        for i in bills:
            if i.get("move") or i["paid"] or i["what"] in hit or i["due"] < today.isoformat():
                continue
            if i["saved"]:
                env.append({"what": i["what"], "envelope": "Chase Savings", "date": i["due"], "amount": i["amount"], "est": True})
            elif even:
                env.append({"what": i["what"], "envelope": "Bills money", "date": i["due"], "amount": i["amount"], "est": True})
            else:
                lines_out.append([i["what"], i["amount"], True])
        if even:
            lines_out.append(["Bills (half of each month's)", even, False])
        if a == EVEN_START:
            lines_out.append(["Bills money for December", EVEN_START_BILLS, False])
        if other >= 0.01:
            lines_out.append(["Other charges (Kitty, vet, one-offs)", round(other, 2), False])
        still = max(s["left"], 0.0) if a <= today < b else 0.0
        e = needs_effect(conn, a, b, today)  # with today's view of trips, as the bank check uses
        if e:
            lines_out.append(["Groceries & gas (set aside)", e["set_aside"], False])
            lines_out.append(["Spending money", round(_cost(rows) - e["spent"] + e["over"] - e["cashin"] + still, 2), bool(still)])
        else:
            lines_out.append(["Spending money", round(_cost(rows) + still, 2), bool(still)])
        ahead = still + sum(l[1] for l in lines_out if l[2] and l[0] != "Spending money")
    else:
        lines_in.append(["Paycheck", PAYCHECK, True])
        even_era = a >= EVEN_FROM
        if even_era and not _bonus_check(a):
            # The same two moves every paycheck; netting with Ally is just how one transfer is made.
            halves = savings_halves(a)
            lines_out.append(["To Chase Savings (half of " + " and ".join(
                "rent" if w == "Rent" else "car insurance" if w == "GEICO" else w for w, _ in halves) + ")",
                round(sum(x for _, x in halves), 2), True])
            lines_out.append(["To Ally (yearly bills, student loan)", to_ally(a), True])
            lines_out.append(["Bills (half of each month's)", even, True])
            lines_out += [[w.replace(", your half", "") + " (half)", round(x / 2, 2), True] for w, x in OTHER_MONTHLY]
        for i in bills:
            if i.get("move"):
                if not even_era:
                    lines_out.append(["To " + i["what"][3:], i["amount"], True])
            elif i["saved"]:
                env.append({"what": i["what"], "envelope": "Chase Savings", "date": i["due"], "amount": i["amount"], "est": True})
            elif even_era:
                env.append({"what": i["what"], "envelope": "Bills money", "date": i["due"], "amount": i["amount"], "est": True})
            else:
                lines_out.append([i["what"], i["amount"], True])
        if not even_era and a <= date(a.year, a.month, 20) < b:
            lines_out += [[w, amt, True] for w, amt in OTHER_MONTHLY]
        env_cut = sum(needs_budget(conn, n, a, b, today) for n in NEEDS_MONTHLY) if a >= NEEDS_FROM else 0.0
        if env_cut:
            lines_out.append(["Groceries & gas (set aside)", env_cut, True])
        for rt in routed(conn, a):
            lines_out.append(["To " + rt["what"], rt["amount"], True])
        lines_out.append(["Spending money", round(PER_PERIOD - SET_ASIDE.get(a, 0.0) - env_cut
                                                  - sum(rt["amount"] for rt in routed(conn, a)), 2), True])
        ahead = 0.0
    ahead += sum(tops)
    fund_in += sum(tops)
    if fund_in:
        lines_out.append(["Into the Black Friday Fund", round(fund_in, 2), bool(tops)])
    lines_out.sort(key=lambda l: -l[1])
    if carried < 0:  # owed from before: money out, not negative money in
        lines_in = lines_in[1:]
        lines_out.insert(0, ["Short from before", round(-carried, 2), False])
    tin, tout = sum(l[1] for l in lines_in), sum(l[1] for l in lines_out)
    held = [{"what": w, "amount": x} for w, x in FUND_HELD] if a <= today < b else []
    env += [{"what": w, "envelope": "Black Friday Fund", "date": d.isoformat(), "amount": x, "est": False, "cash": True}
            for d, w, x in FUND_CASH if a <= d < b]
    env.sort(key=lambda e: e["date"])
    # Fund money moving between savings accounts: it stays in the fund, it doesn't pay checking back.
    moved = [{"what": "Moved from Ally into Chase Savings", "date": r["date"], "amount": round(float(r["amount"]), 2)}
             for r in conn.execute("""SELECT t.date, t.amount FROM transactions t JOIN accounts a ON a.id = t.account_id
                 WHERE a.mask = '6725' AND t.amount > 0 AND lower(t.name) LIKE '%ally%'
                 AND COALESCE(t.authorized_date, t.date) >= ? AND COALESCE(t.authorized_date, t.date) < ?""",
                 (a.isoformat(), b.isoformat()))]
    return {"payday": a.isoformat(), "to": (b - timedelta(days=1)).isoformat(), "actual": past,
            "carried": round(carried, 2), "ahead": round(ahead, 2),
            "in": [{"what": w, "amount": round(x, 2), "est": e} for w, x, e in lines_in],
            "out": [{"what": w, "amount": round(x, 2), "est": e} for w, x, e in lines_out],
            "total_in": round(tin, 2), "total_out": round(tout, 2), "left": round(tin - tout, 2),
            "envelopes": {"in": round(fund_in, 2), "paid": sorted(env, key=lambda e: e["date"]), "held": held, "moved": moved}}


def paycheck_flow(conn, today: date) -> list[dict]:
    """The wallet paycheck by paycheck from WALLET_FROM, each carrying into the next, with a
    bank check on each actual one. Returns last month's two paychecks and the next two."""
    start, _ = period_for(today)
    out, carried, a = [], _real(conn, WALLET_FROM), WALLET_FROM
    while a <= start + timedelta(days=28):
        b = a + timedelta(days=14)
        f = _flow(conn, a, b, today, carried)
        if f["actual"]:
            at = min(b, today + timedelta(days=1))
            wallet_then = f["left"] + f["ahead"]  # today, before what's still to come
            owed = _envelope_owed(conn, at)
            real = _real(conn, at)
            needs = envelope_balance(conn, at, today) if at > NEEDS_FROM else 0.0
            held = bills_money(conn, at)  # in checking, but not the wallet's
            f["check"] = {"date": at.isoformat(), "wallet": round(wallet_then, 2), "bank": round(real, 2),
                          "owed": owed, "needs": needs, "bills_money": held,
                          "off": round(wallet_then - real - owed + needs + held, 2)}
        out.append(f)
        carried, a = f["left"], b
    return out[-4:]


def envelope_payback(conn, today: date) -> float:
    """What Chase Savings should send checking now for envelope buys checking fronted."""
    return _envelope_owed(conn, today + timedelta(days=1))
