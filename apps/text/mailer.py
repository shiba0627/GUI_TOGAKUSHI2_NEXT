"""視線(マウスカーソル)の注視でメールを書いて送る GUI (送信専用・Gmail)。

画面の流れ:
  1. 宛先を選ぶ: mail_config.json の連絡先をボタンで並べる
  2. 書く: 件名・本文を japanese.py と同じかな入力 + 漢字変換で書く
     機能キー: 定型文 (登録した文を1回で入れる) / 件名/本文 (入力先の切替) / 改行 / 完了
  3. 確認: 宛先・件名・本文を表示。[送信する] は取り消せないので確定時間を長くしてある (SEND_HOVER_TIME)
  4. 送信: 裏で送る。成功したら 1 に戻る。失敗したら理由を出して 3 に戻る (下書きは残る)

設定: mail_config.json (書き方は mail_config.example.json、Gmail の準備は mail_send.py を参照)
出力: output/mail_<起動時刻>.txt に 送ったメール・操作ログ・中断した注視

実行: uv run python apps/text/mailer.py [--dry-run] [--input kana|romaji] [--layout abc|qwerty]
                                       [--assist grow|lock|none] [--config mail_config.json]
  --dry-run: 実際には送らず output/mail_dryrun_*.eml に保存する。mail_config.json が無ければ見本の設定を使う
"""
import argparse
import os
import queue
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from tkinter import messagebox

import alphabet
import japanese
import mail_send
from alphabet import (KeyPad, write_assist_summary, write_abort_log,
                      REF_WIDTH, REF_HEIGHT, ARC_RADIUS_REF, ARC_OFFSET_REF, SAVE_COLOR)
from japanese import (JapaneseInput, KANA_ROW_KEYS, SMALL_KEY, CONVERT_KEY,
                      BACK_COLOR, MARK_COLOR, PENDING_COLOR, LETTER_COLOR)

SEND_HOVER_TIME = 2.0 # [送信する] の確定時間 [s]。取り消せない操作なので、ほかのキーより長くする
NO_SUBJECT = '(件名なし)'

# 画面の配置 (画面の高さに対する比)
STATUS_RATIO  = 0.06 # 上端の帯 (画面名とメッセージ)
PREVIEW_RATIO = 0.30 # メールの表示欄 (書く・宛先・定型文の画面)
CONFIRM_PREVIEW_RATIO = 0.62 # 確認画面のメールの表示欄
PREVIEW_FONT_REF = 40 # 基準画面での表示欄の文字サイズ [px]
PAUSE_W_REF, PAUSE_H_REF = 220, 170 # 基準画面での考えるボタンの大きさ [px] (表示欄の右に置く)

TEMPLATE_COLOR = '#1e90ff'
SWITCH_COLOR   = '#b8860b'
CONTACT_COLOR  = LETTER_COLOR

def compose_functions(convert_w, template_w, switch_w):
    """書く画面の機能キー (横幅[マス] は配列に合わせて変える)"""
    return [
        (CONVERT_KEY[0], CONVERT_KEY[1], CONVERT_KEY[2], convert_w),
        ('定型文', ('m', 'templates'), TEMPLATE_COLOR, template_w),
        ('件名/本文', ('m', 'switch'), SWITCH_COLOR, switch_w),
        ('改行', ('m', 'newline'), MARK_COLOR, 1),
        ('完了', ('m', 'done'), SAVE_COLOR, 1),
    ]


# 書く画面の行キー: かな2段 + 機能キー
COMPOSE_ROW_LAYOUT = KANA_ROW_KEYS + [[SMALL_KEY] + compose_functions(1, 1, 1)]
# ローマ字入力の時の機能キー
COMPOSE_ROMAJI_FUNCTIONS = {'qwerty': compose_functions(2, 1, 2), 'abc': compose_functions(2, 2, 2)}

CONTACT_COLS, CONTACT_ROWS = 3, 2 # 宛先の画面: 1ページの連絡先の並び (下にもう1段 前へ/次へ)
TEMPLATE_ROWS = 3                 # 定型文の画面: 定型文を2列×この段数 (下にもう1段 前へ/戻る/次へ)


class MailerApp:
    def __init__(self, config, dry_run=False):
        self.config = config
        self.dry_run = dry_run
        self.root = tk.Tk()
        mode = '送信しない練習モード' if dry_run else '送信モード'
        self.root.title(f'メール ({mode} / ぶれ対策: {alphabet.ASSIST_MODE})')
        self.root.state('zoomed')
        self.root.update_idletasks()
        self.width  = self.root.winfo_width()
        self.height = self.root.winfo_height()
        scale = min(self.width / REF_WIDTH, self.height / REF_HEIGHT)
        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.canvas = tk.Canvas(self.root, width=self.width, height=self.height, highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)

        # 状態
        self.screen = None      # 'to' / 'compose' / 'templates' / 'confirm' / 'sending'
        self.contact = None     # 選んだ宛先 {"name", "address"}
        self.fields = {'subject': '', 'body': ''}
        self.field = 'body'     # 入力中の欄
        self.contact_page = 0
        self.template_page = 0
        self.log = []           # (時刻, 操作)
        self.aborts = []        # (時刻, キー, 見つめた秒)
        self.sent = []          # (時刻, 宛先, 件名, 本文, 結果)
        self.output_path = None
        self.message_job = None
        self.send_results = queue.Queue() # 送信スレッド → 画面

        # ---- 上端の帯: 画面名 (左) とメッセージ (右) ----
        status_h = self.height * STATUS_RATIO
        self.margin = status_h * 0.2
        status_font = ('Meiryo', -round(30 * scale), 'bold')
        self.title_id = self.canvas.create_text(self.margin, status_h / 2, text='', font=status_font, anchor='w')
        self.message_id = self.canvas.create_text(self.width - self.margin, status_h / 2, text='',
                                                  font=status_font, anchor='e', fill=SAVE_COLOR)
        if dry_run:
            self.canvas.create_text(self.width / 2, status_h / 2, text='練習モード (送信しません)',
                                    font=status_font, fill='#c00000')

        # ---- メールの表示欄 (Text は折り返しと、入力中の文字の色分けに使う。操作はしない) ----
        self.preview_top = status_h
        pause_w, pause_h = PAUSE_W_REF * scale, PAUSE_H_REF * scale
        pause_area = (self.width - self.margin - pause_w, status_h, self.width - self.margin, status_h + pause_h)
        # 表示欄は Canvas より手前に出る部品なので、考えるボタンに重ならない幅にする
        self.preview_w = (pause_area[0] if alphabet.ENABLE_PAUSE else self.width) - 2 * self.margin
        self.preview_font = tkfont.Font(family='Meiryo', size=-round(PREVIEW_FONT_REF * scale), weight='bold')
        self.preview = tk.Text(self.root, font=self.preview_font, wrap='char', bd=0, highlightthickness=3,
                               highlightbackground='black', takefocus=0, cursor='arrow', padx=12, pady=6)
        self.preview.tag_configure('label', foreground='#808080')
        self.preview.tag_configure('current', foreground=SAVE_COLOR)
        self.preview.tag_configure('pending', foreground=PENDING_COLOR, underline=True)
        self.preview.tag_configure('caret', foreground=PENDING_COLOR)
        self.preview_window = self.canvas.create_window(self.margin, self.preview_top, anchor='nw',
                                                        window=self.preview)

        # ---- キー ----
        self.pad = KeyPad(self.canvas, (0, 0, self.width, self.height),
                          round(ARC_RADIUS_REF * scale), round(ARC_OFFSET_REF * scale), self.cursor,
                          pause_area=pause_area)
        self.input = JapaneseInput(self.pad, self.show_message, row_layout=COMPOSE_ROW_LAYOUT,
                                   romaji_functions=COMPOSE_ROMAJI_FUNCTIONS)

        self.show_contacts()
        self.check_cursor()

    def cursor(self):
        return (self.root.winfo_pointerx() - self.root.winfo_rootx(),
                self.root.winfo_pointery() - self.root.winfo_rooty())

    # ---- 配置 ----
    def set_layout(self, preview_ratio):
        """表示欄の高さを変え、その下をキーの領域にする"""
        preview_h = self.height * preview_ratio
        self.canvas.itemconfig(self.preview_window, width=self.preview_w, height=preview_h)
        self.pad.region = (0, self.preview_top + preview_h, self.width, self.height)

    def set_title(self, text):
        self.canvas.itemconfig(self.title_id, text=text)

    def show_message(self, text, ms=1500):
        """上端の右にメッセージを出す。ms=None なら消さずに出し続ける"""
        self.canvas.itemconfig(self.message_id, text=text)
        if self.message_job:
            self.root.after_cancel(self.message_job)
            self.message_job = None
        if ms is not None and text:
            self.message_job = self.root.after(ms, lambda: self.canvas.itemconfig(self.message_id, text=''))

    # ---- 表示欄 ----
    def render_preview(self, editing=True, confirm=False):
        t = self.preview
        t.configure(state='normal')
        t.delete('1.0', 'end')
        to = f"{self.contact['name']} <{self.contact['address']}>" if self.contact else '(まだ選んでいません)'
        t.insert('end', '宛先: ', 'label')
        t.insert('end', to + '\n')
        for name, label in (('subject', '件名'), ('body', '本文')):
            current = editing and name == self.field
            t.insert('end', ('▶' if current else '') + label + ': ', 'current' if current else 'label')
            if name == 'body':
                t.insert('end', '\n')
            if current:
                t.insert('end', self.input.committed)
                t.insert('end', self.input.composing, 'pending')
                t.mark_set('caret', 'end-1c')
                t.insert('end', '_', 'caret')
            else:
                text = self.fields[name]
                if name == 'subject' and not text and confirm:
                    text = NO_SUBJECT
                t.insert('end', text)
            if name == 'subject':
                t.insert('end', '\n')
        t.configure(state='disabled')
        t.see('caret' if editing else '1.0') # 書いている所が見えるようにする

    # ---- 画面 ----
    def show_contacts(self):
        self.screen = 'to'
        self.set_title('① 宛先を選ぶ')
        self.set_layout(PREVIEW_RATIO)
        contacts = self.config['contacts']
        per_page = CONTACT_COLS * CONTACT_ROWS
        start = self.contact_page * per_page
        page = contacts[start:start + per_page]
        big = {'text_ratio': 0.40}
        layout = [[(c['name'], ('m', 'to', start + i * CONTACT_COLS + j), CONTACT_COLOR, 1, big)
                   for j, c in enumerate(page[i * CONTACT_COLS:(i + 1) * CONTACT_COLS])]
                  for i in range(CONTACT_ROWS)]
        layout.append([
            ('前へ', ('m', 'to_page', -1), BACK_COLOR, 1) if self.contact_page > 0 else None,
            None,
            ('次へ', ('m', 'to_page', 1), BACK_COLOR, 1) if start + per_page < len(contacts) else None,
        ])
        self.pad.show(layout, CONTACT_COLS, CONTACT_ROWS + 1, square=False)
        self.render_preview(editing=False)

    def show_compose(self):
        self.screen = 'compose'
        self.set_title('② 書く (' + ('件名' if self.field == 'subject' else '本文') + ')')
        self.set_layout(PREVIEW_RATIO)
        self.input.show_rows()
        self.render_preview()

    def show_templates(self):
        """定型文を横長のキー (2列) で並べ、下の段に 前へ / 戻る / 次へ"""
        self.screen = 'templates'
        self.set_title('② 書く: 定型文を選ぶ')
        templates = self.config['templates']
        per_page = 2 * TEMPLATE_ROWS
        start = self.template_page * per_page
        page = templates[start:start + per_page]
        layout = [[(t, ('m', 'template', t), TEMPLATE_COLOR, 3) for t in page[i * 2:(i + 1) * 2]]
                  for i in range(TEMPLATE_ROWS)]
        layout.append([
            ('前へ', ('m', 'template_page', -1), BACK_COLOR, 2) if self.template_page > 0 else None,
            ('戻る', ('m', 'compose'), BACK_COLOR, 2),
            ('次へ', ('m', 'template_page', 1), BACK_COLOR, 2) if start + per_page < len(templates) else None,
        ])
        if layout[-1][0] is None: # 空きマスは1マス分なので、前へ が無い時は2マス分空ける
            layout[-1][0:1] = [None, None]
        self.pad.show(layout, 6, TEMPLATE_ROWS + 1, square=False)

    def show_confirm(self):
        self.screen = 'confirm'
        self.set_title('③ 確認して送る')
        self.set_layout(CONFIRM_PREVIEW_RATIO)
        layout = [[
            ('宛先を変える', ('m', 'change_to'), BACK_COLOR, 1),
            ('直す', ('m', 'edit'), MARK_COLOR, 1),
            ('送信する', ('m', 'send'), SAVE_COLOR, 1, {'text_ratio': 0.40, 'stay_time': SEND_HOVER_TIME}),
        ]]
        self.pad.show(layout, 3, 1, square=False)
        self.render_preview(editing=False, confirm=True)

    # ---- 入力処理 ----
    def handle(self, cmd):
        self.log.append((datetime.now(), ':'.join(map(str, cmd))))
        if cmd[0] == 'm':
            self.handle_mail(cmd[1:])
        elif self.input.handle(cmd):
            if self.screen == 'compose':
                self.render_preview()

    def save_field(self):
        """入力中の欄の文字を fields に戻す"""
        self.fields[self.field] = self.input.text

    def handle_mail(self, cmd):
        kind = cmd[0]
        if kind == 'to':
            self.contact = self.config['contacts'][cmd[1]]
            self.input.set_text(self.fields[self.field])
            self.show_compose()
        elif kind == 'to_page':
            self.contact_page += cmd[1]
            self.show_contacts()
        elif kind == 'templates':
            self.template_page = 0
            self.show_templates()
        elif kind == 'template_page':
            self.template_page += cmd[1]
            self.show_templates()
        elif kind == 'template':
            self.input.insert(cmd[1])
            self.show_compose()
        elif kind == 'compose':
            self.show_compose()
        elif kind == 'switch':
            self.save_field()
            self.field = 'subject' if self.field == 'body' else 'body'
            self.input.set_text(self.fields[self.field])
            self.show_compose()
        elif kind == 'newline':
            if self.field == 'subject':
                self.show_message('件名には改行を入れられません')
            else:
                self.input.insert('\n')
                self.render_preview()
        elif kind == 'done':
            self.save_field()
            if not self.fields['body'].strip():
                self.show_message('本文がありません')
                return
            self.show_confirm()
        elif kind == 'edit':
            self.input.set_text(self.fields[self.field])
            self.show_compose()
        elif kind == 'change_to':
            self.show_contacts()
        elif kind == 'send':
            self.start_send()

    # ---- 送信 ----
    def start_send(self):
        subject = self.fields['subject'] or NO_SUBJECT
        body = self.fields['body']
        msg = mail_send.build_message(self.config, self.contact, subject, body)
        self.screen = 'sending'
        self.pad.clear()
        self.set_title('④ 送信中')
        self.show_message('送信中…', ms=None)
        draft = (self.contact, subject, body)

        def work():
            try:
                if self.dry_run:
                    result = ('ok', f'練習モードで保存: {mail_send.save_dry_run(msg)}')
                else:
                    mail_send.send_message(self.config, msg)
                    result = ('ok', '送信しました')
            except Exception as e: # 画面を止めないよう、失敗は結果として返す
                result = ('error', mail_send.describe_error(e), repr(e))
            self.send_results.put((draft, result))
        threading.Thread(target=work, daemon=True).start()

    def finish_send(self, draft, result):
        contact, subject, body = draft
        ok = result[0] == 'ok'
        detail = result[1] if ok else f'{result[1]} {result[2]}'
        self.sent.append((datetime.now(), contact, subject, body, ('成功 ' if ok else '失敗 ') + detail))
        self.write_output()
        if ok:
            self.fields = {'subject': '', 'body': ''}
            self.field = 'body'
            self.input.set_text('')
            self.contact = None
            self.show_contacts()
            self.show_message('送信しました' if not self.dry_run else '保存しました (練習モード)', ms=4000)
        else:
            self.show_confirm()
            self.show_message(result[1] + ' → もう一度送れます', ms=None)

    # ---- 注視の監視 (main.py と同じ 20ms 周期) ----
    def check_cursor(self):
        try:
            self.finish_send(*self.send_results.get_nowait())
        except queue.Empty:
            pass
        x, y = self.cursor()
        cmd, abort = self.pad.update(x, y)
        if abort:
            self.aborts.append((datetime.now(), *abort))
        if cmd:
            self.handle(cmd) # 画面が切り替わることがある
        self.root.after(20, self.check_cursor)

    # ---- 出力 ----
    def write_output(self):
        """送ったメールと操作ログを output/mail_<起動時刻>.txt に書く (送るたびに上書き)"""
        os.makedirs('output', exist_ok=True)
        if self.output_path is None:
            stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            self.output_path = os.path.join('output', f'mail_{stamp}.txt')
        with open(self.output_path, 'w', encoding='utf-8') as f:
            write_assist_summary(f, len(self.log), self.aborts, japanese.input_settings())
            f.write(f"# モード: {'練習 (送信しない)' if self.dry_run else '送信'}\n\n")
            f.write('# 送ったメール\n')
            for t, contact, subject, body, result in self.sent:
                f.write(f"--- {t} {result}\n宛先: {contact['name']} <{contact['address']}>\n"
                        f'件名: {subject}\n{body}\n')
            if self.screen in ('compose', 'templates'):
                self.save_field()
            if self.fields['subject'] or self.fields['body']:
                f.write(f"# 送らなかった下書き (終了時)\n件名: {self.fields['subject']}\n{self.fields['body']}\n")
            f.write('\n# 操作ログ\n')
            for t, op in self.log:
                f.write(f'{t} {op}\n')
            write_abort_log(f, self.aborts)

    def on_close(self):
        if self.log or self.aborts:
            self.write_output()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def load_config_or_exit(path, dry_run):
    """設定を読む。無い時、練習モードなら見本の設定を使う。それ以外はエラーを表示して終了"""
    if not os.path.exists(path) and dry_run:
        print(f'[メール] {path} が無いので {mail_send.EXAMPLE_CONFIG_PATH} を使います (練習モード)')
        path = mail_send.EXAMPLE_CONFIG_PATH
    try:
        return mail_send.load_config(path)
    except (OSError, ValueError) as e:
        text = (f'メールの設定を読めません: {e}\n\n'
                f'{mail_send.EXAMPLE_CONFIG_PATH} をコピーして {mail_send.CONFIG_PATH} を作り、'
                f'送信元の Gmail・アプリ パスワード・連絡先を書いてください。\n'
                f'送信せずに試すだけなら --dry-run を付けて起動してください。')
        print(text)
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror('メール', text)
        root.destroy()
        sys.exit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='視線入力でメールを送る')
    parser.add_argument('--dry-run', action='store_true', help='実際には送らず output/ に .eml で保存する')
    parser.add_argument('--config', default=mail_send.CONFIG_PATH, help='設定ファイル')
    args = japanese.parse_options(parser)
    MailerApp(load_config_or_exit(args.config, args.dry_run), dry_run=args.dry_run).run()
