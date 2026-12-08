"""SKK 辞書を使った、ひらがな → 漢字の変換候補検索 (ネット接続不要)。

辞書ファイル: dict/SKK-JISYO.L (EUC-JP)
  入手: https://raw.githubusercontent.com/skk-dev/dict/master/SKK-JISYO.L を dict/ に保存
  ライセンスは GPL のため、リポジトリには含めない (.gitignore 済み)

変換は「読み全体を1語として」引く。文は単語ごとに変換する。
  - 送りなし: 「きょう」→ 今日, 京, 教 …
  - 送りあり: 「たべる」→ 食べる (辞書の「たべr /食べ/」+ 送り仮名「る」)
"""
import os

# dict/ はリポジトリ直下 (このファイルは apps/text/ にある)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_PATH = os.path.join(ROOT, 'dict', 'SKK-JISYO.L')

# 送り仮名の先頭文字 → SKK の送りローマ字
_OKURI = {}
for _letter, _kana in [
    ('k', 'かきくけこ'), ('g', 'がぎぐげご'), ('s', 'さしすせそ'), ('z', 'ざじずぜぞ'),
    ('t', 'たちつてとっ'), ('d', 'だぢづでど'), ('n', 'なにぬねのん'), ('h', 'はひふへほ'),
    ('b', 'ばびぶべぼ'), ('p', 'ぱぴぷぺぽ'), ('m', 'まみむめも'), ('y', 'やゆよゃゅょ'),
    ('r', 'らりるれろ'), ('w', 'わを'),
]:
    for _k in _kana:
        _OKURI[_k] = _letter
for _k, _letter in zip('あいうえお', 'aiueo'):
    _OKURI[_k] = _letter


def to_katakana(text):
    return ''.join(chr(ord(c) + 0x60) if 'ぁ' <= c <= 'ゖ' else c for c in text)


class SkkDict:
    def __init__(self, path=DEFAULT_PATH):
        self.entries = {} # 読み(送りありは末尾にローマ字1文字) -> [候補]
        with open(path, encoding='euc_jp', errors='ignore') as f:
            for line in f:
                if line.startswith(';'):
                    continue
                reading, sep, rest = line.partition(' /')
                if not sep:
                    continue
                cands = []
                for c in rest.rstrip('/\n').split('/'):
                    c = c.split(';', 1)[0] # 注釈を除く
                    if c and not c.startswith('('): # Lisp 式の候補は使わない
                        cands.append(c)
                if cands:
                    self.entries[reading] = cands

    def candidates(self, reading, limit=100):
        """読みの変換候補 (重複なし)。送りなし → 送りあり(語幹が長い順) の順に並べる"""
        result = list(self.entries.get(reading, []))
        # 送り仮名は3文字まで (「おも|った」「たべ|られる」)。長くすると「く|るまいす」の様な誤候補が出る
        for i in range(len(reading) - 1, max(len(reading) - 4, 0), -1):
            stem, okuri = reading[:i], reading[i:]
            letter = _OKURI.get(okuri[0])
            if letter:
                result += [c + okuri for c in self.entries.get(stem + letter, [])]
        seen = set()
        unique = [c for c in result if not (c in seen or seen.add(c))]
        return unique[:limit]
