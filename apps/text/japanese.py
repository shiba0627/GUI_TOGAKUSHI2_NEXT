"""視線(マウスカーソル)の注視で日本語を入力する GUI。

入力の流れ (2段階選択 + 漢字変換):
  1. 行を選ぶ画面: [あ][か][さ]… から行を選ぶ。ほかに が/ぱ(濁点・半濁点)・小・1字消す・変換・全部消す・保存
  2. 文字を選ぶ画面: 選んだ行の5文字 (例: か き く け こ) から1文字選ぶ → 1 の画面に戻る
  3. 「変換」: 入力中のひらがな(青字・下線)の変換候補を出す。候補を選ぶと確定(黒字)
     候補画面には ひらがなのまま / カタカナ / 前へ / 次へ / 戻る もある

ローマ字入力 (--input romaji): 1・2 の代わりに英字キーボードを出し、ローマ字で打つ (変換ルールは romaji.py)。
キーの並びは --layout abc|qwerty。打ちかけのローマ字は、入力中の文字の末尾に表示する。

注視の判定・ボタンの見た目は alphabet.py (= main.py と同じ入力体験) を使う。
画面が切り替わった直後は、視線が一度ボタンから外れるまで確定しない (誤入力防止)。
漢字変換は SKK 辞書 (skk_dict.py) を使う。ネット接続は不要。

視線のぶれ対策 (grow / lock / none) も alphabet.py と共通。
入力のしくみは JapaneseInput にまとめてあり、mailer.py でも使う。

実行: uv run python apps/text/japanese.py [--input kana|romaji] [--layout abc|qwerty] [--assist grow|lock|none]
"""
import argparse
import os
import threading
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime

import alphabet
import romaji
from alphabet import (KeyPad, parse_assist_mode, write_assist_summary, write_abort_log,
                      REF_WIDTH, REF_HEIGHT, ARC_RADIUS_REF, ARC_OFFSET_REF,
                      TEXT_FONT_REF, TEXT_AREA_RATIO, PAUSE_ASPECT,
                      LETTER_COLOR, SPACE_COLOR, DELETE_COLOR, CLEAR_COLOR, SAVE_COLOR)
from skk_dict import SkkDict, to_katakana

INPUT_METHODS = ('kana', 'romaji') # kana: 行 → 文字の2段階 / romaji: ローマ字
INPUT_METHOD = 'kana'              # 起動時の --input で変えられる

CONVERT_COLOR = SPACE_COLOR # 変換キー (紫)
MARK_COLOR    = '#008b8b'   # ゛゜・小 (青緑)
BACK_COLOR    = '#808080'   # 戻る (灰)
CAND_COLOR    = LETTER_COLOR
PENDING_COLOR = '#0000ff'   # 入力中(未変換)の文字色

ROW_COLS, ROW_ROWS   = 6, 3 # 行を選ぶ画面のマス
CHAR_COLS, CHAR_ROWS = 5, 3 # 文字を選ぶ画面のマス
CAND_COLS, CAND_ROWS = 5, 3 # 変換候補の画面のマス (候補は上2段)
CANDS_PER_PAGE = CAND_COLS * 2
CAND_TEXT_RATIO = 0.55 # 候補の文字サイズ (キーの短辺に対する比)。長い候補はキーに収まるよう小さくなる

# 各行の文字。None は空きマス。2段目は記号など
KANA_ROWS = {
    'あ': ['あいうえお'],
    'か': ['かきくけこ'],
    'さ': ['さしすせそ'],
    'た': ['たちつてと'],
    'な': ['なにぬねの'],
    'は': ['はひふへほ'],
    'ま': ['まみむめも'],
    'や': [['や', None, 'ゆ', None, 'よ']],
    'ら': ['らりるれろ'],
    'わ': [['わ', 'を', 'ん', 'ー', '、'], [None, '。', '？', '！', None]],
}

# ゛゜ キー: 押すたびに 清音 → 濁音 → 半濁音 → 清音 と切り替える
DAKUTEN_CYCLE = {}
for _seion, _daku in zip('かきくけこさしすせそたちつてとう', 'がぎぐげござじずぜぞだぢづでどゔ'):
    DAKUTEN_CYCLE[_seion] = _daku
    DAKUTEN_CYCLE[_daku] = _seion
for _seion, _daku, _handaku in zip('はひふへほ', 'ばびぶべぼ', 'ぱぴぷぺぽ'):
    DAKUTEN_CYCLE.update({_seion: _daku, _daku: _handaku, _handaku: _seion})

# 小 キー: 大きい文字 ⇔ 小さい文字
SMALL_TOGGLE = {}
for _big, _small in zip('あいうえおつやゆよわ', 'ぁぃぅぇぉっゃゅょゎ'):
    SMALL_TOGGLE[_big] = _small
    SMALL_TOGGLE[_small] = _big

# 行を選ぶ画面の かなキー (2段)。3段目の機能キーは使う側で決める
KANA_ROW_KEYS = [
    [(k, ('row', k), LETTER_COLOR, 1) for k in 'あかさたな'] + [('1字消す', ('delete',), DELETE_COLOR, 1)],
    [(k, ('row', k), LETTER_COLOR, 1) for k in 'はまやらわ'] + [('が/ぱ', ('dakuten',), MARK_COLOR, 1)],
]
SMALL_KEY   = ('小', ('small',), MARK_COLOR, 1)
CONVERT_KEY = ('変換', ('convert',), CONVERT_COLOR, 2)

# 日本語入力アプリの行を選ぶ画面: (表示, コマンド, 色, 横幅[マス])
ROW_LAYOUT = KANA_ROW_KEYS + [
    [SMALL_KEY, CONVERT_KEY, ('全部消す', ('clear',), CLEAR_COLOR, 1), ('保存', ('save',), SAVE_COLOR, 2)],
]


def _functions(convert_width):
    return [(CONVERT_KEY[0], CONVERT_KEY[1], CONVERT_KEY[2], convert_width),
            ('全部消す', ('clear',), CLEAR_COLOR, 2), ('保存', ('save',), SAVE_COLOR, 2)]


# ローマ字キーボードの機能キー (配列ごと。1字消す より後ろの分)
ROMAJI_FUNCTIONS = {'qwerty': _functions(3), 'abc': _functions(4)}


def romaji_layout(functions):
    """ローマ字入力の画面: (行のリスト, 1行のマス数)。functions は ROMAJI_FUNCTIONS の形"""
    rows = alphabet.letter_rows(lambda c: ('roman', c.lower()))
    marks = {c: (c, ('char', c), MARK_COLOR, 1) for c in 'ー、。？！'}
    layout = alphabet.KEY_LAYOUT
    if layout == 'qwerty':
        rows[1].append(marks['ー'])
        rows[2] += [marks[c] for c in '、。？']
        rows.append([marks['！'], ('1字消す', ('delete',), DELETE_COLOR, 2), *functions[layout]])
    else:
        rows[3] += [*marks.values(), ('1字消す', ('delete',), DELETE_COLOR, 1)]
        rows.append(list(functions[layout]))
    return rows, alphabet.LAYOUT_COLS[layout]


def parse_options(parser=None):
    """起動時の引数 (--input と alphabet の共通の引数) を読み、定数に設定する。引数全体を返す"""
    global INPUT_METHOD
    parser = parser or argparse.ArgumentParser()
    parser.add_argument('--input', choices=INPUT_METHODS, default=INPUT_METHOD,
                        help='日本語の入力方法 (kana: 行→文字の2段階 / romaji: ローマ字)')
    args = parse_assist_mode(parser)
    INPUT_METHOD = args.input
    return args


def input_settings():
    """出力ファイルに記録する入力の設定"""
    if INPUT_METHOD == 'romaji':
        return f'入力方法: romaji / キーの並び: {alphabet.KEY_LAYOUT}'
    return f'入力方法: {INPUT_METHOD}'


class JapaneseInput:
    """かな入力と漢字変換のしくみ (画面の並べ替えと入力中の文字の管理)。

    committed: 確定済みの文字 / pending: 入力中で未変換のひらがな / roman: 打ちかけのローマ字
    handle(cmd) は自分のコマンドなら処理して True、そうでなければ False を返す (使う側が処理する)。"""

    def __init__(self, pad, show_message, row_layout=ROW_LAYOUT, romaji_functions=ROMAJI_FUNCTIONS):
        self.pad = pad                   # alphabet.KeyPad
        self.show_message = show_message # (text, ms=1500) -> None。ms=None なら出し続ける
        self.row_layout = row_layout
        self.romaji_functions = romaji_functions
        self.committed = ''
        self.pending = ''
        self.roman = ''
        self.candidates = []
        self.cand_page = 0

        # 辞書は起動を待たせないよう裏で読む (約0.3秒)
        self.dictionary = None
        self.dict_error = None
        threading.Thread(target=self.load_dictionary, daemon=True).start()

    def load_dictionary(self):
        try:
            self.dictionary = SkkDict()
        except OSError as e:
            self.dict_error = e
            print(f'[辞書読み込みエラー] {e}\n  dict/SKK-JISYO.L を置いてください (skk_dict.py 参照)')

    # ---- 文字 ----
    @property
    def text(self):
        return self.committed + self.pending + romaji.flush(self.roman)

    @property
    def composing(self):
        """入力中として表示する文字 (かな + 打ちかけのローマ字)"""
        return self.pending + self.roman

    def settle(self):
        """打ちかけのローマ字を区切って、入力中のひらがなに入れる"""
        self.pending += romaji.flush(self.roman)
        self.roman = ''

    def set_text(self, text):
        """入力中の欄を切り替える時など。すべて確定済みとして入れる"""
        self.committed, self.pending, self.roman = text, '', ''

    def insert(self, text):
        """入力中のひらがなを確定してから text を足す (定型文・改行など)"""
        self.settle()
        self.committed += self.pending + text
        self.pending = ''

    # ---- 画面 ----
    def show_rows(self):
        """文字を打つ画面 (行を選ぶ画面、またはローマ字キーボード)"""
        if INPUT_METHOD == 'romaji':
            layout, cols = romaji_layout(self.romaji_functions)
            self.pad.show(layout, cols, len(layout))
        else:
            self.pad.show(self.row_layout, ROW_COLS, ROW_ROWS)

    def show_chars(self, row_key):
        layout = []
        for chars in KANA_ROWS[row_key]:
            layout.append([None if c is None else (c, ('char', c), LETTER_COLOR, 1) for c in chars])
        while len(layout) < CHAR_ROWS - 1:
            layout.append([])
        layout.append([None, None, ('戻る', ('back',), BACK_COLOR, 1)])
        self.pad.show(layout, CHAR_COLS, CHAR_ROWS)

    def show_candidates(self):
        start = self.cand_page * CANDS_PER_PAGE
        page = self.candidates[start:start + CANDS_PER_PAGE]
        big = {'text_ratio': CAND_TEXT_RATIO}
        layout = [
            [(c, ('cand', c), CAND_COLOR, 1, big) for c in page[:CAND_COLS]],
            [(c, ('cand', c), CAND_COLOR, 1, big) for c in page[CAND_COLS:]],
            [
                ('前へ', ('page', -1), BACK_COLOR, 1) if self.cand_page > 0 else None,
                ('次へ', ('page', 1), BACK_COLOR, 1) if start + CANDS_PER_PAGE < len(self.candidates) else None,
                ('ひらがな', ('cand', self.pending), MARK_COLOR, 1),
                ('カタカナ', ('cand', to_katakana(self.pending)), MARK_COLOR, 1),
                ('戻る', ('back',), BACK_COLOR, 1),
            ],
        ]
        self.pad.show(layout, CAND_COLS, CAND_ROWS, square=False)
        total_pages = max(1, -(-len(self.candidates) // CANDS_PER_PAGE))
        if self.candidates:
            self.show_message(f'候補 {self.cand_page + 1}/{total_pages}ページ', ms=None)
        else:
            self.show_message('候補がありません', ms=None)

    # ---- 入力処理 ----
    def handle(self, cmd):
        kind = cmd[0]
        if kind == 'row':
            self.show_chars(cmd[1])
        elif kind == 'roman': # ローマ字は同じ画面で打ち続ける
            kana, self.roman = romaji.convert(self.roman + cmd[1])
            self.pending += kana
        elif kind == 'char':
            self.settle()
            self.pending += cmd[1]
            if INPUT_METHOD == 'kana':
                self.show_rows()
        elif kind == 'back':
            self.show_message('')
            self.show_rows()
        elif kind == 'delete':
            if self.roman:
                self.roman = self.roman[:-1]
            elif self.pending:
                self.pending = self.pending[:-1]
            else:
                self.committed = self.committed[:-1]
        elif kind == 'clear':
            self.committed = self.pending = self.roman = ''
        elif kind == 'dakuten':
            self.change_last(DAKUTEN_CYCLE, '゛゜を付けられる文字がありません')
        elif kind == 'small':
            self.change_last(SMALL_TOGGLE, '小さくできる文字がありません')
        elif kind == 'convert':
            self.settle()
            self.start_convert()
        elif kind == 'page':
            self.cand_page += cmd[1]
            self.show_candidates()
        elif kind == 'cand':
            self.committed += cmd[1]
            self.pending = ''
            self.show_message('')
            self.show_rows()
        else:
            return False
        return True

    def change_last(self, table, error):
        if self.pending and self.pending[-1] in table:
            self.pending = self.pending[:-1] + table[self.pending[-1]]
        else:
            self.show_message(error)

    def start_convert(self):
        if not self.pending:
            self.show_message('変換する文字がありません')
            return
        if self.dictionary is None:
            self.show_message('辞書がありません' if self.dict_error else '辞書を読み込み中です')
            return
        self.candidates = self.dictionary.candidates(self.pending)
        self.cand_page = 0
        self.show_candidates()


class JapaneseApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(f'日本語入力 (ぶれ対策: {alphabet.ASSIST_MODE})')
        self.root.state('zoomed')
        self.root.update_idletasks()
        self.width  = self.root.winfo_width()
        self.height = self.root.winfo_height()
        scale = min(self.width / REF_WIDTH, self.height / REF_HEIGHT)

        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.canvas = tk.Canvas(self.root, width=self.width, height=self.height, highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)

        self.log = []       # (時刻, 操作)
        self.aborts = []    # (時刻, キー, 見つめた秒) 確定前に視線が外れた注視
        self.saved_texts = []
        self.output_path = None
        self.message_job = None

        # ---- 入力欄 (画面上部) ----
        self.text_h = self.height * TEXT_AREA_RATIO
        pad = self.text_h * 0.12
        self.text_pad = pad
        pause_w = (self.text_h - 2 * pad) * PAUSE_ASPECT
        pause_area = (self.width - pad - pause_w, pad, self.width - pad, self.text_h - pad)
        self.text_box = (pad, pad, (pause_area[0] if alphabet.ENABLE_PAUSE else self.width) - pad,
                         self.text_h - pad)
        self.canvas.create_rectangle(*self.text_box, fill='white', outline='black', width=max(2, round(4 * scale)))
        font_px = -round(TEXT_FONT_REF * scale)
        self.font_committed = tkfont.Font(family='Meiryo', size=font_px, weight='bold')
        self.font_pending   = tkfont.Font(family='Meiryo', size=font_px, weight='bold', underline=True)
        cy = (self.text_box[1] + self.text_box[3]) / 2
        self.committed_id = self.canvas.create_text(0, cy, text='', font=self.font_committed, anchor='w', fill='black')
        self.pending_id   = self.canvas.create_text(0, cy, text='', font=self.font_pending, anchor='w', fill=PENDING_COLOR)
        self.message_id = self.canvas.create_text(
            self.text_box[2] - pad, cy, text='',
            font=('Meiryo', -round(36 * scale), 'bold'), anchor='e', fill=SAVE_COLOR
        )

        # ---- キー (入力欄の下) ----
        self.pad = KeyPad(self.canvas, (0, self.text_h, self.width, self.height),
                          round(ARC_RADIUS_REF * scale), round(ARC_OFFSET_REF * scale), self.cursor,
                          pause_area=pause_area)
        self.pad.after_show = lambda: self.canvas.tag_raise(self.message_id)
        self.input = JapaneseInput(self.pad, self.show_message)

        self.input.show_rows()
        self.update_text()
        self.check_cursor()

    def cursor(self):
        return (self.root.winfo_pointerx() - self.root.winfo_rootx(),
                self.root.winfo_pointery() - self.root.winfo_rooty())

    # ---- 入力処理 ----
    def handle(self, cmd):
        self.log.append((datetime.now(), ':'.join(map(str, cmd))))
        if not self.input.handle(cmd) and cmd[0] == 'save':
            self.save_text()
        self.update_text()

    def save_text(self):
        text = self.input.text
        if not text:
            self.show_message('文字がありません')
            return
        self.saved_texts.append((datetime.now(), text))
        self.input.set_text('')
        self.write_output()
        self.show_message('保存しました')

    # ---- 表示 ----
    def update_text(self):
        """確定済み(黒)と入力中(青・下線)を並べて表示。入りきらない時は末尾側を見せる"""
        committed, pending = self.input.committed, self.input.composing + '_'
        max_w = (self.text_box[2] - self.text_box[0]) * 0.70 # 右側はメッセージ表示用に空ける
        width = lambda: self.font_committed.measure(committed) + self.font_pending.measure(pending)
        if width() > max_w:
            committed = '…' + committed
            while len(committed) > 1 and width() > max_w:
                committed = '…' + committed[2:]
            while width() > max_w and len(pending) > 1: # 入力中の文字だけで溢れる場合
                pending = pending[1:]
        x = self.text_box[0] + self.text_pad
        self.canvas.itemconfig(self.committed_id, text=committed)
        self.canvas.coords(self.committed_id, x, self.canvas.coords(self.committed_id)[1])
        x += self.font_committed.measure(committed)
        self.canvas.itemconfig(self.pending_id, text=pending)
        self.canvas.coords(self.pending_id, x, self.canvas.coords(self.pending_id)[1])

    def show_message(self, text, ms=1500):
        """入力欄の右端にメッセージを出す。ms=None なら消さずに出し続ける"""
        self.canvas.itemconfig(self.message_id, text=text)
        if self.message_job:
            self.root.after_cancel(self.message_job)
            self.message_job = None
        if ms is not None and text:
            self.message_job = self.root.after(ms, lambda: self.canvas.itemconfig(self.message_id, text=''))

    # ---- 注視の監視 (main.py と同じ 20ms 周期) ----
    def check_cursor(self):
        x, y = self.cursor()
        cmd, abort = self.pad.update(x, y)
        if abort:
            self.aborts.append((datetime.now(), *abort))
        if cmd:
            self.handle(cmd) # 画面が切り替わることがある
        self.root.after(20, self.check_cursor)

    # ---- 出力 ----
    def write_output(self):
        """保存した文章と入力ログを output/japanese_<起動時刻>.txt に書く (保存のたびに上書き)"""
        os.makedirs('output', exist_ok=True)
        if self.output_path is None:
            stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            self.output_path = os.path.join('output', f'japanese_{stamp}.txt')
        with open(self.output_path, 'w', encoding='utf-8') as f:
            write_assist_summary(f, len(self.log), self.aborts, input_settings())
            f.write('# 保存した文章\n')
            for t, text in self.saved_texts:
                f.write(f'{t} {text}\n')
            unsaved = self.input.text
            if unsaved:
                f.write(f'# 未保存の入力 (終了時)\n{unsaved}\n')
            f.write('\n# 入力ログ\n')
            for t, op in self.log:
                f.write(f'{t} {op}\n')
            write_abort_log(f, self.aborts)

    def on_close(self):
        if self.log or self.aborts:
            self.write_output()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == '__main__':
    parse_options()
    JapaneseApp().run()
