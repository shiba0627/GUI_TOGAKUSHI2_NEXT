"""起動する GUI とオプションを選ぶダッシュボード (支援者がマウスで操作する)。

- 左でアプリを選び、右でオプションを変えて [起動]。アプリを閉じるとこの画面に戻る
- 初期値は各ファイルに書かれている定数を読み取る。変えた値だけを dashboard_settings.json に保存する
- アプリは別プロセスで起動し、定数を上書きしてから実行する。各ファイルを直接起動した時の動作は変わらない

実行: uv run python dashboard.py
"""
import argparse
import ast
import importlib
import importlib.util
import json
import os
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox, ttk

ROOT = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(ROOT, 'dashboard_settings.json')
ERROR_LOG_PATH = os.path.join(ROOT, 'output', 'dashboard_error.log')

ASSIST_LABELS = {'grow': 'ボタンを大きくする', 'lock': 'カーソルを引き戻す', 'none': 'なし'}
LAYOUT_LABELS = {'abc': 'ABC順', 'qwerty': 'QWERTY'}
INPUT_LABELS = {'kana': '行 → 文字 (2段階)', 'romaji': 'ローマ字'}
HOSTS = ['192.168.5.3', '192.168.1.102', '192.168.143.155']
HOST_HINT = '無線(TOGAKUSHI2): 192.168.5.3 / 有線: 192.168.1.102'


# ==== オプションの定義 ====
def option(key, label, kind, const=None, source=None, **extra):
    """const: 上書きする定数名。source: その定数があるファイル (省略時はアプリ自身のファイル)"""
    return dict(key=key, label=label, kind=kind, const=const, source=source, **extra)


def number(key, label, const, low, high, step, source=None, kind='float'):
    return option(key, label, kind, const, source, low=low, high=high, step=step)


HOVER = number('hover', '確定までの時間 [秒]', 'HOVER_TIME', 0.1, 5.0, 0.1)
HOST = option('host', '接続先 (車いすの IP)', 'host', 'SERVER_HOST')
# 文字入力の共通オプション (定数は alphabet.py にある)
ALPHABET = 'apps/text/alphabet.py'
TEXT_OPTIONS = [
    number('hover', '確定までの時間 [秒]', 'HOVER_TIME', 0.1, 5.0, 0.1, source=ALPHABET),
    option('assist', '視線のぶれ対策', 'choice', 'ASSIST_MODE', ALPHABET, choices=ASSIST_LABELS),
    number('grow', '大きくする倍率 [倍]', 'GROW_MAX_SCALE', 1.0, 3.0, 0.1, source=ALPHABET),
    number('lock', '引き戻す範囲 (ボタンの大きさ比)', 'LOCK_ESCAPE_RATIO', 0.0, 1.0, 0.05, source=ALPHABET),
    option('pause', '考えるボタンを出す', 'bool', 'ENABLE_PAUSE', ALPHABET),
    number('resume', '再開の確定時間 [秒]', 'RESUME_HOVER_TIME', 0.3, 10.0, 0.1, source=ALPHABET),
]
JAPANESE = 'apps/text/japanese.py'


def layout_option(label):
    return option('layout', label, 'choice', 'KEY_LAYOUT', ALPHABET, choices=LAYOUT_LABELS)


JAPANESE_OPTIONS = [
    option('input', '日本語の入力方法', 'choice', 'INPUT_METHOD', JAPANESE, choices=INPUT_LABELS),
    layout_option('キーの並び (ローマ字の時)'),
] + TEXT_OPTIONS
MAIL_OPTIONS = [
    option('dry_run', '練習モード (送信しない)', 'bool', default=True),
    number('send', '[送信する] の確定時間 [秒]', 'SEND_HOVER_TIME', 0.5, 10.0, 0.5),
] + JAPANESE_OPTIONS

# ==== アプリの定義: (キー, 表示名, ファイル, 起動する名前, オプション) ====
APPS = [
    ('main', '車いす操作', 'apps/wheelchair/main.py', 'GUIApp',
     [HOVER, number('size', 'ボタンの大きさ [px] (1920x1057 の時)', 'BUTTON_SIZE_REF', 100, 340, 10, kind='int'), HOST]),
    ('auto', '自動走行 (1画面版)', 'apps/auto/main.py', 'GUIApp', [HOVER, HOST]),
    ('auto_split', '自動走行 (画面分割版)', 'apps/auto/main_split.py', 'GUIApp', [HOVER, HOST]),
    ('alphabet', 'アルファベット入力', ALPHABET, 'AlphabetApp', [layout_option('キーの並び')] + TEXT_OPTIONS),
    ('japanese', '日本語入力', JAPANESE, 'JapaneseApp', JAPANESE_OPTIONS),
    ('mailer', 'メール', 'apps/text/mailer.py', 'MailerApp', MAIL_OPTIONS),
    ('n1', '数字消し 1', 'apps/tasks/n1.py', 'main', [HOVER]),
    ('n2', '数字消し 2', 'apps/tasks/n2.py', 'main', [HOVER]),
    ('n3', '数字消し 3', 'apps/tasks/n3.py', 'main', [HOVER]),
    ('q1', 'アンケート (最新)', 'apps/tasks/q1.py', 'main', [HOVER]),
    ('q2', 'アンケート (大人向け11問)', 'apps/tasks/q2.py', 'main', [HOVER]),
    ('test', 'アンケート (別版)', 'apps/tasks/test.py', 'main', [HOVER]),
    ('demo', 'デモ (通信なし)', 'apps/wheelchair/demo.py', 'main',
     [HOVER, number('size', 'ボタンの大きさ [px]', 'BUTTON_SIZE', 100, 340, 10, kind='int')]),
]
APP_BY_KEY = {a[0]: a for a in APPS}
TEXT_APPS = ('alphabet', 'japanese', 'mailer') # 部品を共有するので、通常の import で読み込む


def read_constants(path):
    """ファイルの先頭レベルの 定数 = 値 を、実行せずに読み取る"""
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return values


def default_values(app_key):
    _, _, path, _, options = APP_BY_KEY[app_key]
    cache, defaults = {}, {}
    for opt in options:
        if opt['const'] is None:
            defaults[opt['key']] = opt['default']
            continue
        source = opt['source'] or path
        if source not in cache:
            cache[source] = read_constants(source)
        defaults[opt['key']] = cache[source][opt['const']]
    return defaults


def convert(opt, value):
    """画面の値を、定数に入れる型にする。おかしい値は ValueError"""
    kind = opt['kind']
    if kind == 'bool':
        return bool(value)
    if kind in ('float', 'int'):
        try:
            number_value = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{opt['label']}: 数値を入れてください") from None
        if not opt['low'] <= number_value <= opt['high']:
            raise ValueError(f"{opt['label']}: {opt['low']}〜{opt['high']} の範囲で入れてください")
        return round(number_value) if kind == 'int' else round(number_value, 3)
    value = str(value).strip()
    if not value:
        raise ValueError(f"{opt['label']}: 空欄です")
    if kind == 'choice' and value not in opt['choices']:
        raise ValueError(f"{opt['label']}: {value} は選べません")
    return value


# ==== 子プロセス: 定数を上書きしてアプリを起動する ====
def module_name(path):
    return os.path.splitext(os.path.basename(path))[0]


def load_module(app_key):
    _, _, path, _, _ = APP_BY_KEY[app_key]
    full = os.path.join(ROOT, path)
    sys.path.insert(0, os.path.dirname(full)) # 各アプリは同じフォルダの部品を import する
    if app_key in TEXT_APPS:
        return importlib.import_module(app_key)
    # ファイルから別名で読み込む (apps/auto/main.py と apps/wheelchair/main.py、test.py と標準ライブラリの test が衝突しないように)
    spec = importlib.util.spec_from_file_location(f'app_{app_key}', full)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run_app(app_key, values):
    os.chdir(ROOT) # 画像・出力・設定はルートからの相対パス
    _, _, _, entry, options = APP_BY_KEY[app_key]
    module = load_module(app_key)
    for opt in options:
        if opt['const'] is None or opt['key'] not in values:
            continue
        target = importlib.import_module(module_name(opt['source'])) if opt['source'] else module
        setattr(target, opt['const'], values[opt['key']])

    if app_key == 'mailer':
        dry_run = values.get('dry_run', True)
        config = module.load_config_or_exit(module.mail_send.CONFIG_PATH, dry_run)
        module.MailerApp(config, dry_run=dry_run).run()
    elif entry == 'main':
        module.main()
    else:
        getattr(module, entry)().run()


# ==== ダッシュボード ====
class Dashboard:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title('ダッシュボード')
        self.root.minsize(860, 560)
        self.process = None
        self.error_file = None
        self.settings = self.load_settings() # {app: {key: 変えた値}}
        self.vars = {}                       # 表示中のオプション: key -> tk 変数
        self.current = None

        font = ('Meiryo', 11)
        style = ttk.Style(self.root)
        for name in ('TLabel', 'TButton', 'TCheckbutton', 'TLabelframe.Label'):
            style.configure(name, font=font)
        self.root.option_add('*Font', font)

        left = ttk.LabelFrame(self.root, text='アプリ', padding=8)
        left.pack(side='left', fill='y', padx=10, pady=10)
        self.listbox = tk.Listbox(left, height=len(APPS), width=26, exportselection=False,
                                  activestyle='none', font=('Meiryo', 12))
        for _, name, *_ in APPS:
            self.listbox.insert('end', name)
        self.listbox.pack(fill='y', expand=True)
        self.listbox.bind('<<ListboxSelect>>', self.on_select)

        right = ttk.Frame(self.root, padding=(0, 10, 10, 10))
        right.pack(side='left', fill='both', expand=True)
        self.form = ttk.LabelFrame(right, text='オプション', padding=12)
        self.form.pack(fill='both', expand=True)

        bar = ttk.Frame(right)
        bar.pack(fill='x', pady=(10, 0))
        self.launch_button = ttk.Button(bar, text='起動', command=self.launch)
        self.launch_button.pack(side='right', ipadx=30, ipady=8)
        ttk.Button(bar, text='初期値に戻す', command=self.reset).pack(side='right', padx=10, ipady=8)
        self.status = ttk.Label(bar, text='')
        self.status.pack(side='left')

        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.listbox.selection_set(0)
        self.show(APPS[0][0])

    # ---- 設定の保存 ----
    def load_settings(self):
        try:
            with open(SETTINGS_PATH, encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_settings(self):
        with open(SETTINGS_PATH, 'w', encoding='utf-8') as f:
            json.dump(self.settings, f, ensure_ascii=False, indent=2)

    def remember(self):
        """表示中の値のうち、初期値から変えたものを覚える (おかしい値は覚えない)"""
        if self.current is None:
            return
        defaults = default_values(self.current)
        changed = {}
        for opt in APP_BY_KEY[self.current][4]:
            try:
                value = convert(opt, self.get(opt))
            except (ValueError, tk.TclError):
                continue
            if value != defaults[opt['key']]:
                changed[opt['key']] = value
        if changed:
            self.settings[self.current] = changed
        else:
            self.settings.pop(self.current, None)

    # ---- 画面 ----
    def get(self, opt):
        value = self.vars[opt['key']].get()
        if opt['kind'] == 'choice':
            return next((k for k, label in opt['choices'].items() if label == value), value)
        return value

    def show(self, app_key):
        self.current = app_key
        _, name, path, _, options = APP_BY_KEY[app_key]
        for child in self.form.winfo_children():
            child.destroy()
        self.vars = {}
        values = {**default_values(app_key), **self.settings.get(app_key, {})}

        ttk.Label(self.form, text=f'{name}  ({path})').grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 12))
        row = 1
        for opt in options:
            kind, value = opt['kind'], values[opt['key']]
            if kind == 'bool':
                var = tk.BooleanVar(value=value)
                widget = ttk.Checkbutton(self.form, text=opt['label'], variable=var)
                widget.grid(row=row, column=0, columnspan=2, sticky='w', pady=4)
            else:
                ttk.Label(self.form, text=opt['label']).grid(row=row, column=0, sticky='w', pady=4, padx=(0, 16))
                if kind == 'choice':
                    var = tk.StringVar(value=opt['choices'].get(value, value))
                    widget = ttk.Combobox(self.form, textvariable=var, values=list(opt['choices'].values()),
                                          state='readonly', width=20)
                elif kind == 'host':
                    var = tk.StringVar(value=value)
                    widget = ttk.Combobox(self.form, textvariable=var, values=HOSTS, width=20)
                else:
                    var = tk.StringVar(value=f'{value:g}')
                    widget = ttk.Spinbox(self.form, textvariable=var, from_=opt['low'], to=opt['high'],
                                         increment=opt['step'], width=10)
                    var.set(f'{value:g}') # Spinbox が from_ の値で上書きしないように
                widget.grid(row=row, column=1, sticky='w', pady=4)
                if kind == 'host':
                    row += 1
                    ttk.Label(self.form, text=HOST_HINT, foreground='#606060').grid(row=row, column=1, sticky='w')
            self.vars[opt['key']] = var
            row += 1

    def on_select(self, _event=None):
        selection = self.listbox.curselection()
        if selection:
            self.remember()
            self.show(APPS[selection[0]][0])

    def reset(self):
        self.settings.pop(self.current, None)
        self.save_settings()
        self.show(self.current)
        self.status.configure(text='初期値に戻しました')

    # ---- 起動 ----
    def collect(self):
        return {opt['key']: convert(opt, self.get(opt)) for opt in APP_BY_KEY[self.current][4]}

    def launch(self):
        if self.process is not None:
            return
        try:
            values = self.collect()
        except (ValueError, tk.TclError) as e:
            messagebox.showerror('ダッシュボード', str(e))
            return
        self.remember()
        self.save_settings()
        os.makedirs(os.path.dirname(ERROR_LOG_PATH), exist_ok=True)
        self.error_file = open(ERROR_LOG_PATH, 'w', encoding='utf-8')
        self.process = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), '--run', self.current,
             '--options', json.dumps(values)],
            cwd=ROOT, stderr=self.error_file, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        self.launch_button.state(['disabled'])
        self.status.configure(text=f'{APP_BY_KEY[self.current][1]} を起動中 (閉じると戻ります)')
        self.root.after(300, self.watch)

    def watch(self):
        code = self.process.poll()
        if code is None:
            self.root.after(300, self.watch)
            return
        self.process = None
        self.error_file.close()
        self.launch_button.state(['!disabled'])
        with open(ERROR_LOG_PATH, encoding='utf-8', errors='replace') as f:
            error = f.read().strip()
        if code != 0 or 'Traceback' in error:
            self.status.configure(text=f'エラーがありました (終了コード {code})')
            if error:
                tail = '\n'.join(error.splitlines()[-12:])
                messagebox.showerror('ダッシュボード', f'{tail}\n\n全文: {ERROR_LOG_PATH}')
        else:
            self.status.configure(text='終了しました')
        self.root.lift()

    def on_close(self):
        self.remember()
        self.save_settings()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='起動する GUI とオプションを選ぶ')
    parser.add_argument('--run', choices=list(APP_BY_KEY), help=argparse.SUPPRESS) # 内部で使う
    parser.add_argument('--options', default='{}', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.run:
        sys.argv = [APP_BY_KEY[args.run][2]]
        run_app(args.run, json.loads(args.options))
    else:
        Dashboard().run()
