import csv
import hmac
import json
import os
import sqlite3
from collections import defaultdict, deque
from datetime import datetime

import streamlit as st

from agent import (
    INCOMPLETE_RESULTS,
    REQUEST_TIMED_OUT,
    STEP_LIMIT_REACHED,
    api_key_configured,
    run_agent_session,
)
from inbox_store import (
    cancel_pending_message,
    enqueue_message,
    list_completed_messages,
    list_pending_messages,
    mark_completed,
)
from storefront import render_storefront
from tools import DATA, DRAFTS, ORDERS, list_stock, update_stock

st.set_page_config(
    page_title="shopdesk | Shop operations",
    page_icon="🛍️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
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
            radial-gradient(ellipse at 92% 3%, rgba(71, 118, 230, .09), transparent 28%),
            radial-gradient(ellipse at 8% 30%, rgba(19, 184, 166, .07), transparent 24%),
            #f6f8fc;
        color: var(--ink);
        font-family: 'Segoe UI', 'Inter', sans-serif;
    }
    [data-testid="stHeader"] { background: transparent; }
    [data-testid="stSidebar"] {
        background: linear-gradient(165deg, #14233e 0%, #172b4d 58%, #1b3856 100%);
        border-right: 1px solid rgba(255,255,255,.08);
    }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
    [data-testid="stSidebar"] label,
    [data-testid="stSidebar"] p { color: #d7e2f2; }
    [data-testid="stSidebar"] [data-testid="stRadio"] label {
        padding: .5rem .65rem;
        border-radius: 10px;
    }
    h1, h2, h3, h4 { color: var(--ink); font-family: 'Segoe UI', 'Inter', sans-serif; }
    [data-testid="stMetric"] {
        background: linear-gradient(145deg, #fff, #f8faff);
        border: 1px solid var(--line);
        border-radius: 18px;
        padding: 18px 20px;
        box-shadow: 0 8px 26px rgba(27, 49, 86, .045);
    }
    [data-testid="stMetricLabel"] { color: var(--muted); font-weight: 600; }
    [data-testid="stMetricValue"] { color: var(--ink); font-family: 'Segoe UI', 'Inter', sans-serif; }
    [data-testid="stMetric"]:nth-child(1) { border-top: 3px solid var(--teal); }
    [data-testid="stMetric"]:nth-child(2) { border-top: 3px solid var(--blue); }
    [data-testid="stMetric"]:nth-child(3) { border-top: 3px solid var(--amber); }
    [data-testid="stMetric"]:nth-child(4) { border-top: 3px solid var(--pink); }
    .hero {
        padding: 27px 32px;
        margin: 4px 0 24px;
        border-radius: 22px;
        color: #fff;
        background: linear-gradient(112deg, #173454 0%, #246c82 48%, #16a995 100%);
        box-shadow: 0 16px 36px rgba(25, 102, 120, .18);
        position: relative;
        overflow: hidden;
    }
    .hero:after {
        content: '';
        position: absolute;
        width: 240px; height: 240px; right: 2%; top: -135px;
        border: 1px solid rgba(255,255,255,.22); border-radius: 50%;
        box-shadow: 0 0 0 28px rgba(255,255,255,.04), 0 0 0 58px rgba(255,255,255,.035);
    }
    .hero .eyebrow { color: #b7f2e8; font-size: .73rem; font-weight: 700; letter-spacing: .14em; }
    .hero h1 { color: #fff; margin: .35rem 0 .25rem; font-size: 2rem; }
    .hero p { color: #e1f4f4; margin: 0; max-width: 720px; }
    .section-kicker {
        color: #71819b; font-size: .72rem; font-weight: 700;
        letter-spacing: .12em; text-transform: uppercase; margin: .2rem 0 .4rem;
    }
    .sidebar-brand {
        font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 1.45rem; font-weight: 800;
        color: #fff; letter-spacing: -.04em; padding: .35rem 0 .1rem;
    }
    .sidebar-subtitle { color: #a9bad0; font-size: .82rem; margin-bottom: 1.3rem; }
    .status-card {
        border: 1px solid rgba(255,255,255,.14); background: rgba(255,255,255,.07);
        padding: 12px 14px; border-radius: 13px; font-size: .83rem;
        color: #e4edf7;
    }
    .stButton > button {
        border-radius: 11px; font-weight: 700; min-height: 2.55rem;
        border: 1px solid #dfe6f0; transition: all .16s ease;
    }
    .stButton > button[kind="primary"] {
        background: linear-gradient(100deg, #158eaa, #16ae9a);
        border: 0; color: white;
    }
    .stButton > button:hover { transform: translateY(-1px); border-color: #9dcacb; }
    [data-testid="stForm"], [data-testid="stExpander"] {
        border-color: var(--line); border-radius: 16px;
    }
    [data-testid="stDataFrame"] { border: 1px solid var(--line); border-radius: 14px; }
    div[data-testid="stAlert"] { border-radius: 13px; }
    </style>
    """,
    unsafe_allow_html=True,
)


def init_state() -> None:
    defaults = {
        "page": "Storefront",
        "owner_authenticated": False,
        "login_error": None,
        "agent_runner": None,
        "pending_approval": None,
        "approval_counter": 0,
        "run_events": [],
        "agent_result": None,
        "agent_error": None,
        "agent_notice": None,
        "inbox_notice": None,
        "stock_notice": None,
        "active_inbox_id": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def read_csv_rows(path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def read_inbox() -> list[dict[str, str]]:
    return list_pending_messages()


def read_drafts() -> list[str]:
    if not DRAFTS.exists():
        return []
    content = DRAFTS.read_text(encoding="utf-8").strip()
    return [block.strip() for block in content.split("\n\n") if block.strip()]


def read_recent_activity(limit: int = 120) -> list[str]:
    path = DATA / "run_log.txt"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as file:
        return list(deque(file, maxlen=limit))


def inventory_rows() -> list[dict[str, str | int]]:
    rows = []
    for row in list_stock():
        rows.append({
            "Item": row["item"],
            "Aliases": row["aliases"].replace("|", ", "),
            "Price (PKR)": int(row["price_pkr"]),
            "In stock": int(row["qty"]),
            "Status": "Out of stock" if int(row["qty"]) == 0 else
                      "Low stock" if int(row["qty"]) <= 3 else "Healthy",
        })
    return rows


def order_summary() -> tuple[list[dict[str, str]], int]:
    rows = read_csv_rows(ORDERS)
    total = sum(int(row.get("total_pkr") or 0) for row in rows)
    return rows, total


def page_header(title: str, subtitle: str, label: str = "SHOP OPERATIONS") -> None:
    st.markdown(
        f'<div class="hero"><div class="eyebrow">{label}</div>'
        f'<h1>{title}</h1><p>{subtitle}</p></div>',
        unsafe_allow_html=True,
    )


def advance_agent(
    start: bool = False,
    reply: tuple[str, dict] | str | None = None,
) -> None:
    runner = st.session_state.agent_runner
    try:
        event = next(runner) if start else runner.send(reply)
    except StopIteration as finished:
        st.session_state.agent_result = finished.value
        st.session_state.agent_runner = None
        st.session_state.pending_approval = None
        inbox_id = st.session_state.active_inbox_id
        if inbox_id is not None and finished.value not in INCOMPLETE_RESULTS:
            try:
                marked = mark_completed(inbox_id)
            except sqlite3.Error as error:
                st.session_state.agent_error = (
                    f"Assistant finished, but the inbox status could not be saved: {error}"
                )
            else:
                if not marked:
                    st.session_state.agent_error = (
                        "Assistant finished, but this message was no longer pending."
                    )
                else:
                    st.session_state.inbox_notice = (
                        "Processed message moved to completed history."
                    )
        st.session_state.active_inbox_id = None
    except Exception as error:
        st.session_state.agent_error = f"{type(error).__name__}: {error}"
        st.session_state.agent_runner = None
        st.session_state.pending_approval = None
        st.session_state.active_inbox_id = None
    else:
        st.session_state.approval_counter += 1
        event["approval_id"] = st.session_state.approval_counter
        st.session_state.pending_approval = event


def start_agent(task: str, inbox_id: str | None = None) -> None:
    if not api_key_configured():
        st.session_state.agent_error = (
            "Add LLM_API_KEY to your .env file before starting the assistant."
        )
        return
    st.session_state.agent_error = None
    st.session_state.agent_result = None
    st.session_state.agent_notice = None
    st.session_state.run_events = []
    st.session_state.active_inbox_id = inbox_id
    st.session_state.agent_runner = run_agent_session(
        task,
        on_log=lambda line: st.session_state.run_events.append(line),
    )
    with st.spinner("The assistant is reviewing the message…"):
        advance_agent(start=True)


def render_pending_approval() -> None:
    pending = st.session_state.pending_approval
    if not pending:
        return
    if pending.get("type") == "timeout":
        st.error("The model request timed out after automatic retries. This run is paused.")
        st.caption(
            "Retry continues this same run, preserving prior approved actions. "
            "Review Activity before stopping if earlier actions were approved."
        )
        retry_col, stop_col = st.columns(2)
        if retry_col.button("Retry model request", type="primary"):
            with st.spinner("Retrying the model request…"):
                advance_agent(reply="retry")
            st.rerun()
        if stop_col.button("Stop and keep message pending"):
            advance_agent(reply="stop")
            st.rerun()
        return
    tool = pending["tool"]
    st.warning(
        f"Owner approval required before **{tool}** can change shop data. "
        "Review or edit the arguments, then approve or reject."
    )
    with st.form(f"approval_{pending['approval_id']}"):
        edited = st.text_area(
            "Action arguments",
            value=json.dumps(pending["args"], ensure_ascii=False, indent=2),
            height=130,
            key=f"approval_args_{pending['approval_id']}",
        )
        approve_col, reject_col, stop_col = st.columns(3)
        approved = approve_col.form_submit_button("Approve & continue", type="primary")
        rejected = reject_col.form_submit_button("Reject action")
        stopped = stop_col.form_submit_button("Stop this run")
    if approved:
        try:
            args = json.loads(edited)
            if not isinstance(args, dict):
                raise ValueError("Arguments must be a JSON object.")
        except (json.JSONDecodeError, ValueError) as error:
            st.error(f"Invalid arguments: {error}")
            return
        with st.spinner("Continuing the assistant…"):
            advance_agent(reply=("yes", args))
        st.rerun()
    if rejected:
        with st.spinner("Continuing without that action…"):
            advance_agent(reply=("no", pending["args"]))
        st.rerun()
    if stopped:
        st.session_state.agent_runner.close()
        st.session_state.agent_runner = None
        st.session_state.pending_approval = None
        st.session_state.active_inbox_id = None
        st.session_state.agent_notice = "Run stopped. The pending action was not applied."
        st.rerun()


def render_agent_status() -> None:
    if st.session_state.agent_error:
        st.error(st.session_state.agent_error)
    if st.session_state.agent_notice:
        st.info(st.session_state.agent_notice)
    if st.session_state.agent_result == STEP_LIMIT_REACHED:
        st.warning("The step limit was reached. This message remains in the pending inbox.")
    elif st.session_state.agent_result == REQUEST_TIMED_OUT:
        st.warning("The model request timed out. This message remains in the pending inbox.")
    elif st.session_state.agent_result:
        st.success(f"Run complete: {st.session_state.agent_result}")
    if st.session_state.run_events:
        with st.expander("Assistant activity", expanded=bool(st.session_state.pending_approval)):
            st.code("\n".join(st.session_state.run_events[-40:]), language="text")
    render_pending_approval()


@st.fragment(run_every=5)
def render_overview() -> None:
    page_header("A calmer way to run your shop", "Orders, stock and customer replies — all in one place.")
    st.caption("Live dashboard · refreshes every 5 seconds")
    stock = inventory_rows()
    orders, revenue = order_summary()
    inbox = read_inbox()
    pending_count = len(inbox)
    low_stock = [row for row in stock if row["Status"] != "Healthy"]

    metrics = st.columns(4)
    metrics[0].metric("Revenue recorded", f"PKR {revenue:,}", "All saved orders")
    metrics[1].metric("Orders", len(orders), "Recorded to date")
    metrics[2].metric("Stock alerts", len(low_stock), "Low or out of stock")
    metrics[3].metric("Inbox queue", pending_count, "Messages to review")

    left, right = st.columns([1.25, 1])
    with left:
        st.markdown('<div class="section-kicker">Sales pulse</div>', unsafe_allow_html=True)
        st.subheader("Recent order revenue")
        by_day: dict[str, int] = defaultdict(int)
        for order in orders:
            timestamp = order.get("time", "")
            try:
                day = datetime.fromisoformat(timestamp).strftime("%b %d")
                by_day[day] += int(order.get("total_pkr") or 0)
            except ValueError:
                continue
        if by_day:
            chart_data = {
                "Day": list(by_day.keys())[-7:],
                "Revenue (PKR)": list(by_day.values())[-7:],
            }
            st.bar_chart(chart_data, x="Day", y="Revenue (PKR)", color="#13b8a6")
        else:
            st.info("Your sales chart will appear after the first order is recorded.")

    with right:
        st.markdown('<div class="section-kicker">Needs attention</div>', unsafe_allow_html=True)
        st.subheader("Stock watch")
        if low_stock:
            for row in low_stock[:5]:
                quantity = row["In stock"]
                label = "Out of stock" if quantity == 0 else f"Only {quantity} left"
                st.markdown(f"**{row['Item']}**  ·  :orange[{label}]")
        else:
            st.success("All catalogue items are well stocked.")
        st.markdown('<div class="section-kicker" style="margin-top:1.2rem">Latest orders</div>',
                    unsafe_allow_html=True)
        if orders:
            st.dataframe(
                list(reversed(orders[-5:])),
                hide_index=True,
                width="stretch",
                column_config={"total_pkr": st.column_config.NumberColumn("Total (PKR)", format="Rs %d")},
            )
        else:
            st.caption("No orders have been saved yet.")


def render_inbox() -> None:
    page_header("Customer inbox", "Review incoming messages and process them with owner-controlled actions.",
                "CUSTOMER CARE")
    if st.button("Refresh inbox"):
        st.rerun()
    if st.session_state.inbox_notice:
        st.success(st.session_state.inbox_notice)
        st.session_state.inbox_notice = None
    active = st.session_state.agent_runner is not None
    if active:
        st.info("An assistant run is paused for review. Resolve the approval below before starting another.")
    pending_tab, history_tab = st.tabs(["Pending", "Completed history"])
    with pending_tab:
        messages = read_inbox()
        if not messages:
            st.info("No pending messages. New customer requests will appear here.")
        for message in messages:
            message_id = message["id"]
            with st.container(border=True):
                st.markdown(f"### {message['customer']}")
                st.caption(f"Received {message['created_at']}")
                st.write(message["message"])
                process_col, cancel_col = st.columns([1, 1])
                process = process_col.button(
                    "Process message",
                    key=f"process_{message_id}",
                    type="primary",
                    disabled=active,
                )
                cancel = cancel_col.button(
                    "Cancel",
                    key=f"cancel_{message_id}",
                    disabled=active,
                    help="Permanently remove this pending request.",
                )
                if process:
                    task = f"Customer: {message['customer']}\nMessage: {message['message']}"
                    start_agent(task, inbox_id=message_id)
                    st.rerun()
                if cancel:
                    try:
                        cancelled = cancel_pending_message(message_id)
                    except sqlite3.Error as error:
                        st.error(f"Could not cancel this message: {error}")
                    else:
                        if cancelled:
                            st.session_state.inbox_notice = (
                                "Pending message cancelled and removed."
                            )
                        else:
                            st.session_state.agent_error = (
                                "This message is no longer pending."
                            )
                        st.rerun()

    with history_tab:
        completed = list_completed_messages()
        if not completed:
            st.info("Completed messages will be kept here for reference.")
        for message in reversed(completed):
            with st.container(border=True):
                st.markdown(f"### {message['customer']}")
                st.caption(f"Completed {message['completed_at']}")
                st.write(message["message"])

    st.divider()
    st.subheader("Add a message to the inbox")
    with st.form("compose_message", clear_on_submit=True):
        customer = st.text_input("Customer name", placeholder="e.g. Ayesha")
        message = st.text_area("Customer message", placeholder="Paste or type the message here…")
        submit = st.form_submit_button("Add to pending inbox", type="primary", disabled=active)
    if submit:
        if not customer.strip() or not message.strip():
            st.error("Enter both a customer name and message.")
        else:
            try:
                enqueue_message(customer, message)
            except sqlite3.Error as error:
                st.error(f"Could not add the message to the inbox: {error}")
            else:
                st.session_state.inbox_notice = "Message added to the pending inbox."
                st.rerun()
    render_agent_status()


def render_inventory() -> None:
    page_header("Inventory", "Keep your catalogue accurate and your shelves ready.", "STOCK CONTROL")
    if st.session_state.stock_notice:
        st.success(st.session_state.stock_notice)
        st.session_state.stock_notice = None
    rows = inventory_rows()
    total_units = sum(int(row["In stock"]) for row in rows)
    value = sum(int(row["In stock"]) * int(row["Price (PKR)"]) for row in rows)
    metrics = st.columns(3)
    metrics[0].metric("Catalogue items", len(rows))
    metrics[1].metric("Units on hand", f"{total_units:,}")
    metrics[2].metric("Stock value", f"PKR {value:,}")

    st.subheader("Current catalogue")
    search = st.text_input("Search catalogue", placeholder="Find an item or alias…")
    visible_rows = [
        row for row in rows
        if search.casefold() in f"{row['Item']} {row['Aliases']}".casefold()
    ]
    st.dataframe(
        visible_rows,
        hide_index=True,
        width="stretch",
        column_config={
            "Price (PKR)": st.column_config.NumberColumn(format="Rs %d"),
            "In stock": st.column_config.NumberColumn(),
        },
    )

    st.divider()
    st.subheader("Adjust stock")
    st.caption("Submitting this form immediately updates stock.csv.")
    with st.form("stock_adjustment"):
        item_names = [str(row["Item"]) for row in rows]
        item = st.selectbox("Item", item_names)
        action_col, quantity_col = st.columns(2)
        action = action_col.selectbox("Adjustment", ["Restock", "Record a sale"])
        quantity = quantity_col.number_input("Quantity", min_value=1, step=1, value=1)
        submitted = st.form_submit_button("Update stock", type="primary")
    if submitted:
        change = int(quantity) if action == "Restock" else -int(quantity)
        result = update_stock(item, change)
        if "error" in result:
            st.error(result["error"])
        else:
            st.session_state.stock_notice = f"{item}: stock is now {result['new_qty']}."
            st.rerun()


def render_orders() -> None:
    page_header("Orders & replies", "Review saved orders and find reply drafts ready for the owner.", "FULFILMENT")
    orders, total = order_summary()
    tabs = st.tabs(["Orders", "Reply drafts"])
    with tabs[0]:
        st.markdown(f"**{len(orders)} orders** · **PKR {total:,}** recorded")
        if orders:
            st.dataframe(
                list(reversed(orders)),
                hide_index=True,
                width="stretch",
                column_config={"total_pkr": st.column_config.NumberColumn("Total (PKR)", format="Rs %d")},
            )
            st.download_button(
                "Download orders CSV",
                data=ORDERS.read_bytes(),
                file_name="orders.csv",
                mime="text/csv",
            )
        else:
            st.info("Orders will appear here after they are confirmed.")
    with tabs[1]:
        drafts = read_drafts()
        if not drafts:
            st.info("No reply drafts yet.")
        else:
            for index, draft in enumerate(reversed(drafts), start=1):
                first_line = draft.splitlines()[0] if draft.splitlines() else f"Draft {index}"
                with st.expander(first_line, expanded=index == 1):
                    st.text(draft)


def render_activity() -> None:
    page_header("Activity", "A transparent audit trail of assistant decisions and tool results.", "RUN HISTORY")
    if st.button("Clear activity"):
        (DATA / "run_log.txt").write_text("", encoding="utf-8")
        st.success("Activity history cleared.")
    activity = read_recent_activity()
    if activity:
        st.caption(f"Showing the latest {len(activity)} log lines from run_log.txt")
        st.code("".join(activity), language="text")
    else:
        st.info("There is no run activity yet.")
    render_agent_status()


def main() -> None:
    init_state()
    with st.sidebar:
        st.markdown('<div class="sidebar-brand">✳ shopdesk</div>', unsafe_allow_html=True)
        if st.session_state.owner_authenticated:
            st.markdown('<div class="sidebar-subtitle">Staff workspace</div>',
                        unsafe_allow_html=True)
            if st.button("Sign out"):
                st.session_state.owner_authenticated = False
                st.session_state.page = "Storefront"
                st.session_state.login_error = None
                st.rerun()
            page = st.radio(
                "Workspace",
                ["Storefront", "Overview", "Inbox", "Inventory", "Orders & drafts", "Activity"],
                label_visibility="collapsed",
                key="page",
            )
            st.markdown("---")
            status = "● Assistant ready" if api_key_configured() else "○ Add an API key to enable AI"
            st.markdown(f'<div class="status-card">{status}</div>', unsafe_allow_html=True)
            st.caption("Customer replies are drafted only — never sent automatically.")
        else:
            page = "Storefront"
            st.markdown('<div class="sidebar-subtitle">Customer storefront</div>',
                        unsafe_allow_html=True)
            with st.expander("Owner sign in"):
                if not os.getenv("STAFF_PASSWORD"):
                    st.warning("Set STAFF_PASSWORD in .env to enable staff access.")
                with st.form("owner_login"):
                    password = st.text_input("Staff password", type="password")
                    submitted = st.form_submit_button("Sign in", type="primary")
                if submitted:
                    staff_password = os.getenv("STAFF_PASSWORD")
                    if staff_password and hmac.compare_digest(password, staff_password):
                        st.session_state.owner_authenticated = True
                        st.session_state.login_error = None
                        st.rerun()
                    st.session_state.login_error = "Incorrect password or staff access is not configured."
                    st.rerun()
                if st.session_state.login_error:
                    st.error(st.session_state.login_error)

    if page == "Storefront" or not st.session_state.owner_authenticated:
        render_storefront()
    elif page == "Overview":
        render_overview()
    elif page == "Inbox":
        render_inbox()
    elif page == "Inventory":
        render_inventory()
    elif page == "Orders & drafts":
        render_orders()
    else:
        render_activity()
    if st.session_state.pending_approval and page not in {"Inbox", "Activity"}:
        render_agent_status()


if __name__ == "__main__":
    main()
