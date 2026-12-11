"""Tools the agent can call. Plain Python functions, written by me.

Each tool returns a dict (JSON-friendly) so the result can be fed back to the LLM.
RISKY tools change files, so agent.py asks a human before running them.
"""
import csv
import json
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).parent
STOCK = DATA / "stock.csv"
ORDERS = DATA / "orders.csv"
DRAFTS = DATA / "drafts.txt"


def _read_stock():
    # Keep catalogue reads centralized so CSV parsing is consistent everywhere.
    with open(STOCK, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def list_stock() -> list[dict[str, str]]:
    """Return all catalogue rows for the shop dashboard."""
    return _read_stock()


def _write_stock(rows):
    # Rewrite the full CSV after a stock update so the header and row format stay stable.
    with open(STOCK, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["item", "aliases", "price_pkr", "qty"])
        w.writeheader()
        w.writerows(rows)


# ---------- SAFE tools (read only) ----------

def find_item(query: str) -> dict:
    """Search the catalogue by name or alias (e.g. 'anday', 'chai')."""
    q = query.lower().strip()
    hits = []
    for r in _read_stock():
        # Aliases are stored as pipe-separated values, for example "lays|chips".
        names = [r["item"].lower()] + r["aliases"].lower().split("|")
        # A partial match also helps when the caller uses a local or abbreviated name.
        if any(q in n or n in q for n in names if n):
            hits.append({"item": r["item"], "price_pkr": int(r["price_pkr"])})
    return {"matches": hits} if hits else {"matches": [], "note": "No such item in the shop."}


def check_stock(item: str, qty: int = 1) -> dict:
    """Check if the exact catalogue item has at least qty units."""
    for r in _read_stock():
        if r["item"].lower() == item.lower():
            have = int(r["qty"])
            return {"item": r["item"], "available": have, "requested": qty,
                    "enough": have >= qty, "price_pkr": int(r["price_pkr"])}
    return {"error": f"'{item}' is not an exact catalogue name. Use find_item first."}


# ---------- RISKY tools (change something, need human approval) ----------

def update_stock(item: str, change: int) -> dict:
    """Add/subtract units of an item in stock.csv. Use a negative number after a sale."""
    rows = _read_stock()
    for r in rows:
        if r["item"].lower() == item.lower():
            new = int(r["qty"]) + int(change)
            # Prevent a sale or adjustment from recording a negative stock balance.
            if new < 0:
                return {"error": f"Would go below zero (only {r['qty']} in stock)."}
            r["qty"] = str(new)
            _write_stock(rows)
            return {"item": r["item"], "new_qty": new}
    return {"error": f"'{item}' not found."}


def save_order(customer: str, items: list) -> dict:
    """Save a confirmed order. items = [{"item": "Lays Masala", "qty": 2}, ...]"""
    # Normalize names once so item lookup is case-insensitive.
    prices = {r["item"].lower(): int(r["price_pkr"]) for r in _read_stock()}
    lines, total = [], 0
    for it in items:
        name, qty = it["item"], int(it["qty"])
        if name.lower() not in prices:
            return {"error": f"'{name}' not in catalogue."}
        total += prices[name.lower()] * qty
        lines.append(f"{qty} x {name}")
    # Only create the header if this is the first order written to the CSV.
    new_file = not ORDERS.exists()
    # Use a short, unique-enough order ID and include seconds for traceability.
    order_id = f"ORD-{datetime.now():%m%d%H%M%S}"
    with open(ORDERS, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["order_id", "time", "customer", "items", "total_pkr"])
        w.writerow([order_id, datetime.now().isoformat(timespec="seconds"),
                    customer, "; ".join(lines), total])
    return {"order_id": order_id, "total_pkr": total, "items": lines}


def draft_reply(customer: str, message: str) -> dict:
    """Save a reply draft for the shop owner. It is NEVER sent automatically."""
    with open(DRAFTS, "a", encoding="utf-8") as f:
        # Append a timestamped message block so existing drafts are preserved.
        f.write(f"--- To: {customer} ({datetime.now():%Y-%m-%d %H:%M}) ---\n{message}\n\n")
    return {"saved": True, "note": "Draft saved. The owner will send it manually."}


# name -> (function, risky?, description shown to the LLM)
TOOLS = {
    "find_item":    (find_item, False, 'find_item(query: str) - search catalogue by name/alias (English or Urdu words).'),
    "check_stock":  (check_stock, False, 'check_stock(item: str, qty: int) - exact item name; returns available units and price.'),
    "update_stock": (update_stock, True, 'update_stock(item: str, change: int) - change stock by a number (negative after a sale).'),
    "save_order":   (save_order, True, 'save_order(customer: str, items: [{"item": str, "qty": int}]) - record the order, returns total in PKR.'),
    "draft_reply":  (draft_reply, True, 'draft_reply(customer: str, message: str) - save a reply for the owner to send.'),
}
