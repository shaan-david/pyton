from flask import Flask, render_template, request, jsonify
import mysql.connector
import pandas as pd
from datetime import datetime
import calendar
import smtplib
import os
from dotenv import load_dotenv
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

load_dotenv()

app = Flask(__name__)

# ---------------------------------------------------------------------------
# NOTE: Email credentials are NO LONGER set via environment variables.
# Each user logs in with their own sender email + Gmail App Password.
# The frontend sends these in every email API call as:
#   { "sender_email": "...", "sender_pass": "..." }
# ---------------------------------------------------------------------------

def get_conn():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASS", "mysql"),
        database=os.getenv("DB_NAME", "college_attendance2")
    )

# ---------------------------------------------------------------------------
# DB SCHEMA NOTE: students table should have a `class` column.
# Run this once if not already done:
#   ALTER TABLE students ADD COLUMN class VARCHAR(50) DEFAULT NULL;
# ---------------------------------------------------------------------------

# ── MONTH GENERATOR ──────────────────────────────────────────────────────────

def generate_month(year, month):
    conn = get_conn()
    cursor = conn.cursor()
    today = datetime.today()
    cursor.execute("SELECT holiday_date FROM holidays")
    holidays = [str(x[0]) for x in cursor.fetchall()]
    conn.close()

    num_days = calendar.monthrange(int(year), int(month))[1]
    dates = []

    for day in range(1, num_days + 1):
        d = datetime(int(year), int(month), day)
        date_str = d.strftime("%Y-%m-%d")
        if d > today:
            break
        if d.weekday() == 6 or date_str in holidays:
            dates.append((date_str, "H"))
        else:
            dates.append((date_str, "W"))

    return dates

# ── LOAD ATTENDANCE MATRIX ───────────────────────────────────────────────────

def load_matrix(year, month, class_filter=None):
    conn = get_conn()
    cursor = conn.cursor()
    dates = generate_month(year, month)

    if class_filter:
        cursor.execute("SELECT id, name FROM students WHERE class=%s", (class_filter,))
    else:
        cursor.execute("SELECT id, name FROM students")
    students = cursor.fetchall()

    rows = []
    for sid, name in students:
        row = {"Student": name}
        total = 0
        present = 0

        for date_str, dtype in dates:
            if dtype == "H":
                row[date_str] = "H"
                continue
            cursor.execute(
                "SELECT status FROM attendance WHERE student_id=%s AND date=%s",
                (sid, date_str)
            )
            r = cursor.fetchone()
            val = float(r[0]) if r else 1
            row[date_str] = val
            total += 1
            present += val

        percent = (present / total * 100) if total else 0
        row["attendance_percent"] = round(percent, 1)
        rows.append(row)

    conn.close()
    return rows, [d[0] for d in dates], [d[1] for d in dates]

# ── ROUTES ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    year = datetime.today().year
    month = datetime.today().month
    return render_template("index.html", year=year, month=month)

# ── CLASSES LIST (for admin dropdown) ────────────────────────────────────────

@app.route("/api/classes", methods=["GET"])
def api_get_classes():
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT DISTINCT class FROM students WHERE class IS NOT NULL AND class != '' ORDER BY class")
        classes = [r[0] for r in cursor.fetchall()]
    except Exception:
        classes = []
    conn.close()
    return jsonify({"classes": classes})

# ── ATTENDANCE ────────────────────────────────────────────────────────────────

@app.route("/api/attendance/load", methods=["POST"])
def api_load_attendance():
    data = request.json
    year = data.get("year", datetime.today().year)
    month = data.get("month", datetime.today().month)
    class_filter = data.get("class")  # None means all classes (admin)
    rows, dates, dtypes = load_matrix(year, month, class_filter)
    return jsonify({"rows": rows, "dates": dates, "dtypes": dtypes})

@app.route("/api/attendance/save", methods=["POST"])
def api_save_attendance():
    data = request.json
    year = data["year"]
    month = data["month"]
    rows = data["rows"]
    conn = get_conn()
    cursor = conn.cursor()
    dates = generate_month(year, month)

    cursor.execute("SELECT id, name FROM students")
    students = cursor.fetchall()
    student_map = {name: sid for sid, name in students}

    for row in rows:
        name = row["Student"]
        if name not in student_map:
            continue
        sid = student_map[name]
        for date_str, dtype in dates:
            if dtype == "H":
                continue
            if date_str in row:
                value = float(row[date_str])
                cursor.execute("""
                    INSERT INTO attendance (student_id, date, status)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE status=%s
                """, (sid, date_str, value, value))

    conn.commit()
    conn.close()
    return jsonify({"status": "saved"})

# ── ABSENTEES ─────────────────────────────────────────────────────────────────

@app.route("/api/absentees", methods=["POST"])
def api_absentees():
    data = request.json
    date = data["date"]
    class_filter = data.get("class")
    conn = get_conn()
    cursor = conn.cursor()

    if class_filter:
        cursor.execute("SELECT id, name FROM students WHERE class=%s", (class_filter,))
    else:
        cursor.execute("SELECT id, name FROM students")
    students = cursor.fetchall()
    absentees = []

    for sid, name in students:
        cursor.execute(
            "SELECT status FROM attendance WHERE student_id=%s AND date=%s",
            (sid, date)
        )
        r = cursor.fetchone()
        if not r or float(r[0]) == 0:
            absentees.append(name)

    conn.close()
    return jsonify({"absentees": absentees})

# ── STUDENTS ──────────────────────────────────────────────────────────────────

@app.route("/api/students", methods=["GET"])
def api_get_students():
    class_filter = request.args.get("class")
    conn = get_conn()
    cursor = conn.cursor()
    if class_filter:
        cursor.execute("SELECT id, name, email, class FROM students WHERE class=%s", (class_filter,))
    else:
        cursor.execute("SELECT id, name, email, class FROM students")
    students = [{"id": r[0], "name": r[1], "email": r[2], "class": r[3]} for r in cursor.fetchall()]
    conn.close()
    return jsonify({"students": students})

@app.route("/api/students/add", methods=["POST"])
def api_add_student():
    data = request.json
    cls = data.get("class", "")
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO students (name, email, class) VALUES (%s, %s, %s)",
            (data["name"], data["email"], cls)
        )
    except Exception:
        # Fallback if class column doesn't exist yet
        cursor.execute(
            "INSERT INTO students (name, email) VALUES (%s, %s)",
            (data["name"], data["email"])
        )
    conn.commit()
    conn.close()
    return jsonify({"status": "added"})

@app.route("/api/students/update", methods=["POST"])
def api_update_students():
    data = request.json
    conn = get_conn()
    cursor = conn.cursor()
    for s in data["students"]:
        cursor.execute(
            "UPDATE students SET name=%s, email=%s WHERE id=%s",
            (s["name"], s["email"], s["id"])
        )
    conn.commit()
    conn.close()
    return jsonify({"status": "updated"})

@app.route("/api/students/delete", methods=["POST"])
def api_delete_student():
    data = request.json
    sid = data["id"]
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM attendance WHERE student_id=%s", (sid,))
    cursor.execute("DELETE FROM students WHERE id=%s", (sid,))
    conn.commit()
    conn.close()
    return jsonify({"status": "deleted"})

# ── HOLIDAYS ──────────────────────────────────────────────────────────────────

@app.route("/api/holidays/add", methods=["POST"])
def api_add_holiday():
    data = request.json
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO holidays (holiday_date, reason) VALUES (%s, %s)",
        (data["date"], data["reason"])
    )
    conn.commit()
    conn.close()
    return jsonify({"status": "added"})

@app.route("/api/holidays/remove", methods=["POST"])
def api_remove_holiday():
    data = request.json
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM holidays WHERE holiday_date=%s", (data["date"],))
    conn.commit()
    conn.close()
    return jsonify({"status": "removed"})

# ── REPORT ────────────────────────────────────────────────────────────────────

@app.route("/api/report", methods=["POST"])
def api_report():
    data = request.json
    student_name = data["student"]
    year = data["year"]
    month = data["month"]
    conn = get_conn()
    cursor = conn.cursor()

    cursor.execute("SELECT id FROM students WHERE name=%s", (student_name,))
    r = cursor.fetchone()
    if not r:
        conn.close()
        return jsonify({"error": f"Student '{student_name}' not found."})

    sid = r[0]
    dates = generate_month(year, month)
    rows = []
    present = 0
    total = 0

    for date_str, dtype in dates:
        if dtype == "H":
            rows.append({"date": date_str, "status": "Holiday"})
            continue
        cursor.execute("SELECT status FROM attendance WHERE student_id=%s AND date=%s", (sid, date_str))
        r2 = cursor.fetchone()
        if r2 and float(r2[0]) == 1:
            status = "Present"
            present += 1
        else:
            status = "Absent"
        total += 1
        rows.append({"date": date_str, "status": status})

    percent = round((present / total) * 100, 2) if total else 0
    conn.close()
    return jsonify({"rows": rows, "percent": percent})

# ── LOW ATTENDANCE ────────────────────────────────────────────────────────────

@app.route("/api/low-attendance", methods=["POST"])
def api_low_attendance():
    data = request.json
    year = data["year"]
    month = data["month"]
    threshold = data.get("threshold", 85)
    class_filter = data.get("class")
    conn = get_conn()
    cursor = conn.cursor()

    if class_filter:
        cursor.execute("SELECT id, name, email FROM students WHERE class=%s", (class_filter,))
    else:
        cursor.execute("SELECT id, name, email FROM students")
    students = cursor.fetchall()
    dates = generate_month(year, month)
    result = []

    for sid, name, email in students:
        total = 0
        present = 0
        for date_str, dtype in dates:
            if dtype == "H":
                continue
            cursor.execute("SELECT status FROM attendance WHERE student_id=%s AND date=%s", (sid, date_str))
            r = cursor.fetchone()
            val = float(r[0]) if r else 1
            total += 1
            present += val

        percent = round((present / total * 100), 1) if total else 0
        if percent < threshold:
            result.append({"id": sid, "name": name, "email": email, "percent": percent})

    conn.close()
    result.sort(key=lambda x: x["percent"])
    return jsonify({"students": result})

# ── EMAIL PREVIEW ─────────────────────────────────────────────────────────────

@app.route("/api/email/preview", methods=["POST"])
def api_email_preview():
    data = request.json
    year = data["year"]
    month = data["month"]
    student_id = data.get("student_id")
    class_filter = data.get("class")
    conn = get_conn()
    cursor = conn.cursor()

    if student_id:
        cursor.execute("SELECT id, name, email FROM students WHERE id=%s", (student_id,))
    elif class_filter:
        cursor.execute("SELECT id, name, email FROM students WHERE class=%s", (class_filter,))
    else:
        cursor.execute("SELECT id, name, email FROM students")

    students = cursor.fetchall()
    previews = []
    dates = generate_month(year, month)
    working_dates = [d for d, t in dates if t != "H"]

    for sid, name, email in students:
        total = len(working_dates)
        present = 0
        for date_str in working_dates:
            cursor.execute(
                "SELECT status FROM attendance WHERE student_id=%s AND date=%s",
                (sid, date_str)
            )
            r = cursor.fetchone()
            present += float(r[0]) if r else 1

        percent = round((present / total) * 100, 1) if total else 0
        previews.append({"name": name, "email": email, "percent": percent, "id": sid})

    conn.close()
    return jsonify({"previews": previews})

# ── EMAIL SEND ────────────────────────────────────────────────────────────────

@app.route("/api/email/send", methods=["POST"])
def api_send_email():
    data = request.json
    student_id = data.get("student_id")
    year = data["year"]
    month = data["month"]
    class_filter = data.get("class")
    month_name = calendar.month_name[int(month)]

    # ── Per-user email credentials ──────────────────────────────────────────
    # Sent from the frontend login session. Falls back to env vars if missing.
    email_user = data.get("sender_email") or os.getenv("EMAIL_USER")
    email_pass = data.get("sender_pass") or os.getenv("EMAIL_PASS")

    if not email_user or not email_pass:
        return jsonify({"status": "error", "message": "Sender email or password not provided."})

    conn = get_conn()
    cursor = conn.cursor()

    if student_id:
        cursor.execute("SELECT id, name, email FROM students WHERE id=%s", (student_id,))
    elif class_filter:
        cursor.execute("SELECT id, name, email FROM students WHERE class=%s", (class_filter,))
    else:
        cursor.execute("SELECT id, name, email FROM students")

    students = cursor.fetchall()
    dates = generate_month(year, month)
    working_dates = [d for d, t in dates if t != "H"]

    try:
        server = smtplib.SMTP("smtp.gmail.com", 587)
        server.starttls()
        server.login(email_user, email_pass)

        sent = 0
        for sid, name, email in students:
            total = len(working_dates)
            present = 0
            for date_str in working_dates:
                cursor.execute(
                    "SELECT status FROM attendance WHERE student_id=%s AND date=%s",
                    (sid, date_str)
                )
                r = cursor.fetchone()
                present += float(r[0]) if r else 1

            percent = round((present / total) * 100, 1) if total else 0
            subject, body = build_email(name, percent, month_name, year, email_user)

            msg = MIMEMultipart("alternative")
            msg["From"] = email_user
            msg["To"] = email
            msg["Subject"] = subject
            msg.attach(MIMEText(body, "html"))
            server.send_message(msg)
            sent += 1

        server.quit()
        conn.close()
        return jsonify({"status": "sent", "count": sent})
    except Exception as e:
        conn.close()
        return jsonify({"status": "error", "message": str(e)})

# ── EMAIL BUILDER ─────────────────────────────────────────────────────────────

def build_email(name, percent, month_name, year, sender_name="RACE REVA"):
    if percent >= 90:
        subject = f"🌟 Excellent Attendance – {month_name} {year}"
        color = "#16a34a"
        badge_bg = "#dcfce7"
        badge_color = "#15803d"
        badge = "EXCELLENT"
        headline = f"Outstanding work, {name.split()[0]}!"
        message = "Your attendance has been truly exemplary this month. You're setting a fantastic example for your peers. Keep up this incredible dedication — it will go a long way in your academic journey."
        tip = "🎯 Pro tip: Consistent attendance is one of the strongest predictors of academic success. You're already there!"
        footer_note = "Keep soaring high!"
    elif percent >= 75:
        subject = f"📊 Attendance Update – {month_name} {year}"
        color = "#d97706"
        badge_bg = "#fef3c7"
        badge_color = "#b45309"
        badge = "GOOD"
        headline = f"You're doing well, {name.split()[0]}!"
        message = "Your attendance is in a good place, but there's still room to push it higher. Maintaining above 90% will put you in an even better position and help you stay on top of your coursework."
        tip = "📈 Small improvement: Just a few more attended classes can make a significant difference in your percentage."
        footer_note = "Keep pushing forward!"
    else:
        subject = f"⚠️ Attendance Alert – {month_name} {year} [Action Required]"
        color = "#dc2626"
        badge_bg = "#fee2e2"
        badge_color = "#b91c1c"
        badge = "LOW ATTENDANCE"
        headline = f"Urgent attention needed, {name.split()[0]}"
        message = "Your attendance has fallen below the required threshold. This is important — please meet your class coordinator immediately to discuss your attendance and create a plan to improve it. Missing further classes may have serious academic consequences."
        tip = "🚨 Action required: Please visit the coordinator's office at your earliest convenience."
        footer_note = "We're here to help — please reach out."

    html = f"""
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <style>
    body {{ font-family: 'Segoe UI', Arial, sans-serif; background: #f4f4f5; margin: 0; padding: 0; }}
    .wrapper {{ max-width: 600px; margin: 40px auto; background: #fff; border-radius: 16px; overflow: hidden; box-shadow: 0 4px 24px rgba(0,0,0,0.08); }}
    .header {{ background: {color}; padding: 40px 36px 32px; color: #fff; }}
    .header h1 {{ margin: 0 0 4px; font-size: 26px; font-weight: 700; }}
    .header p {{ margin: 0; opacity: 0.85; font-size: 14px; }}
    .body {{ padding: 36px; }}
    .badge {{ display: inline-block; background: {badge_bg}; color: {badge_color}; font-size: 11px; font-weight: 700; letter-spacing: 1.5px; padding: 4px 12px; border-radius: 20px; margin-bottom: 20px; }}
    .percent-box {{ background: #f8fafc; border: 2px solid {color}; border-radius: 12px; padding: 24px; text-align: center; margin: 24px 0; }}
    .percent-num {{ font-size: 56px; font-weight: 800; color: {color}; line-height: 1; }}
    .percent-label {{ color: #64748b; font-size: 14px; margin-top: 4px; }}
    .message {{ color: #374151; font-size: 15px; line-height: 1.7; margin: 20px 0; }}
    .tip-box {{ background: #f1f5f9; border-left: 4px solid {color}; border-radius: 0 8px 8px 0; padding: 14px 18px; font-size: 14px; color: #475569; margin: 24px 0; }}
    .footer {{ background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 24px 36px; text-align: center; color: #94a3b8; font-size: 13px; }}
    .footer strong {{ color: #64748b; }}
  </style>
</head>
<body>
  <div class="wrapper">
    <div class="header">
      <h1>🎓 RACE REVA</h1>
      <p>Attendance Report — {month_name} {year}</p>
    </div>
    <div class="body">
      <span class="badge">{badge}</span>
      <h2 style="margin:0 0 8px;color:#111827;font-size:22px;">{headline}</h2>
      <p class="message">{message}</p>
      <div class="percent-box">
        <div class="percent-num">{percent}%</div>
        <div class="percent-label">Attendance this month</div>
      </div>
      <div class="tip-box">{tip}</div>
    </div>
    <div class="footer">
      <strong>RACE REVA Attendance System</strong><br>
      {footer_note} · Sent by {sender_name} · This is an automated notification.
    </div>
  </div>
</body>
</html>
"""
    return subject, html

# ── ENTRYPOINT ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app.run(debug=True, port=5000)
