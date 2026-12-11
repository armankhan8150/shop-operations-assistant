import sqlite3

import streamlit as st

from inbox_store import enqueue_message
from tools import list_stock


STOREFRONT_CSS = """
    <style>
    :root {
        --ink: #17233b;
        --muted: #65728a;
        --line: #e7ebf3;
        --teal: #13b8a6;
        --blue: #4776e6;
        --pink: #e866a7;
        --amber: #f3a83b;
    }
    .stApp {
        background:
            radial-gradient(ellipse at 90% 2%, rgba(71,118,230,.1), transparent 28%),
            radial-gradient(ellipse at 4% 32%, rgba(19,184,166,.08), transparent 25%),
            #f6f8fc;
        color: var(--ink);
        font-family: 'Segoe UI', 'Inter', sans-serif;
    }
    [data-testid="stHeader"] { background: transparent; }
    [data-testid="stSidebar"] {
        background: linear-gradient(165deg, #14233e 0%, #172b4d 58%, #1b3856 100%);
    }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
    [data-testid="stSidebar"] label,
    [data-testid="stSidebar"] p { color: #e1eaf5; }
    h1, h2, h3 { color: var(--ink); }
    .shop-hero {
        padding: 30px 34px;
        margin: 4px 0 24px;
        border-radius: 22px;
        color: #fff;
        background: linear-gradient(112deg, #173454 0%, #246c82 48%, #16a995 100%);
        box-shadow: 0 16px 36px rgba(25,102,120,.18);
    }
    .shop-hero .eyebrow {
        color: #b7f2e8; font-size: .73rem; font-weight: 700; letter-spacing: .14em;
    }
    .shop-hero h1 { color: #fff; margin: .35rem 0 .25rem; font-size: 2rem; }
    .shop-hero p { color: #e1f4f4; margin: 0; }
    [data-testid="stMetric"] {
        background: linear-gradient(145deg, #fff, #f8faff);
        border: 1px solid var(--line); border-top: 3px solid var(--teal);
        border-radius: 16px; padding: 14px 18px;
        box-shadow: 0 8px 26px rgba(27,49,86,.045);
    }
    [data-testid="stForm"], [data-testid="stVerticalBlockBorderWrapper"] {
        border-color: var(--line); border-radius: 16px;
    }
    .stButton > button {
        border-radius: 11px; font-weight: 700; min-height: 2.45rem;
        border: 1px solid #dfe6f0;
    }
    .stButton > button[kind="primary"] {
        background: linear-gradient(100deg, #158eaa, #16ae9a);
        border: 0; color: white;
    }
    </style>
    """


def current_catalog() -> dict[str, dict[str, int]]:
    return {
        row["item"]: {
            "price": int(row["price_pkr"]),
            "available": int(row["qty"]),
        }
        for row in list_stock()
    }


def submit_cart(customer: str, note: str, cart: dict[str, int],
                catalog: dict[str, dict[str, int]]) -> str | None:
    if not customer.strip():
        return "Please enter your name."
    if not cart:
        return "Your basket is empty."
    if any(quantity < 1 for quantity in cart.values()):
        return "Choose at least one of each selected item."
    for item, quantity in cart.items():
        entry = catalog.get(item)
        if entry is None:
            return f"{item} is no longer in the catalogue. Please refresh your cart."
        if quantity > entry["available"]:
            return f"Only {entry['available']} × {item} are available now. Please update your cart."

    lines = [
        f"- {quantity} x {item} (PKR {catalog[item]['price']:,} each)"
        for item, quantity in cart.items()
    ]
    estimated_total = sum(catalog[item]["price"] * quantity for item, quantity in cart.items())
    message = "Customer cart request:\n" + "\n".join(lines)
    message += f"\nEstimated total: PKR {estimated_total:,}"
    if note.strip():
        message += f"\nCustomer note: {note.strip()}"
    enqueue_message(customer, message)
    return None


def update_cart_quantity(item: str, quantity_key: str) -> None:
    updated_cart = dict(st.session_state.cart)
    updated_cart[item] = int(st.session_state[quantity_key])
    st.session_state.cart = updated_cart


def render_storefront() -> None:
    st.markdown(STOREFRONT_CSS, unsafe_allow_html=True)
    if "cart" not in st.session_state:
        st.session_state.cart = {}

    st.markdown(
        '<div class="shop-hero"><div class="eyebrow">SHOPDESK GROCERIES</div>'
        '<h1>Good things, made easy.</h1>'
        '<p>Browse what is in stock, build your basket, and send an order request to the shop.</p></div>',
        unsafe_allow_html=True,
    )
    if "checkout_notice" in st.session_state:
        st.success(st.session_state.pop("checkout_notice"))

    catalog = current_catalog()
    cart: dict[str, int] = st.session_state.cart
    available_items = sum(item["available"] > 0 for item in catalog.values())
    summary = st.columns(2)
    summary[0].metric("Items in catalogue", len(catalog))
    summary[1].metric("Available today", available_items)

    st.subheader("Shop the catalogue")
    st.caption("Availability is live. Items are not reserved until the shop confirms your request.")
    search = st.text_input("Search products", placeholder="Search by item or alias…")
    rows = [
        row for row in list_stock()
        if search.casefold() in f"{row['item']} {row['aliases'].replace('|', ' ')}".casefold()
    ]
    columns = st.columns(3)
    for index, row in enumerate(rows):
        item = row["item"]
        price = int(row["price_pkr"])
        available = int(row["qty"])
        quantity_in_cart = cart.get(item, 0)
        remaining = available - quantity_in_cart
        with columns[index % 3]:
            with st.container(border=True):
                st.subheader(item)
                st.markdown(f"**PKR {price:,}**")
                if available == 0:
                    st.error("Out of stock")
                else:
                    st.caption(f"{available} available")
                    if quantity_in_cart:
                        st.caption(f"{quantity_in_cart} already in your basket")
                    if remaining > 0:
                        quantity = st.number_input(
                            "Add quantity",
                            min_value=1,
                            max_value=remaining,
                            value=1,
                            step=1,
                            key=f"add_quantity_{item}_{quantity_in_cart}",
                        )
                        if st.button("Add to basket", key=f"add_item_{item}", type="primary"):
                            updated_cart = dict(cart)
                            updated_cart[item] = quantity_in_cart + int(quantity)
                            st.session_state.cart = updated_cart
                            st.rerun()
                    elif quantity_in_cart > available:
                        st.warning(
                            f"Your basket has {quantity_in_cart}, but only {available} are available now."
                        )
                    else:
                        st.success("Available quantity is already in your basket")

    with st.sidebar:
        st.markdown("## Your basket")
        cart = st.session_state.cart
        catalog = current_catalog()
        if not cart:
            st.caption("Your basket is empty. Add a few items to get started.")
        else:
            total = 0
            for item, quantity in list(cart.items()):
                entry = catalog.get(item)
                if entry is None:
                    st.warning(f"{item} is no longer available.")
                    continue
                line_total = entry["price"] * quantity
                total += line_total
                item_col, quantity_col, remove_col = st.columns([3, 1.4, 1])
                item_col.write(f"**{item}**")
                item_col.caption(f"PKR {line_total:,}")
                quantity_key = f"basket_quantity_{item}"
                quantity_col.number_input(
                    "Qty",
                    min_value=1,
                    max_value=max(entry["available"], quantity),
                    value=quantity,
                    step=1,
                    key=quantity_key,
                    on_change=update_cart_quantity,
                    args=(item, quantity_key),
                )
                if remove_col.button("×", key=f"remove_{item}", help=f"Remove {item}"):
                    st.session_state.cart = {
                        name: count for name, count in cart.items() if name != item
                    }
                    st.rerun()
            st.markdown("---")
            st.markdown(f"### Estimated total · PKR {total:,}")
            with st.form("checkout_form"):
                customer = st.text_input("Your name")
                note = st.text_area("Order note (optional)")
                submitted = st.form_submit_button(
                    "Send order request",
                    type="primary",
                )
            if submitted:
                try:
                    error = submit_cart(customer, note, cart, catalog)
                except sqlite3.Error as database_error:
                    st.error(f"Could not send your request: {database_error}")
                    return
                if error:
                    st.error(error)
                else:
                    st.session_state.cart = {}
                    st.session_state.checkout_notice = (
                        "Your request is with the shop. The owner will review it and confirm availability."
                    )
                    st.rerun()
            st.caption("Your request goes to the shop owner for confirmation. Nothing is charged online.")


def main() -> None:
    st.set_page_config(
        page_title="shopdesk | Shop",
        page_icon="🛍️",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    render_storefront()


if __name__ == "__main__":
    main()
