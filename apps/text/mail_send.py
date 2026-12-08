"""メールの組み立てと送信 (Gmail / SMTP)。標準ライブラリだけを使う。

設定は mail_config.json (書き方は mail_config.example.json)。
Gmail は「アプリ パスワード」で送る:
  1. 送信に使う Google アカウントで 2 段階認証を有効にする
  2. https://myaccount.google.com/apppasswords でアプリ パスワード(16文字)を作る
  3. mail_config.json の sender.app_password に入れる (このファイルはコミットしない)
"""
import json
import os
import smtplib
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

CONFIG_PATH = 'mail_config.json'
EXAMPLE_CONFIG_PATH = 'mail_config.example.json'
SMTP_HOST, SMTP_PORT = 'smtp.gmail.com', 465
SMTP_TIMEOUT = 20 # [s]


def load_config(path=CONFIG_PATH):
    with open(path, encoding='utf-8') as f:
        config = json.load(f)
    for key in ('sender', 'contacts', 'templates'):
        if key not in config:
            raise ValueError(f'{path} に "{key}" がありません ({EXAMPLE_CONFIG_PATH} を参考にしてください)')
    return config


def build_message(config, contact, subject, body):
    """contact: {"name": .., "address": ..}"""
    sender = config['sender']
    msg = EmailMessage()
    msg['From'] = formataddr((sender.get('name', ''), sender['address']))
    msg['To'] = formataddr((contact.get('name', ''), contact['address']))
    msg['Subject'] = subject
    msg['Date'] = formatdate(localtime=True)
    msg['Message-ID'] = make_msgid()
    msg.set_content(body) # UTF-8 で送られる
    return msg


def send_message(config, msg):
    """Gmail の SMTP で送る。失敗したら例外 (smtplib.SMTPException / OSError) を投げる"""
    sender = config['sender']
    password = sender['app_password'].replace(' ', '') # 表示どおり空白入りで書いても通るように
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT) as smtp:
        smtp.login(sender['address'], password)
        smtp.send_message(msg)


def save_dry_run(msg, out_dir='output'):
    """送らずに .eml として保存し、そのパスを返す (--dry-run 用)"""
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"mail_dryrun_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.eml")
    with open(path, 'wb') as f:
        f.write(msg.as_bytes())
    return path


def describe_error(e):
    """送信失敗の理由を、画面に出せる短い日本語にする"""
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return 'ログインできません (アドレスとアプリ パスワードを確認)'
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return '宛先のアドレスが正しくありません'
    if isinstance(e, (TimeoutError, ConnectionError, OSError)):
        return 'インターネットに接続できません'
    return f'送信できませんでした ({type(e).__name__})'
