import os
import sqlite3
import smtplib
import secrets
from datetime import datetime, timedelta
from email.message import EmailMessage
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, abort, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "instance", "marketing.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-development-secret")
app.config["DATABASE"] = DB_PATH


def db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            company TEXT DEFAULT '',
            interest TEXT DEFAULT 'General',
            status TEXT DEFAULT 'New',
            subscribed INTEGER DEFAULT 1,
            unsubscribe_token TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS campaigns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            subject TEXT NOT NULL,
            body TEXT NOT NULL,
            segment TEXT DEFAULT 'All subscribed',
            status TEXT DEFAULT 'Draft',
            sent_count INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            sent_at TEXT
        );
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER,
            lead_id INTEGER,
            event_type TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(campaign_id) REFERENCES campaigns(id),
            FOREIGN KEY(lead_id) REFERENCES leads(id)
        );
        CREATE TABLE IF NOT EXISTS automations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            trigger_type TEXT NOT NULL,
            subject TEXT NOT NULL,
            body TEXT NOT NULL,
            delay_minutes INTEGER DEFAULT 0,
            active INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS automation_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            automation_id INTEGER NOT NULL,
            lead_id INTEGER NOT NULL,
            due_at TEXT NOT NULL,
            sent_at TEXT,
            status TEXT DEFAULT 'Queued',
            UNIQUE(automation_id, lead_id),
            FOREIGN KEY(automation_id) REFERENCES automations(id),
            FOREIGN KEY(lead_id) REFERENCES leads(id)
        );
        """)
        count = con.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        if count == 0:
            demo = [
                ("Aarav Kumar", "aarav@example.com", "Northstar Labs", "Technology", "Customer"),
                ("Maya Sharma", "maya@example.com", "BrightPath", "Education", "New"),
                ("Ishaan Patel", "ishaan@example.com", "PixelWorks", "Design", "Qualified"),
                ("Ananya Rao", "ananya@example.com", "GreenLeaf", "Technology", "New"),
                ("Kabir Singh", "kabir@example.com", "Orbit Media", "Marketing", "Customer"),
            ]
            for name, email, company, interest, status in demo:
                con.execute("""INSERT INTO leads
                    (name,email,company,interest,status,unsubscribe_token,created_at)
                    VALUES (?,?,?,?,?,?,?)""",
                    (name,email,company,interest,status,secrets.token_urlsafe(24),now()))
            con.execute("""INSERT INTO campaigns
                (name,subject,body,segment,status,sent_count,created_at,sent_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                ("Welcome series", "Welcome to our community",
                 "Thanks for joining us. We are glad you are here!",
                 "All subscribed", "Sent", 5, now(), now()))
            campaign_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            for lead in con.execute("SELECT id FROM leads"):
                con.execute("INSERT INTO events(campaign_id,lead_id,event_type,created_at) VALUES (?,?,?,?)",
                            (campaign_id, lead["id"], "sent", now()))
            con.execute("INSERT INTO events(campaign_id,lead_id,event_type,created_at) VALUES (?,?,?,?)",
                        (campaign_id, 1, "open", now()))
            con.execute("INSERT INTO events(campaign_id,lead_id,event_type,created_at) VALUES (?,?,?,?)",
                        (campaign_id, 1, "click", now()))


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def selected_leads(con, segment):
    if segment and segment != "All subscribed":
        return con.execute(
            "SELECT * FROM leads WHERE subscribed=1 AND interest=? ORDER BY id DESC",
            (segment,)
        ).fetchall()
    return con.execute("SELECT * FROM leads WHERE subscribed=1 ORDER BY id DESC").fetchall()


def send_email(to_address, subject, body, unsubscribe_url=None):
    host = os.environ.get("SMTP_HOST")
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    port = int(os.environ.get("SMTP_PORT", "587"))
    sender = os.environ.get("FROM_EMAIL", user or "")
    if not all([host, user, password, sender]):
        return False, "SMTP is not configured. Add SMTP settings to your environment."
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_address
    footer = ""
    if unsubscribe_url:
        footer = f"\n\nTo unsubscribe, visit: {unsubscribe_url}"
    msg.set_content(body + footer)
    try:
        with smtplib.SMTP(host, port, timeout=20) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)
        return True, "Sent"
    except Exception as exc:
        app.logger.exception("Email delivery failed")
        return False, str(exc)


def queue_automation_for_new_lead(lead_id):
    with db() as con:
        automations = con.execute(
            "SELECT * FROM automations WHERE active=1 AND trigger_type='New lead'"
        ).fetchall()
        for automation in automations:
            due = datetime.now() + timedelta(minutes=automation["delay_minutes"])
            con.execute("""INSERT OR IGNORE INTO automation_queue
                (automation_id,lead_id,due_at,status) VALUES (?,?,?,'Queued')""",
                (automation["id"], lead_id, due.strftime("%Y-%m-%d %H:%M:%S")))


def process_automation_queue():
    with db() as con:
        jobs = con.execute("""
            SELECT q.*, a.subject, a.body, l.email, l.unsubscribe_token, l.subscribed
            FROM automation_queue q
            JOIN automations a ON a.id=q.automation_id
            JOIN leads l ON l.id=q.lead_id
            WHERE q.status='Queued' AND q.due_at<=?
        """, (now(),)).fetchall()
        for job in jobs:
            if not job["subscribed"]:
                con.execute("UPDATE automation_queue SET status='Skipped' WHERE id=?", (job["id"],))
                continue
            link = url_for("unsubscribe", token=job["unsubscribe_token"], _external=True)
            ok, message = send_email(job["email"], job["subject"], job["body"], link)
            if ok:
                con.execute("UPDATE automation_queue SET status='Sent',sent_at=? WHERE id=?", (now(),job["id"]))
            else:
                con.execute("UPDATE automation_queue SET status='Failed' WHERE id=?", (job["id"],))


@app.before_request
def run_due_automations():
    # Lightweight scheduler: checks queued tasks on incoming requests.
    # For production, use Celery/RQ or a dedicated scheduler.
    try:
        process_automation_queue()
    except Exception:
        app.logger.exception("Automation queue processing error")


@app.route("/")
def dashboard():
    with db() as con:
        total = con.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        subscribed = con.execute("SELECT COUNT(*) FROM leads WHERE subscribed=1").fetchone()[0]
        campaigns = con.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        sent = con.execute("SELECT COUNT(*) FROM events WHERE event_type='sent'").fetchone()[0]
        opens = con.execute("SELECT COUNT(*) FROM events WHERE event_type='open'").fetchone()[0]
        clicks = con.execute("SELECT COUNT(*) FROM events WHERE event_type='click'").fetchone()[0]
        recent = con.execute("SELECT * FROM campaigns ORDER BY id DESC LIMIT 5").fetchall()
        interest_rows = con.execute(
            "SELECT interest, COUNT(*) AS total FROM leads GROUP BY interest ORDER BY total DESC"
        ).fetchall()
        days = []
        for offset in range(6, -1, -1):
            day = (datetime.now() - timedelta(days=offset)).strftime("%Y-%m-%d")
            count = con.execute("SELECT COUNT(*) FROM leads WHERE substr(created_at,1,10)=?", (day,)).fetchone()[0]
            days.append({"day": datetime.strptime(day,"%Y-%m-%d").strftime("%a"), "count": count})
    return render_template("dashboard.html", total=total, subscribed=subscribed,
        campaigns=campaigns, sent=sent, opens=opens, clicks=clicks,
        open_rate=round(opens/sent*100,1) if sent else 0,
        click_rate=round(clicks/sent*100,1) if sent else 0,
        recent=recent, interest_rows=interest_rows, days=days)


@app.route("/leads", methods=["GET", "POST"])
def leads():
    if request.method == "POST":
        name = request.form.get("name","").strip()
        email = request.form.get("email","").strip().lower()
        if not name or not email or "@" not in email:
            flash("Enter a valid name and email address.", "error")
            return redirect(url_for("leads"))
        try:
            with db() as con:
                cur = con.execute("""INSERT INTO leads
                    (name,email,company,interest,status,subscribed,unsubscribe_token,created_at)
                    VALUES (?,?,?,?,?,1,?,?)""",
                    (name,email,request.form.get("company","").strip(),
                     request.form.get("interest","General"),request.form.get("status","New"),
                     secrets.token_urlsafe(24),now()))
                lead_id = cur.lastrowid
            queue_automation_for_new_lead(lead_id)
            flash("Lead added successfully.", "success")
        except sqlite3.IntegrityError:
            flash("That email address already exists.", "error")
        return redirect(url_for("leads"))
    search = request.args.get("q","").strip()
    with db() as con:
        if search:
            rows = con.execute("""SELECT * FROM leads WHERE name LIKE ? OR email LIKE ? OR company LIKE ?
                ORDER BY id DESC""", (f"%{search}%",f"%{search}%",f"%{search}%")).fetchall()
        else:
            rows = con.execute("SELECT * FROM leads ORDER BY id DESC").fetchall()
    return render_template("leads.html", leads=rows, search=search)


@app.route("/leads/<int:lead_id>/update", methods=["POST"])
def update_lead(lead_id):
    with db() as con:
        con.execute("""UPDATE leads SET name=?, company=?, interest=?, status=? WHERE id=?""",
            (request.form.get("name","").strip(), request.form.get("company","").strip(),
             request.form.get("interest","General"), request.form.get("status","New"), lead_id))
    flash("Lead updated.", "success")
    return redirect(url_for("leads"))


@app.route("/leads/<int:lead_id>/delete", methods=["POST"])
def delete_lead(lead_id):
    with db() as con:
        con.execute("DELETE FROM automation_queue WHERE lead_id=?", (lead_id,))
        con.execute("DELETE FROM events WHERE lead_id=?", (lead_id,))
        con.execute("DELETE FROM leads WHERE id=?", (lead_id,))
    flash("Lead deleted.", "success")
    return redirect(url_for("leads"))


@app.route("/campaigns")
def campaigns():
    with db() as con:
        rows = con.execute("SELECT * FROM campaigns ORDER BY id DESC").fetchall()
        segments = [r["interest"] for r in con.execute(
            "SELECT DISTINCT interest FROM leads ORDER BY interest").fetchall()]
    return render_template("campaigns.html", campaigns=rows, segments=segments)


@app.route("/campaigns/new", methods=["GET", "POST"])
def new_campaign():
    with db() as con:
        segments = [r["interest"] for r in con.execute(
            "SELECT DISTINCT interest FROM leads ORDER BY interest").fetchall()]
    if request.method == "POST":
        name = request.form.get("name","").strip()
        subject = request.form.get("subject","").strip()
        body = request.form.get("body","").strip()
        segment = request.form.get("segment","All subscribed")
        if not name or not subject or not body:
            flash("Campaign name, subject and message are required.", "error")
            return redirect(url_for("new_campaign"))
        with db() as con:
            con.execute("""INSERT INTO campaigns(name,subject,body,segment,status,created_at)
                VALUES (?,?,?,?,'Draft',?)""", (name,subject,body,segment,now()))
        flash("Campaign saved as a draft.", "success")
        return redirect(url_for("campaigns"))
    return render_template("campaign_form.html", segments=segments)


@app.route("/campaigns/<int:campaign_id>/send", methods=["POST"])
def send_campaign(campaign_id):
    with db() as con:
        campaign = con.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if not campaign:
            abort(404)
        recipients = selected_leads(con, campaign["segment"])
        if not recipients:
            flash("No subscribed leads match this campaign's segment.", "error")
            return redirect(url_for("campaigns"))
        sent_count = 0
        errors = 0
        for lead in recipients:
            link = url_for("unsubscribe", token=lead["unsubscribe_token"], _external=True)
            ok, _ = send_email(lead["email"], campaign["subject"], campaign["body"], link)
            if ok:
                sent_count += 1
                con.execute("INSERT INTO events(campaign_id,lead_id,event_type,created_at) VALUES (?,?,?,?)",
                            (campaign_id, lead["id"], "sent", now()))
            else:
                errors += 1
        status = "Sent" if sent_count else "Draft"
        con.execute("UPDATE campaigns SET status=?,sent_count=?,sent_at=? WHERE id=?",
                    (status,sent_count,now() if sent_count else None,campaign_id))
    if sent_count:
        flash(f"Campaign delivered to {sent_count} contact(s). {errors} failed.", "success")
    else:
        flash("No emails were sent. Check your SMTP configuration in the setup guide.", "error")
    return redirect(url_for("campaigns"))


@app.route("/campaigns/<int:campaign_id>/delete", methods=["POST"])
def delete_campaign(campaign_id):
    with db() as con:
        con.execute("DELETE FROM events WHERE campaign_id=?", (campaign_id,))
        con.execute("DELETE FROM campaigns WHERE id=?", (campaign_id,))
    flash("Campaign deleted.", "success")
    return redirect(url_for("campaigns"))


@app.route("/segments")
def segments():
    with db() as con:
        rows = con.execute("""SELECT interest, COUNT(*) AS total,
            SUM(CASE WHEN subscribed=1 THEN 1 ELSE 0 END) AS subscribed
            FROM leads GROUP BY interest ORDER BY total DESC""").fetchall()
        total = con.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
    return render_template("segments.html", segments=rows, total=total)


@app.route("/automations", methods=["GET", "POST"])
def automations():
    if request.method == "POST":
        name = request.form.get("name","").strip()
        subject = request.form.get("subject","").strip()
        body = request.form.get("body","").strip()
        delay = max(0, min(10080, int(request.form.get("delay_minutes", "0") or 0)))
        if not name or not subject or not body:
            flash("Complete all automation fields.", "error")
            return redirect(url_for("automations"))
        with db() as con:
            con.execute("""INSERT INTO automations(name,trigger_type,subject,body,delay_minutes,active,created_at)
                VALUES (?,'New lead',?,?,?,1,?)""", (name,subject,body,delay,now()))
        flash("Automation created. It will queue for new leads.", "success")
        return redirect(url_for("automations"))
    with db() as con:
        rules = con.execute("SELECT * FROM automations ORDER BY id DESC").fetchall()
        queue = con.execute("""SELECT q.*, a.name AS automation_name, l.email
            FROM automation_queue q JOIN automations a ON a.id=q.automation_id
            JOIN leads l ON l.id=q.lead_id ORDER BY q.id DESC LIMIT 8""").fetchall()
    return render_template("automations.html", rules=rules, queue=queue)


@app.route("/automations/<int:automation_id>/toggle", methods=["POST"])
def toggle_automation(automation_id):
    with db() as con:
        con.execute("UPDATE automations SET active=CASE active WHEN 1 THEN 0 ELSE 1 END WHERE id=?",
                    (automation_id,))
    flash("Automation status updated.", "success")
    return redirect(url_for("automations"))


@app.route("/unsubscribe/<token>")
def unsubscribe(token):
    with db() as con:
        lead = con.execute("SELECT * FROM leads WHERE unsubscribe_token=?", (token,)).fetchone()
        if not lead:
            abort(404)
        con.execute("UPDATE leads SET subscribed=0 WHERE id=?", (lead["id"],))
    return render_template("unsubscribed.html", name=lead["name"])


@app.route("/track/open/<int:campaign_id>/<int:lead_id>")
def track_open(campaign_id, lead_id):
    with db() as con:
        con.execute("INSERT INTO events(campaign_id,lead_id,event_type,created_at) VALUES (?,?,?,?)",
                    (campaign_id,lead_id,"open",now()))
    # 1x1 transparent GIF
    import base64
    return app.response_class(base64.b64decode("R0lGODlhAQABAAD/ACwAAAAAAQABAAACADs="), mimetype="image/gif")


@app.route("/analytics")
def analytics():
    with db() as con:
        rows = con.execute("""SELECT c.id,c.name,c.sent_count,
            SUM(CASE WHEN e.event_type='open' THEN 1 ELSE 0 END) AS opens,
            SUM(CASE WHEN e.event_type='click' THEN 1 ELSE 0 END) AS clicks
            FROM campaigns c LEFT JOIN events e ON c.id=e.campaign_id
            GROUP BY c.id ORDER BY c.id DESC""").fetchall()
        totals = con.execute("""SELECT
            SUM(CASE WHEN event_type='sent' THEN 1 ELSE 0 END) AS sent,
            SUM(CASE WHEN event_type='open' THEN 1 ELSE 0 END) AS opens,
            SUM(CASE WHEN event_type='click' THEN 1 ELSE 0 END) AS clicks
            FROM events""").fetchone()
    return render_template("analytics.html", rows=rows, totals=totals)


@app.route("/health")
def health():
    return jsonify({"status":"ok","application":"Marketing Automation Platform"})


@app.context_processor
def inject_globals():
    return {"current_year": datetime.now().year}


init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "1") == "1", host="127.0.0.1", port=5000)
