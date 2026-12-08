
import os
import tkinter as tk
from PIL import Image, ImageTk
import time
import threading
import socket
import json
import cv2
import numpy as np
from datetime import datetime
# ==== 定数設定 ====
HOVER_TIME  = 0.3#確定までの時間

# 大きさは基準画面での値を、実際の画面サイズに合わせて拡大縮小して使う
REF_WIDTH, REF_HEIGHT = 1920, 1057 # 見た目の基準とした画面(最大化時のキャンバス)サイズ [px]
BUTTON_SIZE_REF = 300 # 基準画面でのボタン一辺 [px] (正方形)
ARC_RADIUS_REF  = 30  # 基準画面での進捗円の半径 [px]
ARC_OFFSET_REF  = 40  # 基準画面でのカーソルから進捗円までの距離 [px]

#SERVER_HOST = '192.168.1.102'#有線
SERVER_HOST = '192.168.5.3'#無線(TOGAKUSHI2)
#SERVER_HOST = '192.168.143.155'


# ポートを制御用と画像用に分離
CONTROL_PORT = 12345 # 制御・状態
IMAGE_PORT   = 12346 # 画像

# コマンド -> Joy相当の送信データ
CMD_MSG = {
    'w': "0.0, 0.11",
    'z': "0.0, -0.15",
    'a': "0.18, 0.0",
    'd': "-0.18, 0.0",
}
ZERO_MSG = "0.0, 0.0"

# 障害物フラグ -> ロックするコマンド
OBSTACLE_TO_CMD = (
    ('obstacle_front', 'w'), # 前進ボタン
    ('obstacle_back',  'z'), # 後退ボタン
    ('obstacle_left',  'a'), # 左回転(CCW)ボタン
    ('obstacle_right', 'd'), # 右回転(CW)ボタン
)

# ==== 画像パス ====
IMG_DIR = './img'
FORWARD, BACK, CW, CCW, STOP = [os.path.join(IMG_DIR, name) for name in
    ['forward.png', 'back.png', 'cw.png', 'ccw.png', 'stop.png']]
FORWARD_ACTIVE, BACK_ACTIVE, CW_ACTIVE, CCW_ACTIVE, STOP_ACTIVE = [p.replace('.png', '_active.png') for p in [FORWARD, BACK, CW, CCW, STOP]]
FORWARD_ATTENTION, BACK_ATTENTION, CW_ATTENTION, CCW_ATTENTION, STOP_ATTENTION = [p.replace('.png', '_attention.png') for p in [FORWARD, BACK, CW, CCW, STOP]]
FORWARD_LOCK, BACK_LOCK, CW_LOCK, CCW_LOCK, STOP_LOCK = [p.replace('.png', '_lock.png') for p in [FORWARD, BACK, CW, CCW, STOP]]


def load_photo(path, size):
    with Image.open(path) as im:
        return ImageTk.PhotoImage(im.resize(size))


# ==== ボタンクラス ====
class makeButton:
    def __init__(self, canvas, img_path, dark_path, lock_path, attention_path, area, cmd,
                 arc_radius=ARC_RADIUS_REF, arc_offset=ARC_OFFSET_REF):
        self.canvas = canvas
        size = (int(area[2] - area[0]), int(area[3] - area[1]))
        self.img           = load_photo(img_path, size)
        self.img_dark      = load_photo(dark_path, size)
        self.img_lock      = load_photo(lock_path, size)
        self.img_attention = load_photo(attention_path, size)
        self.area = area
        self.stay_time  = HOVER_TIME#滞留時間
        self.enter_time = None
        self.clicked    = False
        self.locked     = False # ロック状態を管理するフラグ
        self.arc_id     = None
        self.arc_radius = arc_radius
        self.arc_offset = arc_offset
        self.cmd        = cmd
        self.image_id = self.canvas.create_image(area[0], area[1], image=self.img, anchor="nw")
        self.current_img = self.img # 現在表示中の画像(変化時のみ itemconfig するため)

    def _set_image(self, img):
        if self.current_img is not img:
            self.current_img = img
            self.canvas.itemconfig(self.image_id, image=img)

    def _delete_arc(self):
        if self.arc_id:
            self.canvas.delete(self.arc_id)
            self.arc_id = None

    def lock(self):
        """ボタンをロック状態にする"""
        if not self.locked:
            self.locked = True
            self.reset() # 滞留中などの状態をクリア
            self._set_image(self.img_lock)

    def unlock(self):
        """ボタンのロックを解除する"""
        if self.locked:
            self.locked = False
            self.reset()

    def reset(self):
        self.enter_time = None
        self.clicked    = False
        # ロック中でなければ通常の画像に戻す
        if not self.locked:
            self._set_image(self.img)
        self._delete_arc()

    def set_dark_state(self):
        self.enter_time = None
        self.clicked = True
        self._delete_arc()
        self._set_image(self.img_dark)

    def draw_arc(self, x, y, percent):
        r = self.arc_radius
        coords = (x - r, y - r, x + r, y + r)
        extent = -percent * 3.6
        if self.arc_id:
            # 既存の円弧を再利用して更新
            self.canvas.coords(self.arc_id, *coords)
            self.canvas.itemconfig(self.arc_id, extent=extent)
        else:
            self.arc_id = self.canvas.create_arc(
                *coords,
                start=90, extent=extent, style='pieslice',
                outline='white', fill='black'
            )

    def update(self, cursor_x, cursor_y):
        # ロック中、またはクリック済みなら何もしない
        if self.locked or self.clicked:
            return None

        x1, y1, x2, y2 = self.area
        if x1 <= cursor_x <= x2 and y1 <= cursor_y <= y2:
            now = time.time()
            if self.enter_time is None:
                self.enter_time = now
            elapsed = now - self.enter_time
            percent = min(elapsed / self.stay_time * 100, 100)
            self.draw_arc(cursor_x + self.arc_offset, cursor_y, percent)
            self._set_image(self.img_attention)
            if elapsed >= self.stay_time:
                self.set_dark_state()
                return self.cmd
        elif self.enter_time is not None or self.arc_id or self.current_img is not self.img:
            # 既にリセット済みなら何もしない
            self.reset()
        return None

# ==== GUIアプリ ====
class GUIApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.state("zoomed")
        self.root.update_idletasks()
        self.width  = self.root.winfo_width()
        self.height = self.root.winfo_height()
        # 縦横で小さい方の倍率を使う(どの画面比でもボタンが重ならず、正方形を保つ)
        scale = min(self.width / REF_WIDTH, self.height / REF_HEIGHT)
        self.button_size = round(BUTTON_SIZE_REF * scale)
        self.arc_radius  = round(ARC_RADIUS_REF * scale)
        self.arc_offset  = round(ARC_OFFSET_REF * scale)
        self.log=[]
        self.running = True
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)#終了を検出
        self.canvas = tk.Canvas(self.root, width=self.width, height=self.height)
        self.canvas.pack(fill="both", expand=True)

        # 背景画像表示用のキャンバスアイテム
        self.tk_image = None # ガベージコレクション防止用
        self.latest_pil_image = None # 受信スレッドでリサイズ済みの最新画像(未表示のもの)
        self.frame_lock = threading.Lock()
        self.image_on_canvas = self.canvas.create_image(
            self.width / 2, self.height / 2, anchor='center'
        )

        button_list = [
            (FORWARD, FORWARD_ACTIVE, FORWARD_LOCK, FORWARD_ATTENTION, 2/4, 1/6, 'w'),
            (CCW, CCW_ACTIVE, CCW_LOCK, CCW_ATTENTION, 1/4, 3/6, 'a'),
            (CW, CW_ACTIVE, CW_LOCK, CW_ATTENTION, 3/4, 3/6, 'd'),
            (STOP, STOP_ACTIVE, STOP_LOCK, STOP_ATTENTION, 2/4, 3/6, 's'),
            (BACK, BACK_ACTIVE, BACK_LOCK, BACK_ATTENTION, 2/4, 5/6, 'z'),
        ]

        # ボタンをコマンド名で管理
        self.button_map = {}
        for img, dark, lock, attention, cx, cy, cmd in button_list:
            area = self.calc_area(cx * self.width, cy * self.height)
            button = makeButton(self.canvas, img, dark, lock, attention, area, cmd,
                                self.arc_radius, self.arc_offset)
            self.button_map[cmd] = button
        self.buttons = list(self.button_map.values())

        # 背景画像は常にボタンの背面(一度だけ設定すれば良い)
        self.canvas.lower(self.image_on_canvas)

        # 初期状態をSTOPに設定
        self.last_activated_button = self.button_map['s']
        self.last_activated_button.set_dark_state()
        self.last_sent_data = 's'

        # 制御用UDPソケット (受信スレッド開始前に bind しておく)
        self.control_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.control_sock.bind(('', 0))
        self.control_sock.settimeout(0.1)
        self.server_addr = (SERVER_HOST, CONTROL_PORT)

        # 画像用UDPソケット
        self.image_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.image_sock.bind(('0.0.0.0', IMAGE_PORT))
        self.image_sock.settimeout(1.0) # 1秒タイムアウト

        self.mode = 'USER'
        self.last_locked_cmds = frozenset() # 前回のロック状態(変化時のみGUI更新)

        # 制御データ受信用スレッド起動
        threading.Thread(target=self.receive_control_data, daemon=True).start()

        # 画像受信用スレッド起動
        threading.Thread(target=self.receive_image_data, daemon=True).start()

        self.check_cursor()

    def calc_area(self, cx, cy):
        half = self.button_size / 2
        return (cx - half, cy - half, cx + half, cy + half)

    def logger(self, cmd):
        if cmd is None:
            return
        now = datetime.now()
        self.log.append(str(now)+' ' +cmd)

    def update_lock_status(self, locked_cmds):
        """ボタンのロック状態をGUIに反映"""
        for cmd, button in self.button_map.items():
            if cmd in locked_cmds:
                button.lock()
            else:
                button.unlock()

        # 現在アクティブなボタンがロックされたら、STOP
        if self.last_activated_button and self.last_activated_button.locked:
            self.last_activated_button = self.button_map['s']
            self.last_activated_button.set_dark_state()
            self.last_sent_data = 's'

    def send_command(self, cmd):
        """Joy相当のデータをUDP送信"""
        if self.mode in ('USER', 'GAME'):
            msg = CMD_MSG.get(cmd, ZERO_MSG)
        else:
            msg = ZERO_MSG
        try:
            self.control_sock.sendto(msg.encode('utf-8'), self.server_addr)
        except Exception as e:
            print(f"[送信エラー] {e}")

    def receive_control_data(self):
        """サーバーからの制御データ(状態・障害物)受信"""
        while self.running:
            try:
                data, _ = self.control_sock.recvfrom(1024)
            except socket.timeout:
                continue
            except ConnectionResetError:
                # Windows: 相手ポート不達(ICMP)の通知。無視して受信を続ける
                continue
            except Exception as e:
                if not self.running:
                    break
                print(f"[制御受信エラー] {e}")
                continue

            try:
                # 受信データがシングルクォートの場合があるので、JSON用にダブルクォートに置換
                text = data.decode('utf-8')
                obstacle_data = json.loads(text.replace("'", '"'))
                print(obstacle_data)

                # 障害物データからロックするコマンドを作成
                locked = frozenset(cmd for key, cmd in OBSTACLE_TO_CMD
                                   if obstacle_data.get(key) == 1)

                mode = obstacle_data.get('robot_state')
                self.mode = mode if mode in ('USER', 'GAME') else 'HELPER'

                # ロック状態が変化した時だけGUIの更新を依頼
                if locked != self.last_locked_cmds:
                    self.last_locked_cmds = locked
                    self.root.after(0, self.update_lock_status, locked)

            except (json.JSONDecodeError, TypeError):
                # JSONとして解釈できない場合は、そのままログに表示
                print(f"[UDP応答] {data.decode('utf-8', errors='replace')}")
            except Exception as e:
                print(f"[制御受信エラー] {e}")

    def receive_image_data(self):
        """サーバーからの画像データ受信 (デコード・リサイズまでこのスレッドで行う)"""
        while self.running:
            try:
                # 65536 バイトのバッファでデータを受信
                data, _ = self.image_sock.recvfrom(65536)

                # 受信したバイトデータをOpenCVの画像形式(BGR)にデコード
                frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
                if frame is None:
                    continue

                # BGR -> RGB (拡大前の小さい画像で変換する)
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

                # キャンバスサイズに合うようにリサイズ (アスペクト比維持)
                # 線形補間: LANCZOS の約 1/20 の時間で済み、背景の映像では見た目はほぼ同じ
                img_h, img_w = rgb.shape[:2]
                ratio = min(self.width / img_w, self.height / img_h)
                new_size = (int(img_w * ratio), int(img_h * ratio))
                rgb = cv2.resize(rgb, new_size, interpolation=cv2.INTER_LINEAR)
                pil_img = Image.fromarray(rgb)

                with self.frame_lock:
                    self.latest_pil_image = pil_img

            except socket.timeout:
                # タイムアウトは正常（画像が来ていないだけ）
                continue
            except Exception as e:
                if not self.running:
                    break
                print(f"[画像受信エラー] {e}")

    def update_image_display(self):
        """新しいフレームが届いている時だけキャンバスの背景画像を更新する"""
        with self.frame_lock:
            pil_img = self.latest_pil_image
            self.latest_pil_image = None
        if pil_img is None:
            return

        try:
            # ★ self.tk_image に保持しないとガベージコレクションで消える
            self.tk_image = ImageTk.PhotoImage(image=pil_img)
            self.canvas.itemconfig(self.image_on_canvas, image=self.tk_image)
        except Exception as e:
            print(f"[画像表示エラー] {e}")

    def check_cursor(self):
        """マウス位置の定期監視"""
        x = self.root.winfo_pointerx() - self.root.winfo_rootx()
        y = self.root.winfo_pointery() - self.root.winfo_rooty()

        activated_button_this_frame = None
        for button in self.buttons:
            cmd = button.update(x, y)
            if cmd:
                activated_button_this_frame = button
                self.last_sent_data = cmd
                self.logger(cmd)

        if activated_button_this_frame and self.last_activated_button != activated_button_this_frame:
            if self.last_activated_button:
                self.last_activated_button.reset()
            self.last_activated_button = activated_button_this_frame

        # 常に self.last_sent_data に基づいてコマンドを送信
        self.send_command(self.last_sent_data)
        # 画像表示を更新
        self.update_image_display()

        self.root.after(20, self.check_cursor)

    def on_close(self):
        self.running = False
        self.save_log()
        for sock in (self.control_sock, self.image_sock):
            try:
                sock.close()
            except OSError:
                pass
        self.root.destroy()

    def save_log(self):
        if not self.log:
            return

        log_dir = "output"
        os.makedirs(log_dir, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filepath = os.path.join(log_dir, f"mainLOG_{timestamp}.txt")

        with open(filepath, "w", encoding="utf-8") as f:
            for line in self.log:
                f.write(line + "\n")

    def run(self):
        self.root.mainloop()

# ==== メイン ====
if __name__ == '__main__':
    GUIApp().run()
