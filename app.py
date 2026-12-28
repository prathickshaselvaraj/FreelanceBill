import os
import re
import queue
import threading
import streamlit as st
import freelancebill as fb

st.set_page_config(page_title="FreelanceBill", page_icon="🧾", layout="wide")

for key, default in {"thread": None, "logs": [], "pending": None, "final": None}.items():
    if key not in st.session_state:
        st.session_state[key] = default


# ---------- Agent plumbing ----------
def is_running():
    t = st.session_state.thread
    return t is not None and t.is_alive()


def worker(task):
    try:
        out = fb.run_agent(task)
    except Exception as e:
        out = f"Error: {e}"
    fb.DONE.put(out)


def pull_updates():
    while True:
        try:
            st.session_state.logs.append(fb.EVENTS.get_nowait())
        except queue.Empty:
            break
    if st.session_state.pending is None:
        try:
            st.session_state.pending = fb.REQUESTS.get_nowait()
        except queue.Empty:
            pass
    try:
        st.session_state.final = fb.DONE.get_nowait()
    except queue.Empty:
        pass


def answer(text):
    fb.REPLIES.put(text)
    st.session_state.pending = None


def send_fix(key, prefix):
    text = st.session_state.get(key, "").strip()
    if text:
        answer(prefix + text)


def start_run():
    if not os.path.exists(os.path.join(fb.BASE, "rates.csv")):
        fb.make_samples()
    with open(fb.safe_path("profile.txt"), encoding="utf-8") as f:
        profile = f.read()

    task = (f"Run billing for all clients in rates.csv and check overdue payments.\n\n"
            f"Freelancer details:\n{profile}\nToday's date: {fb.TODAY}")

    fb.STATE["totals_approved"] = False
    fb.STATE["drafts"] = {}
    st.session_state.logs = []
    st.session_state.final = None
    st.session_state.pending = None

    t = threading.Thread(target=worker, args=(task,), daemon=True)
    t.start()
    st.session_state.thread = t


# ---------- Display helpers ----------
TOTAL_RE = re.compile(
    r"^\d+\.\s*(?P<client>.+?):\s*(?P<hours>[\d.]+) hours @ \$(?P<rate>[\d.]+)/hr = "
    r"\$(?P<total>[\d,.]+)\s*\|\s*Anomaly:\s*(?P<anomaly>.*)$"
)
OVERDUE_RE = re.compile(
    r"^-\s*(?P<id>\S+)\s*\|\s*(?P<client>.+?)\s*\|\s*\$?(?P<amount>[\d,.]+)\s*\|\s*issued\s*(?P<date>\S+)"
)


def split_summary(text):
    """Split the agent's totals text into the totals part and the overdue part."""
    marker = "Overdue Payments"
    if marker in text:
        head, tail = text.split(marker, 1)
        return head, marker + tail
    return text, ""


def render_totals(text):
    rows = []
    for line in text.splitlines():
        m = TOTAL_RE.match(line.strip())
        if m:
            anomaly = m["anomaly"].strip()
            rows.append({
                "Client": m["client"],
                "Hours": float(m["hours"]),
                "Rate": f"${m['rate']}",
                "Total": f"${m['total']}",
                "Anomaly": "" if anomaly.lower() == "none" else anomaly,
            })
    if rows:
        st.dataframe(rows, use_container_width=True, hide_index=True)
    else:
        st.text(text.strip())


def render_overdue(text):
    rows = []
    for line in text.splitlines():
        m = OVERDUE_RE.match(line.strip())
        if m:
            rows.append({
                "Invoice": m["id"],
                "Client": m["client"],
                "Amount": f"${m['amount']}",
                "Issued": m["date"],
            })
    if rows:
        st.dataframe(rows, use_container_width=True, hide_index=True)
    elif text.strip():
        st.text(text.strip())


def render_approval(p):
    pid = p["id"]
    if p["kind"] == "totals":
        head, tail = split_summary(p["text"])
        st.subheader("Review totals")
        st.caption("Check the amounts. Approve to create invoices, or request a correction.")
        render_totals(head.replace("Client Totals & Anomaly Check:", "").strip())
        if tail:
            st.markdown("#### Overdue payments (older than 30 days)")
            render_overdue(tail.split(":", 1)[1] if ":" in tail else tail)

        b1, b2 = st.columns([1, 3])
        b1.button("Approve totals", type="primary", key=f"ok_{pid}",
                  on_click=answer, args=("yes",), use_container_width=True)
        prefix = ""
    else:
        name, _, body = p["text"].partition("\n\n")
        st.subheader("Review draft")
        st.caption(name)
        st.text_area("Draft", body, height=350, disabled=True, key=f"view_{pid}")

        b1, b2 = st.columns(2)
        b1.button("Save", type="primary", key=f"ok_{pid}",
                  on_click=answer, args=("yes",), use_container_width=True)
        b2.button("Skip", key=f"skip_{pid}",
                  on_click=answer, args=("skip",), use_container_width=True)
        prefix = "edit: "

    st.text_input("Correction or edit request", key=f"fix_{pid}",
                  placeholder="e.g. Change the rate to $60/hr")
    st.button("Send correction", key=f"send_{pid}",
              on_click=send_fix, args=(f"fix_{pid}", prefix))


# ---------- Live panel ----------
@st.fragment(run_every=1)
def live_panel():
    pull_updates()

    if st.session_state.pending:
        st.info("⏸ Waiting for your approval")
        with st.container(border=True):
            render_approval(st.session_state.pending)
    elif is_running():
        st.info("⏳ Working...")
    elif st.session_state.final:
        st.success("✅ Run finished")
    else:
        st.caption("Click **Run billing** to start.")

    if st.session_state.final:
        with st.container(border=True):
            st.subheader("Summary")
            st.markdown(st.session_state.final)

    if st.session_state.logs:
        with st.expander("Activity log"):
            st.code("\n".join(st.session_state.logs[-200:]), language=None)


@st.fragment(run_every=2)
def saved_docs_panel():
    files = []
    for folder in ("invoices", "reminders"):
        d = os.path.join(fb.BASE, folder)
        if os.path.isdir(d):
            files += [f"{folder}/{f}" for f in sorted(os.listdir(d))]
    if files:
        choice = st.selectbox("Choose a document", files)
        st.text_area("Content", fb.read_file(choice), height=300, disabled=True,
                     key=f"doc_{choice}")
    else:
        st.info("No saved documents yet.")


# ---------- Layout ----------
st.title("🧾 FreelanceBill")

left, right = st.columns([1, 2], gap="large")

with left:
    st.subheader("Run")
    if st.button("▶ Run billing", type="primary",
                 disabled=is_running(), use_container_width=True):
        start_run()
        st.rerun()

    st.subheader("Saved documents")
    saved_docs_panel()

    with st.expander("Profile and rates"):
        if os.path.exists(fb.safe_path("profile.txt")):
            st.text(fb.read_file("profile.txt"))
        if os.path.exists(fb.safe_path("rates.csv")):
            st.text(fb.read_file("rates.csv"))

with right:
    live_panel()