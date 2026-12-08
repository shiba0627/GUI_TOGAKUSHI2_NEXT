# Eye-Controlled-GUI

視線（マウスカーソル）でボタンを見つめて操作する GUI 集です。
ボタンを一定時間見つめると確定します。見つめている間はボタンが黒枠になり、カーソルの横に進捗の円が出ます。

確定までの時間は、`main.py` が 0.3 秒、文字入力とメーラーが 0.8 秒です（それぞれ `main.py`、`alphabet.py` の `HOVER_TIME`）。

## 準備

[uv](https://docs.astral.sh/uv/) を使います（Python 3.10）。依存ライブラリは初回実行時に自動で入ります。

```powershell
uv sync
```

どのアプリも、**リポジトリ直下で実行**してください（画像を `./img` から読むため）。

### 漢字変換の辞書（初回のみ・japanese.py と mailer.py で使う）

SKK 辞書をダウンロードして `dict/` に置いてください。ネット接続なしで変換できます。
辞書は GPL ライセンスのため、リポジトリには含めていません（`.gitignore` 済み）。

```powershell
mkdir dict
curl -L -o dict/SKK-JISYO.L https://raw.githubusercontent.com/skk-dev/dict/master/SKK-JISYO.L
```

## ダッシュボード

起動するアプリとオプションを、マウスで選べる画面です（支援者が操作します）。

```powershell
uv run python dashboard.py
```

1. 左の一覧からアプリを選びます。
2. 右でオプションを変えて `起動` を押します。
3. アプリを閉じると、ダッシュボードに戻ります。エラーで終了したときは内容を表示します（全文は `output/dashboard_error.log`）。

| アプリ | 選べるオプション |
| --- | --- |
| 全アプリ | 確定までの時間 |
| 車いす操作 | ボタンの大きさ、接続先 |
| 自動走行（2種） | 接続先 |
| アルファベット・日本語・メール | キーの並び、ぶれ対策の方式・倍率・引き戻す範囲、考えるボタンの有無、再開の確定時間 |
| 日本語・メール | 日本語の入力方法（2段階 / ローマ字） |
| メール | 練習モード、`送信する` の確定時間 |
| デモ | ボタンの大きさ |

- 初期値は、各ファイルに書かれている定数です。ファイルを書き換えると、ダッシュボードの初期値も変わります。
- 変えた値は `dashboard_settings.json`（`.gitignore` 済み）に保存され、次回も使います。`初期値に戻す` で、選んでいるアプリの設定を消せます。
- 設定が効くのはダッシュボードから起動したときだけです。下の各アプリを直接起動するときは、ファイルの値が使われます。
- **メールの練習モードは、最初はオン**（送信しない）です。オフにすると実際に送信し、**オフの状態も次回まで残ります**。

## フォルダ構成

ルートにある Python は `dashboard.py` だけです。アプリは `apps/` にまとめています。

```text
dashboard.py              起動するアプリとオプションを選ぶ
apps/
  wheelchair/             車いす操作と、その通信なしデモ
  auto/                   自動走行付きの操作画面
  text/                   文字入力とメール
  tasks/                  数字消し・アンケート
img/                      画像
dict/                     漢字変換の辞書（各自ダウンロード）
output/                   結果の保存先
cpp/                      C++ (Qt) 版の検討資料と試作（cpp/README.md）
mail_config.json          メールの設定（各自作成）
```

## アプリ

| ファイル | 内容 |
| --- | --- |
| `apps/wheelchair/main.py` | 電動車いす（TOGAKUSHI2）の操作画面 |
| `apps/text/alphabet.py` | アルファベット入力 |
| `apps/text/japanese.py` | 日本語入力（ひらがな＋漢字変換） |
| `apps/text/mailer.py` | メールを書いて送る（送信専用・Gmail） |
| `apps/auto/main.py`, `apps/auto/main_split.py` | 自動走行（出入口の通過）付きの操作画面。1画面版と画面分割版 |
| `apps/tasks/n1.py`, `n2.py`, `n3.py` | 数字消し（数字の配置が違う3パターン） |
| `apps/tasks/q1.py` | アンケート（最新版） |
| `apps/tasks/q2.py`, `test.py` | アンケートの別版（質問・出力形式が違う） |
| `apps/wheelchair/demo.py` | 通信なしで操作ボタンの動きだけ見せるデモ |
| `apps/tasks/new.py` | 操作画面と速度設定画面の試作（未完成・通信なし） |

ダッシュボードを使わずに直接起動するときは、リポジトリ直下で `uv run python <ファイルのパス>` を実行します（`new.py` はダッシュボードにないので、この方法で起動します）。

ほかの Python ファイルは、上のアプリが読み込んで使う部品です（単体では起動しません）。

| ファイル | 役割 | 使うアプリ |
| --- | --- | --- |
| `apps/text/alphabet.py` | 見つめて確定するボタン・キーの配置・考えるボタン・ぶれ対策（アプリも兼ねる） | `japanese.py`, `mailer.py` |
| `apps/text/japanese.py` | かな入力と漢字変換（アプリも兼ねる） | `mailer.py` |
| `apps/text/romaji.py` | ローマ字をかなにする | `japanese.py`, `mailer.py` |
| `apps/text/skk_dict.py` | 辞書を引く | `japanese.py`, `mailer.py` |
| `apps/text/mail_send.py` | メールの組み立てと送信 | `mailer.py` |
| `apps/tasks/base.py` | 画像の読み込みなど | 数字消し・アンケート・`new.py` |
| `apps/auto/door_auto_client.py` | 自動走行の通信 | `apps/auto/` の2つ |

互いに読み込むファイルは、同じフォルダに置いてください。

### main.py（車いす操作）

```powershell
uv run python apps/wheelchair/main.py
```

- 前進・後退・左右旋回・停止の5ボタン。確定したコマンドを 20ms ごとに UDP で車いすへ送ります。
- 車いすから障害物の情報を受け取り、その方向のボタンをロックします（ロック中のボタンを使っていたら停止に切り替え）。
- 車いすのカメラ映像を背景に表示します。
- 接続先は冒頭の `SERVER_HOST` で切り替えます（有線 / 無線）。ポートは制御 `12345`、映像 `12346`。
- ボタンの大きさは画面サイズに合わせて自動で変わります（基準: 1920×1057 で `BUTTON_SIZE_REF` px）。

### apps/auto/（自動走行付きの操作画面）

```powershell
uv run python apps/auto/main.py         # 1画面版
uv run python apps/auto/main_split.py   # 画面分割版（操作画面と自動走行画面を切り替える）
```

接続先 `SERVER_HOST` と確定時間 `HOVER_TIME` は、2つのファイルで違う値になっています。使う前に確認してください。

### alphabet.py（アルファベット入力）

```powershell
uv run python apps/text/alphabet.py                    # ABC順
uv run python apps/text/alphabet.py --layout qwerty    # パソコンのキーボードと同じ並び
```

- A〜Z とスペース・1字消す・全部消す・保存を1画面に並べています。
- 確定したキーは、視線が一度外れると元に戻るので、同じ文字を続けて入力できます（例: `LL`）。

### japanese.py（日本語入力）

```powershell
uv run python apps/text/japanese.py
```

1. 行（あ・か・さ…）を選ぶ → 2. その行の文字を選ぶ、の2段階で1文字入力します。
   - `が/ぱ`: 最後の文字に濁点・半濁点を付ける（押すたびに か→が→か、は→ば→ぱ→は）
   - `小`: 最後の文字を小さくする（つ⇔っ、よ⇔ょ など）
   - わ行には ー、。？！ もあります。
2. 入力中のひらがな（青字・下線）は `変換` で漢字にできます。候補を選ぶと確定（黒字）します。変換は単語ごとです。
3. 画面が切り替わった直後は、視線が一度ボタンから外れるまで確定しません（誤入力防止）。

#### ローマ字入力

2段階の代わりに、英字キーボードでローマ字を打つ方式も選べます。

```powershell
uv run python apps/text/japanese.py --input romaji                   # ABC順のキー
uv run python apps/text/japanese.py --input romaji --layout qwerty   # QWERTY配列
```

- ヘボン式と訓令式のどちらでも打てます（`shi` / `si`、`tsu` / `tu`、`ja` / `zya` など）。
- `っ` は子音を2回（`kitte` → きって）、小さい文字は `x` か `l` を前に付けます（`xtu`、`xa`）。
- `ん` は `nn`、または後ろに子音が続けば `n` 1回です（`konnichiha` → こんにちは）。
- 打ちかけのローマ字は入力中の文字の後ろに表示します。`1字消す` はローマ字から消します。残った `n` は、`変換` や `保存` の時に `ん` になります。
- キーの数が多いので、**1つのキーは2段階入力より小さくなります**。1920×1057 の画面でのキーの短辺は、おおよそ次のとおりです。

| 画面 | 2段階 | ローマ字 QWERTY | ローマ字 ABC順 |
| --- | --- | --- | --- |
| 日本語入力 | 266px | 172px | 159px |
| メールの書く画面 | 202px | 152px | 121px |

### mailer.py（メール）

```powershell
uv run python apps/text/mailer.py --dry-run   # 練習モード: 実際には送らず output/ に .eml で保存
uv run python apps/text/mailer.py             # 送信モード
```

1. **宛先を選ぶ**: 設定ファイルに登録した連絡先をボタンで選びます（メールアドレスを視線で打つ必要はありません）。
2. **書く**: 日本語入力と同じキーで件名・本文を書きます。`--input romaji` と `--layout qwerty` も使えます。
   - `定型文`: 登録した文（「ありがとうございます。」など）をボタン1つで入れる
   - `件名/本文`: 入力する欄を切り替える（最初は本文）
   - `改行`、`完了`（確認画面へ）
3. **確認**: 宛先・件名・本文を見て `送信する`。取り消せない操作なので、**`送信する` だけは 2 秒見つめないと確定しません**（`mailer.py` の `SEND_HOVER_TIME`）。
4. 送信に失敗したとき（インターネットにつながっていない等）は理由を表示し、下書きを残したまま確認画面に戻ります。

`--dry-run` は `mail_config.json` が無くても見本の設定で起動できるので、操作の練習や実験に使えます。
書く画面には、日本語入力にある `全部消す` はありません。

送信モードを使うには、下の準備が必要です。

#### アプリ パスワードとは

`mail_config.json` の `app_password` に入れるのは、**Gmail にログインする普段のパスワードではありません**。
アプリがメールを送るために Google が発行する、16 文字の専用パスワードです。普段のパスワードを入れても送信できません。

#### 作り方

1. 送信に使う Google アカウントの[セキュリティ設定](https://myaccount.google.com/security)で、**2 段階認証**を有効にします（有効でないとアプリ パスワードは作れません）。
2. [アプリ パスワード](https://myaccount.google.com/apppasswords)を開きます。
3. 名前（例: `視線メーラー`）を入れて「作成」を押します。
4. 表示された 16 文字（`abcd efgh ijkl mnop` の形）をコピーします。**表示されるのは一度だけ**です。控え損ねたら、削除して作り直します。

#### 設定ファイルに書く

`mail_config.example.json` をコピーして `mail_config.json` を作り、送信元・アプリ パスワード・連絡先・定型文を書きます。

```powershell
copy mail_config.example.json mail_config.json
```

```json
"sender": {
  "name": "表示される差出人名",
  "address": "送信に使うアドレス@gmail.com",
  "app_password": "abcd efgh ijkl mnop"
}
```

`app_password` の空白は、入ったままでも構いません。書いたら、まず自分宛てに送って確かめてください。

#### パスワードの扱い

- アプリ パスワードを知っている人は、そのアカウントからメールを送れます。チャット・メール・Issue などに貼らないでください。
- `mail_config.json` はリポジトリに入りません（`.gitignore` 済み）。見本の `mail_config.example.json` はコミットされるので、**本物のパスワードを書かないでください**。
- 複数人で使う PC では、普段使いではなく実験用の Gmail アカウントを使ってください。
- 漏れた可能性があるときや、使わなくなったときは、[アプリ パスワード](https://myaccount.google.com/apppasswords)の画面で削除すると無効になります。

#### うまくいかないとき

| 症状 | 確認すること |
| --- | --- |
| アプリ パスワードの画面が使えない | 2 段階認証が有効か。学校や会社のアカウントは、管理者の設定で作れないことがあります（個人の Gmail を使う） |
| 画面に「ログインできません」と出る | `address` と `app_password` が同じアカウントのものか。普段のパスワードを入れていないか |
| 画面に「インターネットに接続できません」と出る | ネット接続。車いすの無線（TOGAKUSHI2）につないでいると、外に出られないことがあります |

### 考えるボタン（alphabet.py / japanese.py / mailer.py）

考えている間や、書いた文を読み返している間に、視線の先のキーが入力されないようにするボタンです。画面の右上にあります。

- `考える` を選ぶと、ほかのキーがすべて灰色になり、見つめても反応しません（メールの `送信する` も含みます）。
- `再開` を選ぶと元に戻ります。入力中の文字と画面はそのままです。
- 考えている間に視線が通っただけで再開しないように、**`再開` は 1.5 秒見つめないと確定しません**（`alphabet.py` の `RESUME_HOVER_TIME`）。

出力ファイルの入力ログには、`pause` / `resume` と時刻が記録されます。

### 視線のぶれ対策（alphabet.py / japanese.py / mailer.py）

見つめている途中で視線が少しボタンの外へぶれても、入力が途切れないようにする仕組みです。起動時に方式を選べます。

```powershell
uv run python apps/text/alphabet.py --assist grow   # ボタンを大きくする（既定）
uv run python apps/text/alphabet.py --assist lock   # カーソルを引き戻す
uv run python apps/text/alphabet.py --assist none   # 対策なし（比較用）
```

| 方式 | 動き |
| --- | --- |
| `grow` | 見つめている間ボタンを大きく描き（最大 `GROW_MAX_SCALE` 倍。今は 2 倍）、大きくなった範囲も「見ている」とみなす。確定後も、視線がその範囲から出るまで隣のキーは反応しない |
| `lock` | ボタンの少し外（ボタンの大きさの 30% 以内）に出たカーソルを、ボタンの内側へ引き戻す。それより遠くへ視線が飛んだら離したとみなす |
| `none` | 対策なし |

調整用の値は `alphabet.py` の冒頭にあります（`GROW_MAX_SCALE`、`GROW_FULL_AT`、`LOCK_ESCAPE_RATIO` など）。

## 出力ファイル

結果は `output/` に保存されます（`.gitignore` 済み）。

| アプリ | ファイル | 内容 |
| --- | --- | --- |
| `main.py` | `mainLOG_<日時>.txt` | 確定したコマンドと時刻（終了時に保存） |
| `alphabet.py` | `alphabet_<日時>.txt` | 保存した文章・入力ログ・中断した注視 |
| `japanese.py` | `japanese_<日時>.txt` | 同上 |
| `mailer.py` | `mail_<日時>.txt` | 送ったメール（成功・失敗）・操作ログ・中断した注視 |
| `mailer.py --dry-run` | `mail_dryrun_<日時>.eml` | 送るはずだったメール（メールソフトで開ける） |
| `n1.py`〜`n3.py` | `number1_result_<日時>.txt` など | 数字消しの結果 |
| `q1.py` | `question_result_<日時>.txt` | アンケートの回答 |
| `q2.py`, `test.py` | `result_<日時>.txt` | アンケートの回答 |

`alphabet_*.txt` / `japanese_*.txt` / `mail_*.txt` の先頭には、入力方法やキーの並び、ぶれ対策の方式と、確定・中断の回数が入ります。方式の比較に使えます。

```text
# 入力方法: romaji / キーの並び: qwerty
# ぶれ対策: grow (確定時間 0.8s)
# 確定 9 回 / ぶれによる中断 0 回 (400ms 以上見つめてから外れたもの。通り過ぎただけのもの 0 回は除く)
```
