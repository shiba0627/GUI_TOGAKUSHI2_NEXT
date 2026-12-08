"""視線(マウスカーソル)の注視でアルファベットを入力する GUI。

main.py と同じ入力体験:
  - ボタンを HOVER_TIME 秒見つめると確定する。注視中は黒枠になり、カーソルの横に進捗円を描く
  - 確定したボタンは水色の枠になる
main.py との違い:
  - 確定後に視線がボタンから外れると通常表示に戻り、同じ文字を続けて入力できる (例: "LL")
  - ボタン画像は起動時に PIL で描く (img/ の矢印ボタンと同じデザイン: 角丸・太枠・白文字)

注視中の視線のぶれ対策 (--assist で選ぶ。比較用に none もある):
  grow: 見つめている間ボタンをだんだん大きく描き、大きくなった範囲も「見ている」とみなす
  lock: 見つめている間、ボタンの少し外に出たカーソルをボタンの内側に引き戻す
        (LOCK_ESCAPE_RATIO より遠くへ視線が飛んだら離したとみなす)
  確定できずに終わった注視は「中断」として出力ファイルに記録する (方式の比較用)

キーの並び (--layout): abc (ABC順) / qwerty (パソコンのキーボードと同じ並び)

実行: uv run python apps/text/alphabet.py [--layout abc|qwerty] [--assist grow|lock|none]
"""
import argparse
import ctypes
import os
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont, ImageTk

# ==== 定数設定 ====
HOVER_TIME = 0.8#確定までの時間 [s] (main.py と同じ)

# 大きさは基準画面での値を、実際の画面サイズに合わせて拡大縮小して使う (main.py と同じ方式)
REF_WIDTH, REF_HEIGHT = 1920, 1057 # 基準画面(最大化時のキャンバス)サイズ [px]
ARC_RADIUS_REF  = 30  # 基準画面での進捗円の半径 [px]
ARC_OFFSET_REF  = 40  # 基準画面でのカーソルから進捗円までの距離 [px]
TEXT_FONT_REF   = 72  # 基準画面での入力欄の文字サイズ [px]

TEXT_AREA_RATIO = 0.16 # 画面上部の入力欄の高さ (画面高さに対する比)
KEY_GAP_RATIO   = 0.10 # キーの間隔 (1マスの大きさに対する比)
KEY_LAYOUTS = ('abc', 'qwerty')
KEY_LAYOUT = 'abc'     # 英字の並び。起動時の --layout で変えられる

# ---- 視線のぶれ対策 ----
ASSIST_MODES = ('grow', 'lock', 'none')
ASSIST_MODE = 'grow'    # 既定の方式。起動時の --assist で変えられる
GROW_MAX_SCALE = 2   # grow: 確定直前のボタンの大きさ (元の何倍か)
GROW_STEPS = 6          # grow: 大きくする段階の数 (段階ごとに画像を作るので多すぎると重い)
GROW_FULL_AT = 0.5      # grow: 確定時間のこの割合で最大の大きさになる (早めに大きくして、注視の途中のぶれも許す)
LOCK_ESCAPE_RATIO = 0.3 # lock: ボタンからこの距離(ボタン短辺に対する比)以内ならカーソルを引き戻す。より遠ければ離したとみなす
LOCK_MARGIN_RATIO = 0.1 # lock: 引き戻す位置 (ボタンの縁からこの比だけ内側)
# ---- 考えるボタン (選ぶと、もう一度選ぶまで他のキーがすべて無効) ----
ENABLE_PAUSE = True     # 考えるボタンを出すか
RESUME_HOVER_TIME = 1.5 # [再開] の確定時間 [s]。考えている間に視線が通っただけで再開しないよう長めにする
PAUSE_COLOR    = '#2f4f4f'
RESUME_COLOR   = '#c71585'
DISABLED_COLOR = '#c0c0c0' # 無効なキーの色
PAUSE_ASPECT   = 1.5       # 入力欄の右に置く時の、ボタンの横幅 (高さの何倍か)
PAUSE_CMD, RESUME_CMD = ('pause',), ('resume',)

ABORT_MIN_RATIO = 0.5   # 中断の集計: HOVER_TIME のこの割合以上見つめてから外れたものを「ぶれによる中断」と数える
                        # (それより短いものは、キーの上を視線が通り過ぎただけとみなす)

# ボタンの見た目 (img/*.png を測った値: 枠の太さ 8%、角丸の半径 20%)
BORDER_RATIO = 0.08
CORNER_RATIO = 0.20
ATTENTION_COLOR = '#000000' # 注視中の枠
ACTIVE_COLOR    = '#00ffff' # 確定後の枠

LETTER_COLOR = '#0000ff' # 文字キー (img/back.png と同じ青)
SPACE_COLOR  = '#960096' # img/cw.png と同じ紫
DELETE_COLOR = '#ffa500' # img/stop.png と同じオレンジ
CLEAR_COLOR  = '#ff0000' # img/forward.png と同じ赤
SAVE_COLOR   = '#008000'

FONT_DIR = os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts')
LETTER_FONTS = ('arialbd.ttf', 'meiryob.ttc', 'YuGothB.ttc')
LABEL_FONTS  = ('meiryob.ttc', 'YuGothB.ttc', 'msgothic.ttc') # 日本語ラベル用

# キー配置: (表示文字, コマンド, 色, 横幅[マス])
SPACE, DELETE, CLEAR, SAVE = 'SPACE', 'DELETE', 'CLEAR', 'SAVE'
LETTER_ROWS = {
    'abc':    ('ABCDEFGH', 'IJKLMNOP', 'QRSTUVWX', 'YZ'),
    'qwerty': ('QWERTYUIOP', 'ASDFGHJKL', 'ZXCVBNM'),
}
LAYOUT_COLS = {'abc': 8, 'qwerty': 10} # 1行のマス数


def letter_rows(command=lambda c: c):
    """KEY_LAYOUT の並びの英字キー (行のリスト)。command: 英字 → そのキーのコマンド"""
    return [[(c, command(c), LETTER_COLOR, 1) for c in row] for row in LETTER_ROWS[KEY_LAYOUT]]


def alphabet_layout():
    """アルファベット入力の画面: (行のリスト, 1行のマス数)"""
    rows = letter_rows()
    if KEY_LAYOUT == 'qwerty':
        rows[1].insert(0, 0.5) # 実物のキーボードのように段をずらす (数値は、そのマス数だけ空ける)
        rows[2].insert(0, 1.5)
        rows.append([('スペース', SPACE,  SPACE_COLOR,  4),
                     ('1字消す',  DELETE, DELETE_COLOR, 2),
                     ('全部消す', CLEAR,  CLEAR_COLOR,  2),
                     ('保存',     SAVE,   SAVE_COLOR,   2)])
    else:
        rows[3] += [('スペース', SPACE,  SPACE_COLOR,  2),
                    ('1字消す',  DELETE, DELETE_COLOR, 1),
                    ('全部消す', CLEAR,  CLEAR_COLOR,  1),
                    ('保存',     SAVE,   SAVE_COLOR,   2)]
    return rows, LAYOUT_COLS[KEY_LAYOUT]


# ==== ボタン画像の生成 ====
@lru_cache(maxsize=256) # フォントファイルの読み込みは遅いので使い回す
def load_font(candidates, size):
    for name in candidates:
        try:
            return ImageFont.truetype(os.path.join(FONT_DIR, name), size)
        except OSError:
            continue
    return ImageFont.load_default()


@lru_cache(maxsize=1024) # 画面を切り替えても同じキーは作り直さない
def make_key_image(label, color, size, border_color=None, text_ratio=0.30):
    """img/ の矢印ボタンと同じデザインのキー画像 (RGBA) を作る。
    border_color を指定すると、その色の太枠を付ける(注視中・確定後)。
    text_ratio: 2文字以上のラベルの最大の文字サイズ (キーの短辺に対する比)。入りきらなければ小さくする"""
    w, h = size
    scale = 4 # 縮小前に大きく描いて縁をなめらかにする
    W, H = w * scale, h * scale
    side = min(W, H)
    radius = side * CORNER_RATIO
    border = side * BORDER_RATIO

    im = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    if border_color:
        draw.rounded_rectangle((0, 0, W - 1, H - 1), radius=radius, fill=border_color)
        draw.rounded_rectangle((border, border, W - 1 - border, H - 1 - border),
                               radius=max(radius - border, 0), fill=color)
    else:
        draw.rounded_rectangle((0, 0, W - 1, H - 1), radius=radius, fill=color)

    # 文字: 1文字のキーは大きく、それ以外は枠に収まる大きさに
    if len(label) == 1:
        font = load_font(LETTER_FONTS if label.isascii() else LABEL_FONTS, int(side * 0.62))
    else:
        inner_w = W - 2 * border - side * 0.12
        font_size = int(side * text_ratio)
        font = load_font(LABEL_FONTS, font_size)
        while font_size > 8 and draw.textlength(label, font=font) > inner_w:
            font_size -= 4
            font = load_font(LABEL_FONTS, font_size)
    draw.text((W / 2, H / 2), label, font=font, fill='white', anchor='mm')

    return im.reduce(scale) # 整数分の1への縮小 (平均を取るので縁がなめらか。LANCZOS より速い)


# ==== ボタンクラス (main.py の makeButton と同じ注視判定 + ぶれ対策) ====
class KeyButton:
    def __init__(self, canvas, label, color, area, cmd, arc_radius, arc_offset, text_ratio=0.30):
        self.canvas = canvas
        self.size = (int(area[2] - area[0]), int(area[3] - area[1]))
        self._image_args = (label, color)
        self._text_ratio = text_ratio
        self._imgs = {} # (枠の色, 拡大段階) -> PhotoImage。枠付き・拡大した画像は初めて使う時に作る
        self.img = self._image(None, 0)
        self.area = area
        self.center = ((area[0] + area[2]) / 2, (area[1] + area[3]) / 2)
        self.label = label
        self.cmd = cmd
        self.stay_time  = HOVER_TIME # 滞留時間
        self.enter_time = None
        self.clicked    = False # 確定済み(視線が外れるまで再確定しない)
        self.grow_step  = 0     # grow: 今の拡大段階 (0 = 元の大きさ)
        self.arc_id     = None
        self.arc_radius = arc_radius
        self.arc_offset = arc_offset
        self.image_id = canvas.create_image(*self.center, image=self.img, anchor='center')
        self.current_img = self.img

    # ---- 画像 ----
    def _scale(self, step):
        return 1 + (GROW_MAX_SCALE - 1) * step / GROW_STEPS

    def _image(self, border_color, step):
        key = (border_color, step)
        if key not in self._imgs:
            s = self._scale(step)
            size = (round(self.size[0] * s), round(self.size[1] * s))
            self._imgs[key] = ImageTk.PhotoImage(
                make_key_image(*self._image_args, size, border_color, self._text_ratio))
        return self._imgs[key]

    @property
    def img_attention(self):
        return self._image(ATTENTION_COLOR, self.grow_step)

    @property
    def img_active(self):
        return self._image(ACTIVE_COLOR, 0)

    def _set_image(self, img):
        if self.current_img is not img:
            self.current_img = img
            self.canvas.itemconfig(self.image_id, image=img)

    def _delete_arc(self):
        if self.arc_id:
            self.canvas.delete(self.arc_id)
            self.arc_id = None

    # ---- 当たり判定 ----
    def contains(self, x, y):
        """元の大きさのボタンの中か"""
        x1, y1, x2, y2 = self.area
        return x1 <= x <= x2 and y1 <= y <= y2

    def hit_area(self):
        """今「見ている」とみなす範囲。grow で注視中は大きくなった分も含む"""
        if self.grow_step == 0:
            return self.area
        s = self._scale(self.grow_step)
        hw, hh = self.size[0] * s / 2, self.size[1] * s / 2
        cx, cy = self.center
        return (cx - hw, cy - hh, cx + hw, cy + hh)

    def _hit(self, x, y):
        x1, y1, x2, y2 = self.hit_area()
        return x1 <= x <= x2 and y1 <= y <= y2

    def _distance(self, x, y):
        """ボタン(元の大きさ)の縁からの距離。中なら 0"""
        x1, y1, x2, y2 = self.area
        dx = max(x1 - x, 0, x - x2)
        dy = max(y1 - y, 0, y - y2)
        return (dx * dx + dy * dy) ** 0.5

    def _pull_back(self, x, y):
        """lock: カーソルをボタンの少し内側に引き戻し、その位置を返す"""
        m = min(self.size) * LOCK_MARGIN_RATIO
        x1, y1, x2, y2 = self.area
        nx = min(max(x, x1 + m), x2 - m)
        ny = min(max(y, y1 + m), y2 - m)
        self.warp_cursor(nx, ny)
        return nx, ny

    def warp_cursor(self, x, y):
        """実際のマウスカーソルをキャンバス上の (x, y) に動かす (Windows)"""
        ctypes.windll.user32.SetCursorPos(round(self.canvas.winfo_rootx() + x),
                                          round(self.canvas.winfo_rooty() + y))

    # ---- 状態 ----
    def reset(self):
        self.enter_time = None
        self.clicked = False
        self.grow_step = 0
        self._delete_arc()
        self._set_image(self.img)

    def wait_for_leave(self):
        """視線が一度外れるまで確定しない (画面切替直後の誤入力防止)"""
        self.reset()
        self.clicked = True

    def destroy(self):
        self._delete_arc()
        self.canvas.delete(self.image_id)

    def set_active(self):
        # grow: 確定後も大きいまま。視線が大きい範囲から出た時に元に戻す
        # (すぐ縮めると、はみ出していた視線の下の隣のキーが反応し始めてしまう)
        self.enter_time = None
        self.clicked = True
        self._delete_arc()
        self._set_image(self._image(ACTIVE_COLOR, self.grow_step))

    def set_enabled(self, enabled):
        """無効にすると灰色で表示する (判定は呼ぶ側で止める)"""
        self.reset()
        if not enabled:
            if ('disabled', 0) not in self._imgs:
                label = self._image_args[0]
                self._imgs[('disabled', 0)] = ImageTk.PhotoImage(
                    make_key_image(label, DISABLED_COLOR, self.size, None, self._text_ratio))
            self._set_image(self._imgs[('disabled', 0)])

    def holds_gaze(self):
        """視線を持っているか (注視中、または grow で大きいまま確定待ちの状態)"""
        return self.enter_time is not None or (self.clicked and self.grow_step > 0)

    def draw_arc(self, x, y, percent):
        r = self.arc_radius
        coords = (x - r, y - r, x + r, y + r)
        extent = -percent * 3.6
        if self.arc_id:
            self.canvas.coords(self.arc_id, *coords)
            self.canvas.itemconfig(self.arc_id, extent=extent)
        else:
            self.arc_id = self.canvas.create_arc(
                *coords, start=90, extent=extent, style='pieslice',
                outline='white', fill='black'
            )

    def update(self, cursor_x, cursor_y):
        """確定した時だけ cmd を返す"""
        dwelling = self.enter_time is not None
        inside = self._hit(cursor_x, cursor_y)

        # lock: 注視中に少しはみ出したカーソルは引き戻して、見続けているとみなす
        if (dwelling and not inside and ASSIST_MODE == 'lock'
                and self._distance(cursor_x, cursor_y) <= min(self.size) * LOCK_ESCAPE_RATIO):
            cursor_x, cursor_y = self._pull_back(cursor_x, cursor_y)
            inside = True

        if not inside:
            # 視線が外れたら通常表示に戻す (確定済みでも解除して、同じキーを再入力できるようにする)
            if self.clicked or dwelling or self.arc_id:
                self.reset()
            return None

        if self.clicked: # 確定済みのキーを見続けても連続入力しない
            return None

        now = time.time()
        if not dwelling:
            self.enter_time = now
            self.canvas.tag_raise(self.image_id) # 大きくなっても隣のキーの上に描く
        elapsed = now - self.enter_time
        progress = min(elapsed / self.stay_time, 1.0)
        if ASSIST_MODE == 'grow':
            self.grow_step = round(min(progress / GROW_FULL_AT, 1.0) * GROW_STEPS)
        self._set_image(self.img_attention)
        self.draw_arc(cursor_x + self.arc_offset, cursor_y, progress * 100)
        if elapsed >= self.stay_time:
            self.set_active()
            return self.cmd
        return None


def update_keys(buttons, x, y):
    """全キーの注視判定を1回分進める。戻り値: (確定した cmd か None, 中断した注視 (ラベル, 見つめた秒) か None)
    視線を持っているキーがあれば、そのキーを優先する (大きくなったキーの下に隣のキーがあっても、隣は反応しない)"""
    owner = next((b for b in buttons if b.holds_gaze()), None)
    abort = None
    if owner is not None:
        was_dwelling = owner.enter_time is not None
        elapsed = time.time() - owner.enter_time if was_dwelling else 0
        cmd = owner.update(x, y)
        if cmd or owner.holds_gaze():
            return cmd, None
        if was_dwelling:
            abort = (owner.label, elapsed) # 確定前に外れた
    for b in buttons:
        if b is owner:
            continue
        cmd = b.update(x, y)
        if cmd:
            return cmd, abort
    return None, abort


class KeyPad:
    """キャンバスの決まった領域に KeyButton を格子状に並べ、画面ごとに並べ替える。

    layout: 行のリスト。各行は キー または None(空きマス) または 数値(そのマス数だけ空ける) のリスト。
      キー = (表示, コマンド, 色, 横幅[マス]) に、省略可能な {'text_ratio': .., 'stay_time': ..} を5番目に付けられる
    画面を切り替えた直後に視線の先にあるキーは、視線が一度外れるまで確定しない (誤入力防止)。"""

    def __init__(self, canvas, region, arc_radius, arc_offset, cursor, pause_area=None):
        self.canvas = canvas
        self.region = region # (x1, y1, x2, y2)
        self.arc_radius = arc_radius
        self.arc_offset = arc_offset
        self.cursor = cursor # () -> (x, y) キャンバス上のカーソル位置
        self.buttons = []
        self.after_show = None # 画面を並べ替えた後に呼ぶ関数 (メッセージを前面に出すなど)
        # 考えるボタン: 画面を並べ替えても残る。paused の間は、このボタンだけが反応する
        self.paused = False
        self.pause_area = pause_area if ENABLE_PAUSE else None
        self.pause_button = None
        if self.pause_area:
            self._make_pause_button()

    def _make_pause_button(self):
        if self.pause_button:
            self.pause_button.destroy()
        label, color, cmd = (('再開', RESUME_COLOR, RESUME_CMD) if self.paused
                             else ('考える', PAUSE_COLOR, PAUSE_CMD))
        self.pause_button = KeyButton(self.canvas, label, color, self.pause_area, cmd,
                                      self.arc_radius, self.arc_offset, 0.40)
        if self.paused:
            self.pause_button.stay_time = RESUME_HOVER_TIME

    def set_paused(self, paused):
        self.paused = paused
        cx, cy = self.cursor()
        for b in self.buttons:
            b.set_enabled(not paused)
            if not paused and b.contains(cx, cy):
                b.wait_for_leave()
        self._make_pause_button()
        self.pause_button.wait_for_leave() # 切り替えた直後に、同じボタンがもう一度確定しないように

    def clear(self):
        for b in self.buttons:
            b.destroy()
        self.buttons = []

    def show(self, layout, cols, rows, square=True):
        self.clear()
        rx1, ry1, rx2, ry2 = self.region
        avail_w, avail_h = rx2 - rx1, ry2 - ry1
        cell_w, cell_h = avail_w / cols, avail_h / rows
        if square:
            cell_w = cell_h = min(cell_w, cell_h)
        gap = min(cell_w, cell_h) * KEY_GAP_RATIO
        x0 = rx1 + (avail_w - cell_w * cols) / 2
        y0 = ry1 + (avail_h - cell_h * rows) / 2

        cx, cy = self.cursor()
        for r, row in enumerate(layout):
            col = 0
            for entry in row:
                if entry is None or isinstance(entry, (int, float)):
                    col += 1 if entry is None else entry
                    continue
                label, cmd, color, span, *opt = entry
                opt = opt[0] if opt else {}
                area = (x0 + col * cell_w + gap / 2, y0 + r * cell_h + gap / 2,
                        x0 + (col + span) * cell_w - gap / 2, y0 + (r + 1) * cell_h - gap / 2)
                button = KeyButton(self.canvas, label, color, area, cmd, self.arc_radius, self.arc_offset,
                                   opt.get('text_ratio', 0.30))
                if 'stay_time' in opt:
                    button.stay_time = opt['stay_time']
                if button.contains(cx, cy):
                    button.wait_for_leave() # 切替直後に視線の先にあるキーは、一度外れるまで確定しない
                if self.paused:
                    button.set_enabled(False)
                self.buttons.append(button)
                col += span
        if self.after_show:
            self.after_show()

    def update(self, x, y):
        """戻り値は update_keys と同じ: (確定した cmd か None, 中断した注視か None)
        考えるボタンの確定は PAUSE_CMD / RESUME_CMD で返す (切り替えはここで済ませる。呼ぶ側は記録だけ)"""
        if self.pause_button is None:
            return update_keys(self.buttons, x, y)
        keys = [self.pause_button] if self.paused else [self.pause_button, *self.buttons]
        cmd, abort = update_keys(keys, x, y)
        if cmd in (PAUSE_CMD, RESUME_CMD):
            self.set_paused(cmd == PAUSE_CMD)
        return cmd, abort


def parse_assist_mode(parser=None):
    """起動時の引数 (--assist, --layout と、parser に足した引数) を読み、定数に設定する。引数全体を返す"""
    global ASSIST_MODE, KEY_LAYOUT
    parser = parser or argparse.ArgumentParser()
    parser.add_argument('--layout', choices=KEY_LAYOUTS, default=KEY_LAYOUT,
                        help='英字キーの並び (abc: ABC順 / qwerty: キーボードと同じ)')
    parser.add_argument('--assist', choices=ASSIST_MODES, default=ASSIST_MODE,
                        help='注視中の視線のぶれ対策 (grow: ボタンを大きくする / lock: カーソルを引き戻す / none: なし)')
    args = parser.parse_args()
    ASSIST_MODE = args.assist
    KEY_LAYOUT = args.layout
    return args


def write_assist_summary(f, confirmed, aborts, settings):
    """出力ファイルの先頭に、入力の設定 (settings)、ぶれ対策の方式と、確定・中断の回数を書く"""
    threshold = HOVER_TIME * ABORT_MIN_RATIO
    shaky = [a for a in aborts if a[2] >= threshold]
    f.write(f'# {settings}\n')
    f.write(f'# ぶれ対策: {ASSIST_MODE} (確定時間 {HOVER_TIME}s)\n')
    f.write(f'# 確定 {confirmed} 回 / ぶれによる中断 {len(shaky)} 回 '
            f'({threshold * 1000:.0f}ms 以上見つめてから外れたもの。通り過ぎただけのもの {len(aborts) - len(shaky)} 回は除く)\n\n')


def write_abort_log(f, aborts):
    f.write('\n# 中断した注視 (時刻 キー 見つめた時間)\n')
    for t, label, elapsed in aborts:
        f.write(f'{t} {label} {elapsed * 1000:.0f}ms\n')


# ==== GUIアプリ ====
class AlphabetApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(f'アルファベット入力 (ぶれ対策: {ASSIST_MODE})')
        self.root.state('zoomed')
        self.root.update_idletasks()
        self.width  = self.root.winfo_width()
        self.height = self.root.winfo_height()
        scale = min(self.width / REF_WIDTH, self.height / REF_HEIGHT)
        arc_radius = round(ARC_RADIUS_REF * scale)
        arc_offset = round(ARC_OFFSET_REF * scale)

        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.canvas = tk.Canvas(self.root, width=self.width, height=self.height, highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)

        self.text = ''
        self.log = [] # (時刻, コマンド)
        self.aborts = [] # (時刻, キー, 見つめた秒) 確定前に視線が外れた注視
        self.saved_texts = []
        self.message_job = None
        self.output_path = None # 最初の書き出し時に決める

        # ---- 入力欄 (画面上部) ----
        text_h = self.height * TEXT_AREA_RATIO
        pad = text_h * 0.12
        pause_w = (text_h - 2 * pad) * PAUSE_ASPECT
        pause_area = (self.width - pad - pause_w, pad, self.width - pad, text_h - pad)
        self.text_box = (pad, pad, (pause_area[0] if ENABLE_PAUSE else self.width) - pad, text_h - pad)
        self.canvas.create_rectangle(*self.text_box, fill='white', outline='black', width=max(2, round(4 * scale)))
        self.text_font = tkfont.Font(family='Arial', size=-round(TEXT_FONT_REF * scale), weight='bold')
        self.text_id = self.canvas.create_text(
            self.text_box[0] + pad, (self.text_box[1] + self.text_box[3]) / 2,
            text='', font=self.text_font, anchor='w', fill='black'
        )
        self.message_id = self.canvas.create_text(
            self.text_box[2] - pad, (self.text_box[1] + self.text_box[3]) / 2,
            text='', font=('Meiryo', -round(36 * scale), 'bold'), anchor='e', fill=SAVE_COLOR
        )

        # ---- キー (残りの領域に正方形のマスで並べ、中央寄せ) と、右上の考えるボタン ----
        self.pad = KeyPad(self.canvas, (0, text_h, self.width, self.height), arc_radius, arc_offset,
                          self.cursor, pause_area=pause_area)
        layout, cols = alphabet_layout()
        self.pad.show(layout, cols, len(layout))

        self.update_text()
        self.check_cursor()

    def cursor(self):
        return (self.root.winfo_pointerx() - self.root.winfo_rootx(),
                self.root.winfo_pointery() - self.root.winfo_rooty())

    # ---- 入力処理 ----
    def handle(self, cmd):
        if cmd in (PAUSE_CMD, RESUME_CMD): # 考えるボタン: 記録するだけ
            self.log.append((datetime.now(), cmd[0]))
            return
        self.log.append((datetime.now(), cmd))
        if cmd == SPACE:
            self.text += ' '
        elif cmd == DELETE:
            self.text = self.text[:-1]
        elif cmd == CLEAR:
            self.text = ''
        elif cmd == SAVE:
            self.save_text()
        else:
            self.text += cmd
        self.update_text()

    def update_text(self):
        """入力欄に表示。入りきらない時は末尾(入力中の側)を見せる"""
        shown = self.text + '_'
        max_w = (self.text_box[2] - self.text_box[0]) * 0.80 # 右端はメッセージ表示用に空ける
        if self.text_font.measure(shown) > max_w:
            while shown and self.text_font.measure('…' + shown) > max_w:
                shown = shown[1:]
            shown = '…' + shown
        self.canvas.itemconfig(self.text_id, text=shown)

    def show_message(self, text, ms=1500):
        self.canvas.itemconfig(self.message_id, text=text)
        if self.message_job:
            self.root.after_cancel(self.message_job)
        self.message_job = self.root.after(ms, lambda: self.canvas.itemconfig(self.message_id, text=''))

    def save_text(self):
        if not self.text:
            self.show_message('文字がありません')
            return
        self.saved_texts.append((datetime.now(), self.text))
        self.text = ''
        self.write_output()
        self.show_message('保存しました')

    # ---- 注視の監視 (main.py と同じ 20ms 周期) ----
    def check_cursor(self):
        x, y = self.cursor()
        cmd, abort = self.pad.update(x, y)
        if abort:
            self.aborts.append((datetime.now(), *abort))
        if cmd:
            self.handle(cmd)
        self.root.after(20, self.check_cursor)

    # ---- 出力 ----
    def write_output(self):
        """保存した文章と入力ログを output/alphabet_<起動時刻>.txt に書く (保存のたびに上書き)"""
        os.makedirs('output', exist_ok=True)
        if self.output_path is None:
            stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            self.output_path = os.path.join('output', f'alphabet_{stamp}.txt')
        with open(self.output_path, 'w', encoding='utf-8') as f:
            write_assist_summary(f, len(self.log), self.aborts, f'キーの並び: {KEY_LAYOUT}')
            f.write('# 保存した文章\n')
            for t, text in self.saved_texts:
                f.write(f'{t} {text}\n')
            if self.text:
                f.write(f'# 未保存の入力 (終了時)\n{self.text}\n')
            f.write('\n# 入力ログ\n')
            for t, cmd in self.log:
                f.write(f'{t} {cmd}\n')
            write_abort_log(f, self.aborts)

    def on_close(self):
        if self.log or self.aborts:
            self.write_output()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == '__main__':
    parse_assist_mode()
    AlphabetApp().run()
