# Marketing Automation Platform

A Flask + SQLite marketing dashboard with lead management, email campaigns, interest-based segmentation, new-lead automation rules, unsubscribe handling, and campaign analytics.

## Requirements
- Python 3.10+
- Windows, macOS, or Linux

## Run on Windows
1. Extract the ZIP.
2. Open the project folder in VS Code or Command Prompt.
3. Double-click `run.bat`, or run:

```bash
py -m venv .venv
.venv\\Scripts\\activate
python -m pip install -r requirements.txt
python app.py
```

4. Open http://127.0.0.1:5000

## Run on macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

## Email sending (optional)
The app works in demo mode without SMTP: you can manage leads, draft campaigns, view analytics, and configure automation rules. Real email delivery requires SMTP credentials.

Set these environment variables before starting the app:
- `SMTP_HOST`
- `SMTP_PORT` (usually 587)
- `SMTP_USER`
- `SMTP_PASSWORD`
- `FROM_EMAIL`
- `SECRET_KEY` (use a long random value)

For Gmail, use an App Password if your account supports it; do not use your normal account password. Example PowerShell session:

```powershell
$env:SMTP_HOST="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USER="your-email@gmail.com"
$env:SMTP_PASSWORD="your-app-password"
$env:FROM_EMAIL="your-email@gmail.com"
$env:SECRET_KEY="a-long-random-secret"
python app.py
```

## Features
- Dashboard KPIs and charts
- Add, search, edit, and delete leads
- Create and send email campaigns to subscribed contacts or an interest segment
- Create new-lead automation rules with delayed follow-ups
- Unsubscribe endpoint and suppression from future sends
- Campaign analytics and engagement event storage
- Demo data seeded on first launch

## Notes / limitations
- The automation queue is checked when the app receives a request. For reliable background processing, use a dedicated scheduler/worker such as Celery or RQ in production.
- Open tracking needs an email template containing the tracking pixel endpoint. Open events can be blocked or cached by email clients, so open rate is approximate.
- Click tracking is represented in the analytics schema but tracked-link rewriting is not yet enabled in this starter project.
- This is an educational intermediate project, not a production bulk-mail service. Add authentication, CSRF protection, rate limits, bounce processing, verified sender domains, consent records, and a proper background worker before public deployment.
- Send campaigns only to contacts who have explicitly opted in. Follow applicable privacy and anti-spam laws.
