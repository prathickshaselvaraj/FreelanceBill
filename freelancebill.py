import os
import csv
import json
import queue
import uuid
from datetime import date, datetime, timedelta
from google.genai import types
from common import generate

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "invoice_workspace")
MAX_HOURS_PER_DAY = 10
TODAY = date.today()

# Session state. Gates live here, in code, not in the model's head.
STATE = {"totals_approved": False, "drafts": {}}

STATE = {"totals_approved": False, "drafts": {}}

# UI communication. The agent runs in a background thread.
REQUESTS = queue.Queue()  # agent -> UI: "I need approval"
REPLIES = queue.Queue()   # UI -> agent: the human's answer
EVENTS = queue.Queue()    # agent -> UI: log lines
DONE = queue.Queue()      # agent -> UI: final summary

def log(msg):
    EVENTS.put(str(msg))

def ask_human(kind, text):
    REQUESTS.put({"id": uuid.uuid4().hex, "kind": kind, "text": text})
    return REPLIES.get()  # blocks until the UI answers

SAMPLE_FILES = {
    "rates.csv": "client,rate\nClientA,50\nClientB,60\n",
    "payments.csv": (
        "invoice_id,client,amount,issue_date,paid\n"
        "INV-0901,ClientA,500,2026-10-01,yes\n"
        "INV-1002,ClientB,300,2026-10-15,no\n"
        "INV-1103,ClientA,400,2026-12-10,no\n"
    ),
    "profile.txt": "Name: Your Name\nBusiness: Demo Design Studio\nPayment terms: Net 30\n",
    "timelogs/clientA.csv": (
        "date,project,hours,description\n"
        "2026-11-02,Website,4,Homepage layout\n"
        "2026-11-03,Website,6,Contact form\n"
        "2026-11-05,Website,3,Bug fixes\n"
    ),
    "timelogs/clientB.csv": (
        "date,project,hours,description\n"
        "2026-11-04,Brand,5,Logo concepts\n"
        "2026-11-06,Brand,12,Brand guide (long day)\n"
    ),
}

def make_samples():
    for rel, text in SAMPLE_FILES.items():
        path = os.path.join(BASE, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    for folder in ("drafts", "invoices", "reminders"):
        os.makedirs(os.path.join(BASE, folder), exist_ok=True)
    print("Sample data created in:", BASE)

# ---------- Safe file access ----------
def safe_path(rel):
    path = os.path.abspath(os.path.join(BASE, rel))
    if not path.startswith(BASE + os.sep):
        raise ValueError("Path must stay inside invoice_workspace.")
    return path

def write_text(rel, text):
    path = safe_path(rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

# ---------- Read-only tools ----------
def list_files(folder):
    return "\n".join(sorted(os.listdir(safe_path(folder))))

def read_file(filename):
    with open(safe_path(filename), encoding="utf-8") as f:
        return f.read()

def calculate(a, b, operation):
    ops = {"add": a + b, "subtract": a - b, "multiply": a * b,
           "divide": a / b if b else None}
    if ops.get(operation) is None:
        return "Error: bad operation or divide by zero"
    return str(ops[operation])

def flag_anomaly(filename):
    per_day = {}
    with open(safe_path(filename), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            per_day[row["date"]] = per_day.get(row["date"], 0) + float(row["hours"])
    flags = [f"{d}: {h} hours (over {MAX_HOURS_PER_DAY})"
             for d, h in per_day.items() if h > MAX_HOURS_PER_DAY]
    return "\n".join(flags) or "No anomalies."

def total_hours(filename):
    total = 0.0
    with open(safe_path(filename), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            total += float(row["hours"])
    return str(total)

def get_overdue_payments(days):
    cutoff = TODAY - timedelta(days=int(days))
    lines = []
    with open(safe_path("payments.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            issued = datetime.strptime(row["issue_date"], "%Y-%m-%d").date()
            if row["paid"].strip().lower() == "no" and issued < cutoff:
                lines.append(f"{row['invoice_id']} | {row['client']} | "
                             f"{row['amount']} | issued {row['issue_date']}")
    return "\n".join(lines) or "No overdue invoices."

# ---------- Gated tools (human approval enforced in code) ----------
def approve_totals(summary):
    ans = ask_human("totals", summary).strip()
    if ans.lower() in ("yes", "y"):
        STATE["totals_approved"] = True
        return "Totals approved by freelancer. You may now write drafts."
    return f"Totals NOT approved. Human said: {ans}. Recalculate and call approve_totals again."

def write_draft(name, content):
    if not STATE["totals_approved"]:
        return "Error: totals not approved yet. Call approve_totals first."
    STATE["drafts"][name] = content
    write_text(f"drafts/{name}.txt", content)
    return f"Draft '{name}' written. Next, call save_final('{name}') for human review."

def save_final(name):
    if name not in STATE["drafts"]:
        return f"Error: no draft named '{name}'. Call write_draft first."
    ans = ask_human("draft", f"{name}\n\n{STATE['drafts'][name]}").strip()
    if ans.lower().startswith("edit"):
        return f"Human requested change: {ans}. Rewrite with write_draft, then call save_final again."
    if ans.lower() in ("yes", "y"):
        folder = "invoices" if name.startswith("invoice_") else "reminders"
        write_text(f"{folder}/{name}.txt", STATE["drafts"][name])
        return f"Saved to {folder}/{name}.txt"
    return f"Skipped '{name}' by human."

TOOL_FUNCS = {
    "list_files": list_files,
    "read_file": read_file,
    "calculate": calculate,
    "flag_anomaly": flag_anomaly,
    "total_hours": total_hours,
    "get_overdue_payments": get_overdue_payments,
    "approve_totals": approve_totals,
    "write_draft": write_draft,
    "save_final": save_final,
}

def decl(name, desc, props, required):
    return types.FunctionDeclaration(
        name=name, description=desc,
        parameters=types.Schema(
            type="OBJECT",
            properties={k: types.Schema(type=t, description=d) for k, (t, d) in props.items()},
            required=required,
        ),
    )

TOOLS = [types.Tool(function_declarations=[
    decl("list_files", "List files in a folder inside invoice_workspace.",
         {"folder": ("STRING", "e.g. timelogs")}, ["folder"]),
    decl("read_file", "Read a file in invoice_workspace.",
         {"filename": ("STRING", "e.g. rates.csv or timelogs/clientA.csv")}, ["filename"]),
    decl("calculate", "Exact arithmetic. Always use this for math.",
         {"a": ("NUMBER", "first number"), "b": ("NUMBER", "second number"),
          "operation": ("STRING", "add, subtract, multiply, or divide")},
         ["a", "b", "operation"]),
    decl("total_hours", "Sum all hours in a time log file. Use this instead of adding by hand.",
         {"filename": ("STRING", "time log path")}, ["filename"]),
    decl("get_overdue_payments", "List unpaid invoices older than a number of days.",
         {"days": ("NUMBER", "days before today, usually 30")}, ["days"]),
    decl("approve_totals", "Ask the freelancer to approve the totals. Required before any draft.",
         {"summary": ("STRING", "the totals table and anomalies")}, ["summary"]),
    decl("write_draft", "Save a draft invoice or reminder for review. Names start with invoice_ or reminder_.",
         {"name": ("STRING", "e.g. invoice_ClientA or reminder_INV-1002"),
          "content": ("STRING", "full text of the document")}, ["name", "content"]),
    decl("save_final", "Ask the freelancer to approve a draft. Saves it only if they say yes.",
         {"name": ("STRING", "same name used in write_draft")}, ["name"]),
])]

SYSTEM = (
    "You are a billing agent. Work in this order:\n"
    "1. Read rates.csv, list timelogs, flag_anomaly each log, and total_hours on each log. "
    "Then calculate hours x rate once per client with the calculate tool. "
    "Do not read the log files line by line.\n"
    "2. Call approve_totals with the table and anomalies. If not approved, fix and retry.\n"
    "3. For each client, write_draft an invoice named invoice_<client>, then save_final it.\n"
    "4. Call get_overdue_payments with days=30. For each overdue invoice, write_draft a short "
    "polite reminder named reminder_<invoice_id>, then save_final it.\n"
    "Invoices must not mention anomalies or internal notes. Use the freelancer details given. "
    "Use calculate for all math. When everything is handled, reply with a short summary and no tool call."
)

def run_agent(task, max_steps=30):
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM,
        tools=TOOLS,
        max_output_tokens=2048,
        thinking_config=types.ThinkingConfig(thinking_budget=0),
    )
    contents = [types.Content(role="user", parts=[types.Part(text=task)])]
    last_keys = None
    for step in range(1, max_steps + 1):
        response = generate(contents, config)
        content = response.candidates[0].content
        contents.append(content)

        calls = [p.function_call for p in content.parts if p.function_call]
        if not calls:
            return response.text

        keys = [(c.name, json.dumps(dict(c.args), sort_keys=True)) for c in calls]
        if keys == last_keys:
            return "Stopped: repeated the same tool call."
        last_keys = keys

        results = []
        for call in calls:
            args = dict(call.args)
            log(f"[step {step}] {call.name} {args}")
            try:
                out = TOOL_FUNCS[call.name](**args)
            except Exception as e:
                out = f"Error: {e}"
            log(f"  -> {str(out)[:150]}")
            results.append(types.Part.from_function_response(
                name=call.name, response={"result": str(out)}))
        contents.append(types.Content(role="user", parts=results))
    return "Stopped: max steps reached."

