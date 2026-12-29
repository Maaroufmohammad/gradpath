"""Sends the password reset email. The mailbox and its password are set on the server, never in the code."""
import os
import smtplib
from email.message import EmailMessage


def ready():
    return bool(os.environ.get("GRADPATH_MAIL_USER") and os.environ.get("GRADPATH_MAIL_PASSWORD"))


def send(to, subject, body):
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = f"GradPath <{os.environ['GRADPATH_MAIL_USER']}>", to, subject
    message.set_content(body)
    with smtplib.SMTP(os.environ.get("GRADPATH_MAIL_HOST", "smtp.gmail.com"), 587, timeout=15) as server:
        server.starttls()
        server.login(os.environ["GRADPATH_MAIL_USER"], os.environ["GRADPATH_MAIL_PASSWORD"])
        server.send_message(message)
