# FreelanceBill

An AI billing assistant for freelancers. It reads your time logs and rates, calculates totals, flags unusual hours, drafts client invoices and payment reminders, and asks you to approve each step before anything is saved.

## Features

- Calculates hours × rate for each client
- Flags days with unusually long shifts
- Finds invoices unpaid for more than 30 days
- Drafts invoices and polite payment reminders
- Requires your approval for totals and every document
- Simple Streamlit web interface

## Requirements

- Python 3.12 or newer
- A Google Gemini API key ([get one here](https://aistudio.google.com/apikey))

## Setup

1. Clone the repo and enter the folder:
   ```powershell
   git clone https://github.com/YOUR_USERNAME/FreelanceBill.git
   cd FreelanceBill
   ```

2. Create and activate a virtual environment:
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```

3. Install the dependencies:
   ```powershell
   python -m pip install streamlit google-genai
   ```

## Running the app

Set your API key in the same terminal, then start the app:

```powershell
$env:GEMINI_API_KEY="your_key_here"
python -m streamlit run app.py
```

Open http://localhost:8501 in your browser. Keep the terminal open while you use the app.

## Usage

1. Click **Run billing**.
2. Review the totals table and overdue payments. Click **Approve totals**, or send a correction.
3. For each document, review the draft and click **Save** or **Skip**. You can also request an edit.
4. Saved documents appear in the **Saved documents** panel.

## Your data

Your data lives in `invoice_workspace/`:

| File or folder | Contents |
|---|---|
| `profile.txt` | Your name, business, payment terms, and bank details |
| `rates.csv` | Hourly rate per client |
| `payments.csv` | Invoice history and payment status |
| `timelogs/` | One CSV per client with daily hours |
| `drafts/` | Drafts awaiting approval |
| `invoices/` | Approved invoices |
| `reminders/` | Approved payment reminders |

Sample data is created automatically on the first run if `rates.csv` is missing.

### Formats

`rates.csv`:
```csv
client,rate
ClientA,50
ClientB,60
```

`payments.csv`:
```csv
invoice_id,client,amount,issue_date,paid
INV-0901,ClientA,500,2026-10-01,yes
INV-1002,ClientB,300,2026-10-15,no
```

`timelogs/ClientA.csv`:
```csv
date,project,hours,description
2026-11-02,Website,4,Homepage layout
```

The file name must match the client name in `rates.csv`. Dates use `YYYY-MM-DD`.

## Privacy

This repo does not include your personal data. `.gitignore` excludes `profile.txt`, all CSVs, timelogs, drafts, invoices, and reminders. Keep it that way before pushing to GitHub.

Never commit your API key. Keep it in the `GEMINI_API_KEY` environment variable.

## Project structure

```
FreelanceBill/
├── app.py              # Streamlit interface
├── freelancebill.py    # Agent logic, tools, and approval gates
├── common.py           # Gemini client and request helper
├── .gitignore
└── invoice_workspace/  # Your data (not committed)
```

## How it works

The AI agent reads your data and calls tools for the math and file access. Approval gates are enforced in code, not left to the model:

- The agent cannot write drafts until you approve the totals.
- The agent cannot save a document until you approve it.

## Troubleshooting

- **`ModuleNotFoundError`**: Activate the venv and install with `python -m pip install ...`.
- **App stops immediately**: Check that `GEMINI_API_KEY` is set in the same terminal.
- **429 errors**: The free Gemini tier has rate limits. The agent waits and retries automatically.

## License

Add a license before sharing publicly.