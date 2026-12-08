"""ローマ字 → ひらがな の変換 (画面には依存しない。1文字ずつ打つ入力に使う)。

  convert(buffer) -> (かな, 残り)   打ち終わった分をかなにし、打ちかけのローマ字を残す
  flush(残り)     -> 文字           入力を区切る時の残りの扱い (n は「ん」、それ以外はそのまま)

ヘボン式と訓令式の両方を受け付ける。子音の連続は「っ」、小さい文字は x か l を前に付ける (xtu, xya)。
「ん」: n の次が子音なら ん。nn も ん。nn の次が母音か y なら、2つ目の n は次の音になる
(konnichiha → こんにちは、konna → こんな)。
"""
VOWELS = 'aiueo'


def _build_table():
    table = dict(zip(VOWELS, 'あいうえお'))
    # 子音 + a i u e o
    for consonant, kana in [
        ('k', 'かきくけこ'), ('s', 'さしすせそ'), ('t', 'たちつてと'), ('n', 'なにぬねの'),
        ('h', 'はひふへほ'), ('m', 'まみむめも'), ('r', 'らりるれろ'), ('g', 'がぎぐげご'),
        ('z', 'ざじずぜぞ'), ('d', 'だぢづでど'), ('b', 'ばびぶべぼ'), ('p', 'ぱぴぷぺぽ'),
    ]:
        table.update({consonant + v: k for v, k in zip(VOWELS, kana)})
    # 拗音: い段の文字 + ゃぃゅぇょ
    for prefix, base in [
        ('ky', 'き'), ('gy', 'ぎ'), ('sy', 'し'), ('zy', 'じ'), ('jy', 'じ'), ('ty', 'ち'),
        ('cy', 'ち'), ('dy', 'ぢ'), ('ny', 'に'), ('hy', 'ひ'), ('by', 'び'), ('py', 'ぴ'),
        ('my', 'み'), ('ry', 'り'), ('fy', 'ふ'),
    ]:
        table.update({prefix + v: base + s for v, s in zip(VOWELS, 'ゃぃゅぇょ')})
    # ヘボン式の しゃ・ちゃ・じゃ
    for prefix, base in [('sh', 'し'), ('ch', 'ち'), ('j', 'じ')]:
        table.update({prefix + v: base + s for v, s in zip('aueo', ['ゃ', 'ゅ', 'ぇ', 'ょ'])})
        table[prefix + 'i'] = base
    # 小さい文字
    for head in 'xl':
        table.update({head + v: k for v, k in zip(VOWELS, 'ぁぃぅぇぉ')})
        table.update({head + 'ya': 'ゃ', head + 'yu': 'ゅ', head + 'yo': 'ょ',
                      head + 'tu': 'っ', head + 'tsu': 'っ', head + 'wa': 'ゎ'})
    table.update({
        'ya': 'や', 'yu': 'ゆ', 'ye': 'いぇ', 'yo': 'よ',
        'wa': 'わ', 'wi': 'うぃ', 'we': 'うぇ', 'wo': 'を',
        'fa': 'ふぁ', 'fi': 'ふぃ', 'fu': 'ふ', 'fe': 'ふぇ', 'fo': 'ふぉ',
        'va': 'ゔぁ', 'vi': 'ゔぃ', 'vu': 'ゔ', 've': 'ゔぇ', 'vo': 'ゔぉ',
        'tsa': 'つぁ', 'tsi': 'つぃ', 'tsu': 'つ', 'tse': 'つぇ', 'tso': 'つぉ',
        'thi': 'てぃ', 'dhi': 'でぃ', 'dhu': 'でゅ',
    })
    return table


TABLE = _build_table()
# 打ちかけとして残してよい文字列 (どれかのつづりの途中)
PREFIXES = {key[:i] for key in TABLE for i in range(1, len(key))} | {'tc'}


def convert(buffer):
    kana = ''
    while buffer:
        head, second = buffer[0], buffer[1:2]
        if head == 'n' and second == 'n':
            if len(buffer) == 2:
                break # 次の文字で 2つ目の n の扱いが決まる
            kana += 'ん'
            third = buffer[2]
            buffer = buffer[1:] if third in VOWELS or third == 'y' else buffer[2:]
            continue
        if head == 'n' and second and second not in VOWELS and second != 'y':
            kana += 'ん'
            buffer = buffer[1:]
            continue
        # 促音: 子音の連続 (kk, tt …) と tch
        if (head == second and head not in VOWELS + 'n' and head.isalpha()) or buffer.startswith('tch'):
            kana += 'っ'
            buffer = buffer[1:]
            continue
        match = next((buffer[:i] for i in range(1, len(buffer) + 1) if buffer[:i] in TABLE), None)
        if match:
            kana += TABLE[match]
            buffer = buffer[len(match):]
        elif buffer in PREFIXES:
            break
        else:
            kana += head # かなにならない文字はそのまま
            buffer = buffer[1:]
    return kana, buffer


def flush(rest):
    return 'ん' if rest in ('n', 'nn') else rest
