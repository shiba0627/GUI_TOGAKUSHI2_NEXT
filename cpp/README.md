# 操縦 GUI の Qt (C++) 化 — 検討資料

対象は車いす操作画面 [apps/wheelchair/main.py](../apps/wheelchair/main.py) です。**Qt 版はまだ実装していません。**
このフォルダの `cpp.slnx` / `cpp/` は、画像を並べるだけの試作です。

## 結論

- 同じ見た目・同じ操作で作れます。
- 映像の表示と UDP 通信は Qt だけで足ります。**OpenCV は不要です。**
- ビルドは CMake にします。今の `.vcxproj` は Visual Studio 2026 と Qt VS Tools 拡張が前提なので、置き換えます。

| 得られること | 引き受けること |
| --- | --- |
| Python の入っていない PC に配れる（フォルダごとコピー） | ビルド環境（Visual Studio と Qt）が必要 |
| 画面の描画と通信を1つの枠組みで書ける | 同じ操縦画面を Python と C++ の2つで保守する（どちらかをやめるまで） |
| | 車いすを動かすプログラムが変わるので、実機で確認し直す |

見た目と操作を保つことだけが目的なら、今の Python 版で足ります。配布のしやすさや、今後 Qt で広げたい理由がある場合に実装する価値があります。

自動走行（`apps/auto/`）と文字入力は対象外で、Python のままです。

## 再現する仕様

実装したら、この一覧と照らし合わせて確認します（値は 2026-12-08 時点の `main.py`）。

### 配置と見た目

- ウィンドウは最大化。背景は薄い灰色。
- 倍率は `min(幅/1920, 高さ/1057)`。ボタンは正方形で、一辺は 300px × 倍率。
- ボタンの中心（画面の幅・高さに対する比）

| コマンド | ボタン | 中心 (x, y) | 画像 |
| --- | --- | --- | --- |
| `w` | 前進 | 2/4, 1/6 | `forward` |
| `a` | 左旋回 | 1/4, 3/6 | `ccw` |
| `d` | 右旋回 | 3/4, 3/6 | `cw` |
| `s` | 停止 | 2/4, 3/6 | `stop` |
| `z` | 後退 | 2/4, 5/6 | `back` |

- 画像は4状態：通常 `name.png`、注視中 `name_attention.png`、確定 `name_active.png`、ロック `name_lock.png`
- 進捗の円：カーソルの右 40px × 倍率の位置、半径 30px × 倍率。12時の位置から時計回りに増える扇形（黒、白い縁）

### 注視の判定

- 20ms ごとにカーソル位置を調べる。ボタンの範囲に **0.3 秒**（`HOVER_TIME`）続けてあれば確定。
- 確定前に外れたら、最初からやり直し。
- **確定したボタンは、視線が外れても確定表示のまま**。別のボタンが確定すると通常に戻る。同じボタンを見続けても何も起きない。
- ロック中のボタンは反応しない。
- 起動した時は、停止が確定した状態。

### 車いすとの通信

| 項目 | 内容 |
| --- | --- |
| 送信先 | `192.168.5.3`（無線）のポート `12345`。有線は `192.168.1.102` |
| 送る間隔 | 20ms ごとに、今のコマンドを送り続ける |
| 送る文字列 | `w` → `0.0, 0.11`　`z` → `0.0, -0.15`　`a` → `0.18, 0.0`　`d` → `-0.18, 0.0`　それ以外 → `0.0, 0.0` |
| 受信 | 送信と同じソケットで状態を受け取る。例：`{'obstacle_front': 1, 'robot_state': 'USER'}` |
| モード | `robot_state` が `USER` か `GAME` 以外（無い場合も含む）なら、ボタンに関係なく `0.0, 0.0` を送る。最初は `USER` |
| 障害物ロック | `obstacle_front` / `back` / `left` / `right` が 1 のボタン（`w` / `z` / `a` / `d`）をロック |
| 使用中の方向がロックされた時 | 停止に切り替える。ロックが解けても、元の方向には戻らない |
| 不正なデータ | 表示するだけで、受信は続ける |

### 映像とログ

- ポート `12346` で受信。1つの UDP パケット（最大 65536 バイト）が1枚の画像。
- 縦横比を保って画面いっぱいに拡大し、中央に、ボタンの後ろへ表示する。届かない間は最後の画像のまま。
- 視線で確定したコマンドを、時刻と一緒に記録し、終了時に `output/mainLOG_<日時>.txt` に保存する。起動時の停止と、ロックによる停止は記録しない。

## 構成案

```text
cpp/
  CMakeLists.txt
  src/
    main.cpp            起動引数を読み、画面を最大化して出す
    DriveWindow.h/.cpp  操作画面。1つの QWidget を自分で描く（映像・ボタン・進捗円）
    DwellButton.h/.cpp  注視の判定と状態（画面の部品ではない、ただのクラス）
    RobotLink.h/.cpp    UDP の送受信、JSON の解釈
```

- **ボタンに `QPushButton` は使いません。** クリックではなく注視で確定し、映像の上に重ねて描くため、`paintEvent` で描く方が今の Tkinter 版と同じ作りになります。
- 画像はリポジトリ直下の `img/` を Qt リソースとして exe に埋め込みます。`cpp/cpp/img/` の複製は不要になります（中身は同じです）。
- 接続先・確定時間・ボタンの大きさは起動引数（`--host` `--hover` `--size`）にします。定数のままだと、変えるたびにビルドし直しになります。
- ダッシュボードには、ビルド済みの exe を起動する項目（「車いす操作（Qt）」）を足し、同じ引数を渡します。

## 実装で注意する点

| 点 | 対処 |
| --- | --- |
| `QTimer` は標準では時間の精度が粗い | `Qt::PreciseTimer` を指定する（この PC で 20ms 指定が平均 20.0ms、最大 21ms） |
| マウスイベントは、視線入力のカーソル移動を取りこぼす可能性がある | Tkinter 版と同じく、タイマーで `QCursor::pos()` を読み、`mapFromGlobal` で変換する |
| 生成直後の `width()` は最大化後の大きさではない | ボタンの位置と大きさは `resizeEvent` で計算する |
| Windows の拡大率 | Qt の座標は拡大率を考慮した値。倍率の計算はそのまま使える。画像は `devicePixelRatio` に合わせて縮小するとぼやけない |
| 扇形の角度 | `drawPie` は 1/16 度単位。開始 `90 * 16`、角度は負（時計回り） |
| 受信する JSON がシングルクォートのことがある | `"` に置き換えてから `QJsonDocument` に渡す |
| 値が `true` の場合 | Python 版は `1` と同じ扱い。`QJsonValue::toInt()` は `true` を 1 にしないので、両方を調べる |
| 車いすが起動していないと、不達エラーが通知される | 無視してよい。受信は続けられる（確認済み） |
| 映像のデコード | まず画面と同じスレッドで作り、20ms の周期が乱れるなら別スレッドにする。たまった画像は最新の1枚だけ使う |
| ログの時刻 | `QDateTime` はミリ秒まで（Python 版はマイクロ秒まで） |

## 進め方

各段階で動作を確かめてから次に進みます。

| 段階 | 内容 | 確認方法 |
| --- | --- | --- |
| 1 | 画面の配置、画像、注視の判定、進捗円 | Python 版と並べて、画面写真と操作を比べる |
| 2 | コマンド送信、状態の受信、ロック | 車いすの代わりに応答する小さな Python スクリプトを作り、送る文字列を Python 版と比べる |
| 3 | 映像の表示、ログ | 同じスクリプトから画像を送る |
| 4 | 起動引数、ダッシュボードへの追加、配布フォルダ作り | Python の無い PC で起動する |
| 5 | 実機 | 車いすを浮かせるなど、動いても安全な状態から始める |

## 実装前に確認したいこと

車いす側のプログラムはこのリポジトリに無いため、次は分かりません。

1. 映像は何の形式で送られているか（JPEG なら Qt でそのまま表示できます）。
2. **GUI からの送信が止まった時（フリーズ、強制終了、通信切断）、車いすは自分で停止するか。** 停止しないなら、Qt 版に関係なく、車いす側の対策が必要です。
3. 車いすからの状態が届かなくなった時、今の GUI は最後のロック状態のまま操作を続けます。この動きでよいか。

## 環境構築（Windows 10 / 11 64-bit）

### 1. Visual Studio 2022

[Visual Studio 2022 Community](https://visualstudio.microsoft.com/ja/vs/) を入れ、インストーラーで **「C++ によるデスクトップ開発」** を選びます。コンパイラと CMake が一緒に入ります。

### 2. Qt

1. [Qt のオンラインインストーラー](https://www.qt.io/download-qt-installer-oss)を取得して実行します（Qt アカウントが必要です）。
2. **Qt 6.10.1 の「MSVC 2022 64-bit」** を選びます。インストール先は `C:\Qt` のままにします。
   MinGW 版は Visual Studio のコンパイラと組み合わせられません。

オープンソース版の Qt は LGPL v3（一部は GPL）です。研究室の外へ配る場合は、ライセンスの条件を確認してください。

### 3. 環境の確認

リポジトリの外に空のフォルダを作り、次の2つのファイルを置きます。

`CMakeLists.txt`

```cmake
cmake_minimum_required(VERSION 3.21)
project(qt_check LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
find_package(Qt6 6.5 REQUIRED COMPONENTS Widgets Network)
qt_standard_project_setup()
qt_add_executable(qt_check WIN32 main.cpp)
target_link_libraries(qt_check PRIVATE Qt6::Widgets Qt6::Network)
```

`main.cpp`

```cpp
#include <QApplication>
#include <QLabel>

int main(int argc, char* argv[])
{
    QApplication app(argc, argv);
    QLabel label(QStringLiteral("Qt %1 OK").arg(qVersion()));
    label.setAlignment(Qt::AlignCenter);
    label.resize(400, 200);
    label.show();
    return app.exec();
}
```

スタートメニューの **「Developer PowerShell for VS 2022」** を開き、そのフォルダに移動して実行します（普通の PowerShell では `cmake` が見つかりません）。

```powershell
cmake -S . -B build -G "Visual Studio 17 2022" -A x64 -DCMAKE_PREFIX_PATH=C:/Qt/6.10.1/msvc2022_64
cmake --build build --config Release
C:\Qt\6.10.1\msvc2022_64\bin\windeployqt.exe build\Release\qt_check.exe
.\build\Release\qt_check.exe
```

「Qt 6.10.1 OK」の小さな窓が出れば、準備は完了です。

- `windeployqt` は、実行に必要な Qt の DLL を exe の隣にコピーします。
- `Could NOT find WrapVulkanHeaders` という表示は、無視して構いません。

### 4. Qt 版を作った後のビルド（実装後に使います）

リポジトリ直下で実行します。

```powershell
cmake -S cpp -B cpp/build -G "Visual Studio 17 2022" -A x64 -DCMAKE_PREFIX_PATH=C:/Qt/6.10.1/msvc2022_64
cmake --build cpp/build --config Release
C:\Qt\6.10.1\msvc2022_64\bin\windeployqt.exe cpp\build\Release\togakushi_gui.exe
```

- Visual Studio で開発する場合は、環境変数 `CMAKE_PREFIX_PATH` に `C:\Qt\6.10.1\msvc2022_64` を設定してから、「フォルダーを開く」で `cpp` を開きます。
- 別の PC には `cpp\build\Release` フォルダごとコピーします。その PC で一度 `vc_redist.x64.exe`（`windeployqt` が同じフォルダに置きます）を実行してください。
- `cpp/build/` は `.gitignore` 済みです。

### うまくいかないとき

| 症状 | 確認すること |
| --- | --- |
| `cmake` が認識されない | 「Developer PowerShell for VS 2022」で実行しているか |
| `Could not find a package configuration file provided by "Qt6"` | `CMAKE_PREFIX_PATH` の場所とバージョンが、インストールした Qt と同じか |
| 起動時に DLL が無いと出る | `windeployqt` を実行したか |
| 設定を変えたのに反映されない、生成器が違うと出る | `build` フォルダを消してやり直す |
| 車いすからの映像や状態が受信できない | Windows ファイアウォールでこの exe の受信を許可したか（許可したネットワークの種類が、車いすの無線と合っているか） |

## 確認した範囲

Qt 6.10.1 (MSVC 64-bit)、Visual Studio 2022 が入っている PC で、2026-12-08 に確認しました。

- 確認した：環境確認の手順、`img/` の PNG をリソースから読むこと、Qt だけで JPEG を読むこと、`QUdpSocket` の送受信、相手がいない間も受信が続くこと、シングルクォートを置き換えた JSON の解釈、`windeployqt` で作ったフォルダからの起動
- 未確認：新しい PC への一からのインストール、Visual Studio の「フォルダーを開く」、Qt の入っていない PC への配布、拡大率が 100% 以外の画面、ファイアウォールの設定、実機
