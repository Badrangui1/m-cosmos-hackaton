import logging, smtplib
from email.message import EmailMessage
from . import config, db, workflow

def notify(rid):
    """Дараагийн шатны хүмүүст и-мэйл илгээнэ. SMTP_HOST хоосон бол юу ч хийхгүй."""
    if not config.SMTP_HOST:
        return
    try:
        with db.conn() as con:
            r, to = workflow.next_actors(con, rid)
        if not to:
            return
        m = EmailMessage()
        m["From"], m["To"] = config.MAIL_FROM, ", ".join(to)
        m["Subject"] = f"{r['no']}: {workflow.LABELS[r['stage']]}"
        m.set_content(f"Худалдан авалтын хүсэлт {r['no']} таны анхаарлыг хүлээж байна.\n{config.APP_URL}/#r-{rid}")
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=10) as s:
            s.send_message(m)
    except Exception:
        logging.exception("notification failed for request %s", rid)
