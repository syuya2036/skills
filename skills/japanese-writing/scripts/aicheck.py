#!/usr/bin/env python3
"""aicheck — 日本語の文章から「AIっぽさ」を機械的に検出する。

依存なし（標準ライブラリのみ）。形態素解析は使わず、文字種と表層パターンで判定する。
誤検出は前提。スコアは順位付けの道具であって、合否判定の権威ではない。

この検査器が見ているのは表層だけである。SKILL.md §4 の手動チェックは別に行う。
--selfcheck を付けると、手動チェックの候補を本文から抽出して未回答の一覧にする。

使い方:
    python3 aicheck.py FILE [FILE ...] --register standard
    cat draft.md | python3 aicheck.py - --register casual
    python3 aicheck.py draft.md --register academic --selfcheck
    python3 aicheck.py draft.md --register standard --json
    python3 aicheck.py draft.md --register standard --fail-over 20  # 超過で exit 1
    python3 aicheck.py --diff 推敲前.md 推敲後.md                     # 不変条件の検査
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import unicodedata
from dataclasses import dataclass, field

# ---------------------------------------------------------------- 語彙リスト
#
# リストは2層に分ける。
#   STRONG / PATTERNS … 辞書どおりの用法がまれ、または共起語まで一致するもの。減点する。
#   WEAK              … 辞書どおりの用法が普通にあるもの。0点で報告だけする（要目視）。
# 単語の表層一致だけでは動詞の比喩を判定できない、という評価結果に基づく分割である。

# 動詞の比喩。共起語まで見て、比喩以外の解釈が残らないものだけを減点する。
VERB_METAPHOR_PATTERNS: list[tuple[str, str]] = [
    (r"目[がは]滑", "目が滑る"),
    (r"(?:施策|訴求|コピー|言葉|メッセージ|表現|記事|話|提案|指摘)[^。]{0,10}[にがは]刺さ",
     "〜が刺さる"),
    (r"(?:設定|工夫|投資|習慣|対策|施策|経験|訓練|違い|構成|方式|手法|仕組み|ルール)"
     r"[^。]{0,12}効(?:く|い|きま)", "〜が効く"),
    (r"(?:バグ|不具合|課題|懸念|タスク|チケット|論点|問題|芽)[^。]{0,8}を潰",
     "〜を潰す"),
    (r"(?:通知|ビルド|サーバー?|プロセス|テスト|CI|画面|機能|アプリ|リンク|セッション|端末|"
     r"遅延|体験|性能|品質|可用性|スループット|パフォーマンス|コード|ジョブ)"
     r"[^。]{0,8}[がは]死", "〜が死ぬ"),
    (r"(?:サイクル|PDCA|ループ|イテレーション|スプリント|運用|議論|検査|スクリプト|レビュー|"
     r"改善|仮説)[^。]{0,8}を回", "〜を回す"),
    (r"(?:意思決定|主導権|権限|鍵|手綱|カギ|生殺与奪)[^。]{0,8}を握", "〜を握る"),
    (r"(?:リーダー|マスター?|プライマリ|一方|片側)[^。]{0,8}に寄せ", "〜に寄せる"),
    (r"(?:レプリカ|セカンダリ|複製|バッチ|非同期|裏側)[^。]{0,8}に逃が", "〜に逃がす"),
    (r"(?:議論|話|章|節|案件|プロジェクト|検討|幕|時代|可能性)[^。]{0,8}を閉じ",
     "〜を閉じる"),
    (r"(?:感情|事実|問題|論点|責任|関心|懸念)[^。]{0,8}を切り分け", "〜を切り分ける"),
    (r"(?:説明|文章|記述|コスト|工数|手間)[^。]{0,8}を削(?:る|っ|り)", "〜を削る"),
    (r"(?:ここ|これ|それ|そこ)で詰(?:む|ん|み)", "詰む"),
    # 「静かに」「無言で」は、無生物の変化を修飾すると擬人化の比喩になる。
    (r"(?:静かに|無言で)[^。]{0,10}"
     r"(?:壊れ|壊す|失敗|止ま|落ち|消え|進行|増え|減っ|減り|劣化|死|漏れ|溜ま|"
     r"ずれ|崩れ|腐|退化|悪化|狂|埋も)", "静かに／無言で＋無生物の変化"),
]

# 動詞の比喩の疑い。辞書どおりの用法（薬が効く、針が刺さる）と区別できないので減点しない。
VERB_METAPHORS_WEAK = [
    "効く", "効いて", "効いた", "効かせ", "効きます",
    "刺さる", "刺さり", "刺さっ", "刺さら",
    "潰す", "潰し", "潰れ", "潰さ",
    "死ぬ", "死に", "死ん", "死な",
    "殺す", "殺し", "殺さ",
    "握る", "握っ", "握り",
    "寄せる", "寄せ",
    "逃がす", "逃がし",
    "回す", "回し",
    "剥がす", "剥がし",
    "削る", "削っ", "削り",
    "溶ける", "溶け", "溶かす",
    "滑る", "滑っ",
    "詰む", "詰ん",
    "噛む", "噛み合",
    "締める", "締め",
    "寝かせる", "寝かせ",
    "刈る", "刈り",
    "尖る", "尖っ",
    "腐る", "腐っ",
    "沈む", "沈め",
    "刺す",
    "つまずく", "つまずき",
    "切り分け", "切り出し",
    "殴り", "叩く", "叩き",
    "転ぶ", "転が",
    "化ける", "化け",
    "抜ける", "抜け落ち",
    "閉じる", "閉じて", "閉じた", "閉じ込め",
    "静かに", "無言で",
]

# 大げさな名詞比喩。借り物のレトリックで、辞書どおりに読める文脈がまずないもの。
NOUN_METAPHORS = [
    "分水嶺", "銀の弾丸", "パズルのピース", "車の両輪",
    "屋台骨", "生命線", "羅針盤", "一丁目一番地", "起爆剤",
    "諸刃の剣", "氷山の一角", "蟻の一穴", "金脈",
    "温度感", "肌感", "肌感覚", "風穴",
    "扉を開", "鍵を握", "光を当て",
    "ゲームチェンジ", "タペストリー", "ランドスケープ",
    "レイヤーが違", "地続き", "土台となる",
]

# 名詞比喩の疑い。物理的な意味で使う文脈が普通にある。
NOUN_METAPHORS_WEAK = [
    "両輪", "地雷", "沼", "天井", "土俵", "血肉",
    "追い風", "向かい風", "解像度が", "解像度を", "手触り", "旅",
]

# 定型フレーズ。生成モデルが再現しやすく、人間の散文にはまず出ない言い回し。
CLICHES = [
    "結論から言うと", "結論から述べると", "結論から言えば",
    "一言で言えば", "端的に言えば", "端的に言うと",
    "いかがでしたか", "いかがでしょうか",
    "と言っても過言では",
    "見ていきましょう", "探っていきましょう", "考えていきましょう",
    "していきましょう", "深掘り", "紐解", "ひも解",
    "重要なのは", "大切なのは", "ポイントは",
    "押さえておきたい", "押さえておくべき", "知っておきたい",
    "専門家に相談", "専門家へ相談", "専門家にご相談",
    "一概には言えません", "一概には言えない", "場合によります",
    "欠かせません", "欠かせない存在",
    "極めて重要", "非常に重要",
    "今後ますます", "ますます重要",
    "最強の", "知らないと損",
    "第一に", "第二に", "第三に",
    "解像度を上げ",
    "そのお気持ち", "お気持ちはわか",
]

# 定型フレーズの疑い。単独では普通の日本語なので減点しない。
CLICHES_WEAK = [
    "ではないでしょうか", "ではないだろうか",
    "と言えるでしょう", "と言えます",
    "に他ならない", "にほかならない",
    "だけで、", "大きく変わり", "劇的に",
    "ぜひ", "まさに", "実は、",
    "本質的に", "絶対に",
    "シームレス", "ロバスト", "多面的",
    "これから", "定点観測", "言語化",
    "わかります。",
]

# 断定を避ける言い回し。少量なら正常、密度が高いと空虚になる。
HEDGES = [
    "かもしれません", "かもしれない",
    "と考えられます", "と考えられる",
    "とされています", "とされている",
    "でしょう", "だろう",
    "場合があります", "場合がある",
    "可能性があります", "可能性がある",
    "一般的に", "一般的には",
    "傾向があります", "傾向がある",
    "とも言えます", "とも言える",
]

# 検証不能な抽象語。密度で見る。
ABSTRACT = [
    "重要", "本質", "価値", "最適化", "効率化", "適切",
    "効果的", "さまざま", "様々", "多様", "柔軟",
    "しっかり", "きちんと", "うまく", "きれい",
]

CONJUNCTION_HEADS = [
    "また", "さらに", "そして", "しかし", "だが", "一方",
    "つまり", "要するに", "そのため", "したがって", "ただし",
    "なぜなら", "例えば", "たとえば", "実際", "もちろん",
]

# ------------------------------------------------------------ 文字種ユーティリティ

KANJI = r"一-鿿々"
KATAKANA = r"ァ-ヺー"
HIRAGANA = r"ぁ-ゖ"

JAPANESE_CHAR = re.compile(rf"[{KANJI}{KATAKANA}{HIRAGANA}]")

# 文末が名詞相当（漢字・カタカナ・英数字）で終わる = 体言止めの疑い
TAIGEN_TAIL = re.compile(rf"[{KANJI}{KATAKANA}A-Za-z0-9０-９]$")

KEITAI_TAIL = re.compile(
    r"(ます|ました|ません|ませんでした|ましょう|ますか|ましたか|"
    r"です|でした|でしょう|ですか|でしたか|でしょうか|"
    r"ください|くださる|ございます|いたします)$"
)

JOUTAI_TAIL = re.compile(
    r"(だ|である|であった|だった|のだ|なのだ|"
    r"[くいたるうつむぶぬぐすずれろよ]|ない|ぬ|べき|べし|う)$"
)

CODE_FENCE = re.compile(r"^```", re.M)
URL = re.compile(r"https?://\S+")
INLINE_CODE = re.compile(r"`[^`]*`")
FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.S)
# 行頭が [ でも、リンク記法（[…](…)）と画像だけを構造行として除く。
# `[要確認]` で始まる地の文を検査対象から落とさないため。
SKIP_LINE = re.compile(
    r"^\s*([#>|]|[-*+]\s|\d+\.\s|\||!\[|\[[^\]]*\]\(|\[[^\]]*\]:)"
)
HEADING = re.compile(r"^\s*(#{1,6})\s+(.+?)\s*$")

DASHES = re.compile(r"—{1,}|―{1,}|ーー+|--+")
SCARE_QUOTE = re.compile(r"[\"“”][^\"“”\n]{1,20}[\"“”]|'[^'\n]{1,20}'")
PARENS = re.compile(r"[（(][^）)\n]{1,60}[）)]")
BOLD = re.compile(r"\*\*[^*\n]+\*\*")
# 二倍リーダ「……」は1件と数える。連続を別々に数えない。
ELLIPSIS = re.compile(r"…+|\.{3,}")
BANG = re.compile(r"[!！]")
KATAKANA_WORD = re.compile(rf"[{KATAKANA}]{{3,}}")
NOT_X_BUT_Y = re.compile(
    r"(ではありません|ではない|じゃありません|じゃない)[。．]|"
    r"(ではなく|ではなくて)、"
)
SELF_PROMO = re.compile(
    r"(これ|ここ|この[^。]{0,8})(を(理解|知る|押さえる|意識する)|がわかる|が分かる)"
    r"[^。]{0,20}(だけで|と、)[^。]{0,25}(変わり|楽になり|見えてき|上がり)"
)

# ハード制約9「予告と要約を書かない」。位置で絞ると誤検出が少ない。
# 予告は見出し直後または文書冒頭の段落、要約は末尾の段落にしか出ない。
FORECAST = re.compile(
    r"(これから|本記事|本稿|この記事|本節|本章|以下|ここ)[ではにも、]{0,3}[^。]{0,40}"
    r"(説明し|解説し|紹介し|整理し|述べ|見てい|扱い|扱う|まとめ|お伝え|触れ)"
)
RECAP = re.compile(
    r"(以上が|以上、|まとめると|ここまで[^。]{0,10}(見て|説明|解説|述べ)|"
    r"本記事では[^。]{0,30}(しました|した|説明|解説|紹介))"
)
# 希望的な締め。最終段落に限って見る。
HOPEFUL = re.compile(
    r"(ていきましょう|ていきたい|ていければ|ましょう。|目指し|願って|願います|"
    r"期待し|楽しみ|明るい|一歩を|してみてください|挑戦してみ)"
)

# 直後の言い直し。説明を一度で終わらせず、同じ内容を別の言葉でもう一度置く型。
# 「つまり」で始める形と、文末を「〜ということです」で締める形は同じ動作である。
# 敬体・常体の両方を入れて、文体の違いで検出量が変わらないようにする。
RESTATE = re.compile(
    r"(?:^\s*(?:つまり|すなわち|要するに)"
    r"|(?:ということ(?:です|である|になります|になる|だ)"
    r"|というのが[^。]{0,25}(?:です|である|だ)"
    r"|という(?:話|こと)(?:です|である|だ))[。．]?$)"
)
# 読者への指示。講義口調で、書かれた内容ではなく読者の頭の動かし方を指図する。
INSTRUCT = re.compile(
    r"(想像して(?:ください|みてください|みてほしい|みたまえ)"
    r"|思ってください|思ってほしい"
    r"|覚えておいて(?:ください|ほしい)"
    r"|考えてみて(?:ください|ほしい)"
    r"|見てください|見てみてください|してみてください)"
)

HRULE = re.compile(r"^\s*[-=*_]{3,}\s*$", re.M)
TABLE_ROW = re.compile(r"^\s*\|.*$", re.M)

# --- 手動チェックの候補抽出に使うパターン ---
CAUSAL_HEAD = re.compile(r"^(そのため|したがって|従って|だから|ゆえに|よって|それゆえ)")
ONE_HAND = re.compile(r"一方[でに、]|他方[でに、]")
TRIPLE = re.compile(r"(三つ|3つ|３つ|三点|3点|第一に|三大|3大)")
NUMERIC = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|％|倍|件|人|円|年|月|日|時間|分|秒|字|回|割|個|台|社|"
    r"万|億|千|ミリ秒|ms|秒間|パーセント)"
)
LATIN_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9._\-]{2,}")
DISCLAIMER = re.compile(
    r"(専門家に[ごも]?相談|自己責任|ご自身の判断|保証するものでは|"
    r"個人の見解|投資判断は|医師に相談)"
)

# ------------------------------------------------------------ レジスタ

REGISTER_SCALE = {
    # 体裁の硬さ。casual では表層の緩さを許すが、文法の破綻は許さない。
    "academic": {"taigen": 1.6, "symbol": 1.5, "cliche": 1.2, "hedge": 1.0},
    "standard": {"taigen": 1.0, "symbol": 1.0, "cliche": 1.0, "hedge": 0.7},
    "casual": {"taigen": 0.5, "symbol": 0.6, "cliche": 0.8, "hedge": 0.4},
}

# SKILL.md §3 の許容量。ここまでは減点しない。
# BANG は「段落に1つまで」なので段落数から算出する（analyze() 参照）。
# INSTRUCT は §3 の「呼びかけ・問いかけ」の欄に従う（casual は制限なし）。
UNLIMITED = 10**6
REGISTER_ALLOWANCE = {
    "academic": {"TAIGEN": 0, "BANG": 0, "NMETA": 0, "INSTRUCT": 0},
    "standard": {"TAIGEN": 0, "BANG": 0, "NMETA": 1, "INSTRUCT": 1},
    "casual": {"TAIGEN": 1, "BANG": None, "NMETA": 2, "INSTRUCT": UNLIMITED},
}

# SKILL.md §3 の平均文長。表の数字をそのまま検査に使う。
MEAN_LEN_RANGE = {
    "academic": (40, 60),
    "standard": (35, 55),
    "casual": (25, 45),
}

# 許容量が 0 の制約は、密度で割らずフラットに加算する。
# 「予算」ではなく「制約」なので、文書が長いほど 1 件あたりが安くなってはならない。
#
# 逆に、頻度で見るべき項目（語尾の反復・断定回避・抽象語・接続詞・カタカナ）は
# 密度のままにする。長い文章にいくらか混ざるのは正常で、問題になるのは濃度である。
# 語尾の反復をフラットにすると、寺田寅彦「浮世絵の曲線」の「である」5連続が
# -12.0 で残り、人間の随筆が減点される。3連続という閾値が常体には厳しいためで、
# 密度で割ることでこの厳しさを吸収している。
FLAT_CODES = {
    "MIX", "TAIGEN", "DASH", "QUOTE", "ELLIPSIS", "BANG",
    "VMETA", "NMETA", "SELFPROMO",
    "FORECAST", "RECAP", "HEADDUP", "HOPEFUL", "INSTRUCT",
    "RHYTHM", "SHORT", "LONG", "MEANLEN", "RESTATE", "BULLET",
}

# 表層検査がカバーするハード制約（SKILL.md §2）と、しない制約。
HARD_CHECKED = [
    "1 文体を統一する", "2 体言止めを使わない",
    "3 動詞を比喩で使わない（登録パターンのみ）",
    "4 無生物を擬人化しない（登録パターンのみ）",
    "5 ダッシュを使わない", "6 強調のために引用符を使わない",
    "8 同じ語尾を3文以上続けない", "9 予告と要約を書かない",
    "10 読む価値を自分で宣伝しない",
    "11 断定できないことは条件付きで書く（密度のみ）",
    "12 同じ内容を二度書かない（密度のみ）", "13 読者の頭の動かし方を指図しない",
]
HARD_UNCHECKED = ["7 一文一義（前置修飾の数は表層では数えられない）"]

# 手動チェック（SKILL.md §4）。--selfcheck が候補を抽出する項目には key が付く。
MANUAL_ITEMS = [
    ("HEADDUP", "見出しと本文冒頭が同じことを言っていないか", "scored"),
    ("PARA", "段落の主張が一つに絞れているか", "extract"),
    ("ABST", "抽象語が具体に置き換えられるか", "extract"),
    ("CAUSE", "因果が本当に因果か", "extract"),
    ("ONEHAND", "「一方で」が実在する対立を指しているか", "extract"),
    ("TRIPLE", "三点列挙が3つ必要か", "extract"),
    ("FACT", "根拠のない数値・実績・固有名を書いていないか", "extract"),
    ("DISC", "免責が唐突に挿入されていないか", "extract"),
    ("HOPEFUL", "希望的な締めになっていないか", "scored"),
    ("KATA", "カタカナ語が日本語に置換できないか", "extract"),
]


def fence_warning(raw: str) -> str | None:
    """コードフェンスが閉じていないと、以降の地の文がすべて検査から落ちる。

    指摘ゼロの合格に見えてしまうため、黙って落とさず警告する。
    """
    n = len(CODE_FENCE.findall(FRONTMATTER.sub("", raw)))
    if n % 2 == 1:
        return (
            f"コードフェンス ``` が {n} 個（奇数）ある。閉じ忘れの疑いがあり、"
            "最後のフェンス以降の地の文が検査対象から外れている"
        )
    return None


def strip_noise(text: str) -> str:
    text = FRONTMATTER.sub("", text)
    parts = CODE_FENCE.split(text)
    # ```で分割すると奇数インデックスがコードブロック中身になる
    text = "".join(p for i, p in enumerate(parts) if i % 2 == 0)
    text = INLINE_CODE.sub("", text)
    text = URL.sub("", text)
    text = HRULE.sub("", text)      # 水平線を——と誤認しない
    text = TABLE_ROW.sub("", text)  # 表の罫線を記号として数えない
    return text


def body_lines(text: str) -> list[str]:
    """見出し・箇条書き・表・引用を除いた地の文の行。"""
    return [ln for ln in text.split("\n") if ln.strip() and not SKIP_LINE.match(ln)]


def body_blocks(text: str) -> list[str]:
    """空行で区切った地の文の段落。

    body_lines() は空行を落とすので、その結果を再度 \\n\\n で割っても段落は
    1つにしかならない。段落数を使う判定（感嘆符の許容量、冒頭と末尾の段落）が
    すべて壊れるため、空行を境界として保持したまま構造行だけを落とす。
    """
    out: list[str] = []
    buf: list[str] = []
    for ln in text.split("\n"):
        if not ln.strip():
            if buf:
                out.append("\n".join(buf))
                buf = []
            continue
        if SKIP_LINE.match(ln):
            continue
        buf.append(ln)
    if buf:
        out.append("\n".join(buf))
    return out


OPEN_Q = "「『（(【〈《"
CLOSE_Q = "」』）)】〉》"

# 句点で終わらない短い行は見出し・キャプションであって文ではない。
# マークダウンの # を持たない素のテキスト（「一　帝展」など）を体言止めと
# 誤検出していたため、長さで切り分ける。
HEADING_LIKE_MAX = 20


def split_sentences(text: str) -> list[str]:
    """引用符・括弧の内側では文を切らない。

    行末に句読点がなく、かつ短い断片は見出し行とみなして落とす。
    """
    out: list[str] = []
    for line in body_lines(text):
        buf, depth = "", 0
        for ch in line:
            buf += ch
            if ch in OPEN_Q:
                depth += 1
            elif ch in CLOSE_Q:
                depth = max(0, depth - 1)
            elif ch in "。．！？!?" and depth == 0:
                out.append(buf.strip())
                buf = ""
        tail = buf.strip()
        if tail and visible_len(tail) > HEADING_LIKE_MAX:
            out.append(tail)
    return [s for s in out if len(s) >= 2]


TRAILING_PAREN = re.compile(r"[（(][^（()）]*[）)]\s*$")


def core(sentence: str) -> str:
    """文末の句点・末尾の括弧補足・閉じ括弧を落とした本体。

    「……する（補足）。」を体言止めと誤認しないため、末尾の括弧は先に落とす。
    """
    s = sentence.rstrip("　 ").rstrip("。．！？!?").rstrip("　 ")
    for _ in range(3):
        s2 = TRAILING_PAREN.sub("", s).rstrip("　 ")
        if s2 == s:
            break
        s = s2
    return s.rstrip("」』”\"'　 ")


def visible_len(s: str) -> int:
    return len([c for c in s if not unicodedata.category(c).startswith("Z")])


def bigrams(s: str) -> set[str]:
    t = re.sub(r"[\s　、。，．]", "", s)
    return {t[i:i + 2] for i in range(len(t) - 1)}


LEAD_NUM = re.compile(r"^\s*(?:\d+|[０-９]+|[一二三四五六七八九十]+)[.、）)．]?\s*")


def normalize_head(s: str) -> str:
    """先頭一致を見るための正規化。連番・記号・空白を落とす。"""
    s = LEAD_NUM.sub("", s)
    return re.sub(r"[\s　、。，．：:「」『』（）()【】\*_#]", "", s)


# ---------------------------------------------------------------- 検査本体


@dataclass
class Finding:
    code: str
    label: str
    count: int
    weight: float
    samples: list[str] = field(default_factory=list)
    flat: bool = False  # True なら密度正規化せず定数として加算
    advisory: bool = False  # True なら報告のみ（スコアに算入しない）

    @property
    def penalty(self) -> float:
        return 0.0 if self.advisory else self.count * self.weight


def heading_blocks(raw: str) -> list[tuple[int, str, int, str]]:
    """(見出し行番号, 見出し, 本文行番号, 本文冒頭の一文) を返す。"""
    text = FRONTMATTER.sub("", raw)
    lines = text.split("\n")
    in_fence = False
    out: list[tuple[int, str, int, str]] = []
    pending: tuple[int, str] | None = None
    for i, ln in enumerate(lines, 1):
        if ln.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = HEADING.match(ln)
        if m:
            pending = (i, m.group(2))
            continue
        if pending and ln.strip() and not SKIP_LINE.match(ln):
            first = split_sentences(strip_noise(ln))
            if first:
                out.append((pending[0], pending[1], i, first[0]))
            pending = None
    return out


def analyze(raw: str, register: str = "standard") -> dict:
    scale = REGISTER_SCALE[register]
    allow = dict(REGISTER_ALLOWANCE[register])
    lo, hi = MEAN_LEN_RANGE[register]
    doc = strip_noise(raw)
    # 見出し・箇条書き・表・引用を除いた地の文だけを対象にする。
    # 見出しの体言止めや表中の短い語句は文章の問題ではない。
    text = "\n".join(body_lines(doc))
    sentences = split_sentences(doc)
    doc_chars = max(visible_len(doc), 1)
    chars = max(visible_len(text), 1)
    n = max(len(sentences), 1)
    prose_ratio = chars / doc_chars
    blocks = body_blocks(doc)
    paragraphs = max(1, len(blocks))
    if allow.get("BANG") is None:  # casual の「段落に1つまで」
        allow["BANG"] = paragraphs

    warnings: list[str] = []
    w = fence_warning(raw)
    if w:
        warnings.append(w)

    findings: list[Finding] = []

    def add(code, label, hits, weight, cap=6, advisory=False):
        """hits を指摘として登録する。レジスタの許容量ぶんは減点しない。"""
        if not hits:
            return
        count = len(hits)
        if not advisory:
            free = allow.get(code) or 0
            if count <= free:
                return
            count -= free
        findings.append(
            Finding(code, label, count, weight,
                    [str(h) for h in hits[:cap]], code in FLAT_CODES, advisory)
        )

    # --- 文体（敬体／常体）の混在 ---
    keitai, joutai, taigen = [], [], []
    for s in sentences:
        c = core(s)
        if not c:
            continue
        if KEITAI_TAIL.search(c):
            keitai.append(s)
        elif TAIGEN_TAIL.search(c):
            taigen.append(s)
        elif JOUTAI_TAIL.search(c):
            joutai.append(s)

    styled = len(keitai) + len(joutai)
    minor_ratio = 0.0
    if styled >= 6:
        minor_ratio = min(len(keitai), len(joutai)) / styled
        if minor_ratio > 0.08:
            minority = keitai if len(keitai) < len(joutai) else joutai
            findings.append(
                Finding("MIX", f"敬体と常体の混在（少数派 {minor_ratio:.0%}）",
                        1, 18.0, [s for s in minority[:6]], flat=True)
            )

    # --- 体言止め ---
    add("TAIGEN", "体言止め", taigen, 6.0 * scale["taigen"])

    # --- 記号 ---
    add("DASH", "ダッシュ（——・――）", DASHES.findall(text), 5.0 * scale["symbol"])
    # 引用符の中身が日本語のときだけ強調とみなす。英文・コードの引用は正当。
    quotes = [m.group(0) for m in SCARE_QUOTE.finditer(text)
              if JAPANESE_CHAR.search(m.group(0))]
    add("QUOTE", "強調のための引用符", quotes, 4.0 * scale["symbol"])
    add("ELLIPSIS", "三点リーダ", ELLIPSIS.findall(text), 2.0 * scale["symbol"])
    add("BANG", "感嘆符", BANG.findall(text), 2.0 * scale["symbol"])

    parens = PARENS.findall(text)
    if len(parens) / n > 0.35:
        findings.append(
            Finding("PAREN", f"括弧の補足が多い（{len(parens)}箇所 / {n}文）",
                    len(parens), 3.0 * scale["symbol"], [p[:24] for p in parens[:6]])
        )

    bold = BOLD.findall(text)
    if len(bold) > max(3, n // 12):
        findings.append(
            Finding("BOLD", f"太字が多い（{len(bold)}箇所）", len(bold), 2.0,
                    [b[:24] for b in bold[:6]])
        )

    # --- 語彙 ---
    # 減点は、共起語まで一致した比喩と、辞書用法の考えにくい語だけに限る。
    vmeta_hits = []
    for pat, name in VERB_METAPHOR_PATTERNS:
        for m in re.finditer(pat, text):
            vmeta_hits.append(f"{name}：{m.group(0)}")
    add("VMETA", "動詞の比喩使用", vmeta_hits, 4.0, cap=8)
    add("NMETA", "大げさな名詞比喩",
        [w for w in NOUN_METAPHORS if w in text], 4.0, cap=8)
    add("CLICHE", "定型フレーズ",
        [w for w in CLICHES if w in text], 3.0 * scale["cliche"], cap=10)

    # 要目視（減点なし）。辞書どおりの用法と区別できないため、判断は人に委ねる。
    # すでに減点済みの比喩と重なる語は、二重に並べない。
    charged = "".join(vmeta_hits)
    add("VMETA?", "動詞の比喩の疑い（辞書用法なら残す）",
        [w for w in VERB_METAPHORS_WEAK if w in text and w not in charged],
        0.0, cap=10, advisory=True)
    add("NMETA?", "名詞比喩の疑い（物理的な意味なら残す）",
        [w for w in NOUN_METAPHORS_WEAK if w in text], 0.0, cap=10, advisory=True)
    add("CLICHE?", "定型フレーズの疑い（文脈次第）",
        [w for w in CLICHES_WEAK if w in text], 0.0, cap=10, advisory=True)

    hedges = [w for w in HEDGES if w in text]
    hedge_hits = sum(text.count(w) for w in hedges)
    if hedge_hits / n > 0.3:
        findings.append(
            Finding("HEDGE", f"断定回避が多い（{hedge_hits}箇所 / {n}文）",
                    hedge_hits, 1.5 * scale["hedge"], hedges[:8])
        )

    abstract_hits = sum(text.count(w) for w in ABSTRACT)
    if abstract_hits / (chars / 1000) > 12:
        findings.append(
            Finding("ABSTRACT", f"検証不能な抽象語が多い（{abstract_hits}語）",
                    abstract_hits, 1.0, [w for w in ABSTRACT if w in text][:8])
        )

    add("NOTXBUTY", "否定→提示の構文（Xではない。Yだ。）",
        [m.group(0) for m in NOT_X_BUT_Y.finditer(text)], 3.5)
    add("SELFPROMO", "読む価値を自分で宣伝する枕詞",
        [m.group(0) for m in SELF_PROMO.finditer(text)], 5.0)

    # --- ハード制約9：予告と要約（位置で絞る） ---
    head_sents = split_sentences(blocks[0]) if blocks else []
    tail_sents = split_sentences(blocks[-1]) if blocks else []
    # 見出し直後の段落の冒頭2文も予告が出る位置になる。
    for _, _, _, first in heading_blocks(raw):
        head_sents.append(first)
    add("FORECAST", "予告（これから〜を説明する）",
        [s for s in head_sents[:12] if FORECAST.search(s)], 5.0)
    add("RECAP", "要約の宣言（以上が〜／まとめると）",
        [s for s in tail_sents if RECAP.search(s)], 4.0)

    # --- 見出しと本文冒頭の重複 ---
    #
    # 一致率だけで見ると、専門語の見出しに定義文を続ける正当な書き方を拾ってしまう
    # （「オプティック・フロー（視覚的流動）」→「…視覚刺激（オプティック・フロー）が
    # 得られる」は一致62%だが言い換えではない）。違反の実体は見出しをそのまま文頭に
    # 置き直す形なので、先頭一致か、ほぼ全語の一致だけを拾う。
    dup = []
    for hline, htext, bline, first in heading_blocks(raw):
        hb = bigrams(htext)
        if len(hb) < 2:
            continue
        hn, fn = normalize_head(htext), normalize_head(first)
        overlap = len(hb & bigrams(first)) / len(hb)
        if fn.startswith(hn) or overlap >= 0.85:
            dup.append(f"L{hline}「{htext}」→ L{bline}「{first[:32]}」一致{overlap:.0%}")
    add("HEADDUP", "見出しと本文冒頭の重複", dup, 4.0)

    # --- 希望的な締め（最終2文だけ見る） ---
    add("HOPEFUL", "希望的な締め",
        [s for s in tail_sents[-2:] if HOPEFUL.search(s)], 5.0)

    # --- 直後の言い直し ---
    #
    # 1件2件は普通の日本語なので、密度で見る。人間の検体の上限は 0.2/千字
    # （寺田寅彦「異質触媒作用」の1件 / 6333字）だったので、0.5 を超えた分を
    # 減点する。短い文書でたまたま1件出たときに発火しないよう下限も置く。
    restate = [s for s in sentences if RESTATE.search(s)]
    excess = len(restate) / (chars / 1000) - 0.5
    if len(restate) >= 3 and excess > 0:
        findings.append(
            Finding("RESTATE",
                    f"直後の言い直しが多い（{len(restate)}件 / {chars}字）",
                    1, min(16.0, excess * 12.0), restate[:6], flat=True)
        )

    # --- 読者への指示 ---
    add("INSTRUCT", "読者への指示（想像してください・思ってください）",
        [s for s in sentences if INSTRUCT.search(s)], 4.0)

    kata = KATAKANA_WORD.findall(text)
    kata_density = len(kata) / (chars / 1000)
    if kata_density > 35:
        findings.append(
            Finding("KATAKANA", f"カタカナ語が多い（{len(kata)}語 / {chars}字）",
                    len(kata), 0.6, sorted(set(kata), key=len, reverse=True)[:8])
        )

    # --- リズムと文長（しきい値は §3 のレジスタ表から取る） ---
    lengths = [visible_len(core(s)) for s in sentences]
    mean = statistics.fmean(lengths) if lengths else 0.0
    sd = statistics.pstdev(lengths) if len(lengths) > 1 else 0.0
    cv = sd / mean if mean else 0.0

    # 均一なだけなら悪ではない。短い文が等間隔に並ぶときに読み味が機械的になる。
    # 下限を少し下回っただけの文章は MEANLEN が拾うので、ここでは重ねて減点しない。
    # lo - 5 は standard で 30 となり、レジスタ表を参照する前の閾値と一致する。
    if len(sentences) >= 8 and (cv < 0.33 or (cv < 0.45 and mean < lo - 5)):
        findings.append(
            Finding("RHYTHM", f"文長が均一（平均{mean:.0f}字 変動係数{cv:.2f}）",
                    1, 12.0, flat=True)
        )
    if len(sentences) >= 8 and mean < lo:
        short_by = lo - mean
        findings.append(
            Finding("MEANLEN",
                    f"平均文長が{register}の下限{lo}字を{short_by:.1f}字下回る"
                    f"（平均{mean:.1f}字）",
                    1, min(12.0, short_by * 1.2), flat=True)
        )
    short = [s for s, L in zip(sentences, lengths) if L < 18]
    if len(sentences) >= 8 and len(short) / n > 0.32:
        findings.append(
            Finding("SHORT", f"短文が多い（18字未満 {len(short)}/{n}文）",
                    1, 10.0, short[:6], flat=True)
        )
    if mean > hi + 15:
        findings.append(
            Finding("LONG", f"一文が長い（平均{mean:.0f}字）", 1, 8.0, flat=True)
        )

    # --- 語尾の同型反復 ---
    tails = [core(s)[-3:] for s in sentences if len(core(s)) >= 3]
    runs, run, prev = [], 1, None
    for t in tails:
        if t == prev:
            run += 1
        else:
            if run >= 3 and prev:
                runs.append(f"「{prev}」×{run}")
            run, prev = 1, t
    if run >= 3 and prev:
        runs.append(f"「{prev}」×{run}")
    add("TAIL", "同じ語尾の3連続以上", runs, 4.0)

    # --- 接続詞で始まる文 ---
    conj = [s for s in sentences
            if any(s.startswith(c) for c in CONJUNCTION_HEADS)]
    if len(conj) / n > 0.35:
        findings.append(
            Finding("CONJ", f"接続詞で始まる文が多い（{len(conj)}/{n}文）",
                    len(conj), 1.5, [s[:20] for s in conj[:6]])
        )

    # --- 箇条書き比率 ---
    all_lines = [ln for ln in raw.split("\n") if ln.strip()]
    bullets = [ln for ln in all_lines if re.match(r"^\s*([-*+]\s|\d+\.\s)", ln)]
    if all_lines and len(bullets) / len(all_lines) > 0.45:
        findings.append(
            Finding("BULLET", f"箇条書きの比率が高い（{len(bullets)}/{len(all_lines)}行）",
                    1, 8.0, flat=True)
        )

    density = sum(f.penalty for f in findings if not f.flat) / (chars / 1000)
    flat = sum(f.penalty for f in findings if f.flat)
    score = min(100.0, density + flat)

    # ハード制約は減点の多寡と別に、違反したかどうかを見る。
    hard_hit = [f for f in findings
                if f.code in {"MIX", "TAIGEN", "DASH", "QUOTE", "VMETA",
                              "TAIL", "FORECAST", "RECAP", "SELFPROMO",
                              "RESTATE", "INSTRUCT"}
                and not f.advisory]

    # 境界は SKILL.md §4 の「0〜15：合格 / 16〜35：要修正 / 36〜：不合格」に合わせる。
    if score <= 15:
        verdict = "表層検査を通過（AIっぽい癖は検出されなかった）"
    elif score <= 35:
        verdict = "要修正（AIっぽさが残る）"
    else:
        verdict = "不合格（AIっぽい）"

    # 地の文が少ない文書は散文ではない。スコアは参考値にとどめる。
    unreliable = chars < 400 or prose_ratio < 0.45
    if unreliable:
        verdict += "［参考値：地の文が少ないため信頼できない］"

    return {
        "chars": chars,
        "doc_chars": doc_chars,
        "prose_ratio": round(prose_ratio, 2),
        "unreliable": unreliable,
        "warnings": warnings,
        "sentences": len(sentences),
        "mean_len": round(mean, 1),
        "cv": round(cv, 3),
        "keitai": len(keitai),
        "joutai": len(joutai),
        "taigen": len(taigen),
        "score": round(score, 1),
        "verdict": verdict,
        "register": register,
        "hard_violations": [f.code for f in hard_hit],
        "coverage": {
            "hard_checked": len(HARD_CHECKED),
            "hard_total": len(HARD_CHECKED) + len(HARD_UNCHECKED),
            "manual_total": len(MANUAL_ITEMS),
            "manual_scored": len([m for m in MANUAL_ITEMS if m[2] == "scored"]),
        },
        "findings": [
            {
                "code": f.code,
                "label": f.label,
                "count": f.count,
                "penalty": round(f.penalty, 1),
                "flat": f.flat,
                "advisory": f.advisory,
                "samples": f.samples,
            }
            for f in sorted(findings, key=lambda x: (x.advisory, -x.penalty))
        ],
    }


# ---------------------------------------------------------------- 手動チェックの候補抽出


def numbered_body(raw: str) -> list[tuple[int, str]]:
    """(行番号, 地の文の行) を返す。コードフェンス内と構造行は除く。"""
    text = FRONTMATTER.sub("", raw)
    out, in_fence = [], False
    for i, ln in enumerate(text.split("\n"), 1):
        if ln.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not ln.strip() or SKIP_LINE.match(ln):
            continue
        out.append((i, ln))
    return out


def selfcheck(raw: str) -> list[tuple[str, str, list[str]]]:
    """SKILL.md §4 の手動チェックについて、判断すべき候補を本文から抽出する。

    判定は機械にはできない。抽出だけを機械が行い、答えは書き手が書く。
    候補がない項目は返さないので、短い文章では出力も短くなる。
    """
    lines = numbered_body(raw)
    plain = strip_noise(raw)
    sent_at: list[tuple[int, str]] = []
    for no, ln in lines:
        for s in split_sentences(strip_noise(ln)):
            sent_at.append((no, s))

    items: list[tuple[str, str, list[str]]] = []

    def push(key, title, cand):
        if cand:
            items.append((key, title, cand))

    # 段落の主張が一つに絞れているか
    para: list[str] = []
    for b in body_blocks(plain):
        ss = split_sentences(strip_noise(b))
        if len(ss) >= 5:
            head = ss[0][:26]
            para.append(f"{len(ss)}文の段落「{head}…」")
    push("PARA", "段落の主張が一つに絞れているか（二つあるなら段落を割る）", para)

    # 抽象語
    abst = [f"L{no} {w}：{s[:40]}"
            for no, s in sent_at for w in ABSTRACT if w in s]
    push("ABST", "抽象語を数値・手順・固有名に置換できないか", abst[:12])

    # 因果
    cause = []
    for i, (no, s) in enumerate(sent_at):
        if CAUSAL_HEAD.match(s):
            prev = sent_at[i - 1][1][:34] if i else "（先行文なし）"
            cause.append(f"L{no} 前「{prev}」→ 後「{s[:34]}」")
    push("CAUSE", "因果が本当に因果か（時間的前後や並列になっていないか）", cause[:8])

    # 一方で
    push("ONEHAND", "「一方で」が実在する対立を指しているか",
         [f"L{no} {s[:44]}" for no, s in sent_at if ONE_HAND.search(s)][:8])

    # 三点列挙
    triple = [f"L{no} {s[:44]}" for no, s in sent_at if TRIPLE.search(s)]
    groups = re.findall(r"(?:^\s*[-*+]\s+.+\n){3}(?!\s*[-*+]\s)", raw, re.M)
    triple += [f"3項目の箇条書き：{g.strip().splitlines()[0][:34]}…" for g in groups]
    push("TRIPLE", "三点列挙が3つ必要か（2つで足りるものを膨らませていないか）", triple[:8])

    # 数値・固有名
    fact = [f"L{no} {m}：{s[:36]}"
            for no, s in sent_at for m in NUMERIC.findall(s)]
    latin = sorted({m for _, s in sent_at for m in LATIN_TOKEN.findall(s)})
    if latin:
        fact.append("英字の固有名：" + "、".join(latin[:12]))
    push("FACT", "根拠のない数値・実績・固有名を書いていないか（書けないなら [要確認]）",
         fact[:12])

    # 免責
    push("DISC", "免責が唐突に挿入されていないか",
         [f"L{no} {s[:44]}" for no, s in sent_at if DISCLAIMER.search(s)][:6])

    # カタカナ語
    kata = sorted(set(KATAKANA_WORD.findall(plain)), key=len, reverse=True)
    push("KATA", "カタカナ語が日本語に置換できないか（定着した技術用語は残す）",
         ["、".join(kata[:16])] if kata else [])

    return items


def render_selfcheck(items: list[tuple[str, str, list[str]]]) -> list[str]:
    out = ["", "--- 自己申告（機械では判定できない。候補ごとに答えを書くこと） ---"]
    if not items:
        out.append("  候補なし（本文から抽出できる手動チェック対象が見つからなかった）")
        return out
    for key, title, cand in items:
        out.append(f"  [ ] {key}：{title}")
        for c in cand:
            out.append(f"        · {c}")
        out.append("        → 回答（直した／残した＋理由）:")
    return out


# ---------------------------------------------------------------- 推敲の不変条件


def invariants(text: str) -> dict[str, list[str]]:
    plain = strip_noise(text)
    quotes = re.findall(r"「([^」\n]{2,60})」", plain)
    return {
        "数値": NUMERIC.findall(plain),
        "英字の固有名": LATIN_TOKEN.findall(plain),
        "鉤括弧の引用": quotes,
    }


def render_diff(before_path: str, before: str, after_path: str, after: str) -> str:
    a, b = invariants(before), invariants(after)
    out = [f"=== 推敲の不変条件 {before_path} → {after_path} ===",
           "推敲では原文の主張・事実・数値・固有名を変えない（SKILL.md §1）。"]
    clean = True
    for key in a:
        lost = [x for x in a[key] if x not in b[key]]
        added = [x for x in b[key] if x not in a[key]]
        if lost:
            clean = False
            out.append(f"  [消えた] {key}：" + "、".join(sorted(set(lost))[:10]))
        if added:
            clean = False
            out.append(f"  [増えた] {key}：" + "、".join(sorted(set(added))[:10]))
    if clean:
        out.append("  数値・固有名・引用は保存されている。")
    else:
        out.append("  消えた要素は復元し、増えた要素は原文に根拠があるか確かめること。")
    return "\n".join(out)


# ---------------------------------------------------------------- 出力


def render(path: str, r: dict, sc: list | None = None) -> str:
    out = [
        f"=== {path} ===",
        f"地の文{r['chars']}字 / 全体{r['doc_chars']}字（{r['prose_ratio']:.0%}） / "
        f"{r['sentences']}文 / 平均{r['mean_len']}字 / 変動係数{r['cv']}",
        f"敬体{r['keitai']} 常体{r['joutai']} 体言止め{r['taigen']}",
        f"スコア {r['score']}（{r['register']}）→ {r['verdict']}",
    ]
    for w in r.get("warnings", []):
        out.append(f"  !! {w}")

    hv = r.get("hard_violations", [])
    if hv:
        out.append(f"  !! ハード制約の違反あり（{'・'.join(hv)}）。"
                   "スコアの大小と関係なく直す")

    scored = [f for f in r["findings"] if not f["advisory"]]
    advisory = [f for f in r["findings"] if f["advisory"]]

    if not scored:
        out.append("  表層の指摘なし")
    for f in scored:
        out.append(f"  [{f['code']:<9}] {f['label']}  -{f['penalty']}")
        for s in f["samples"]:
            out.append(f"      · {s[:60]}")

    if advisory:
        out.append("  --- 要目視（減点なし。辞書どおりの用法なら残す） ---")
        for f in advisory:
            out.append(f"  [{f['code']:<9}] {f['label']}")
            out.append("      · " + "、".join(s[:20] for s in f["samples"]))

    cov = r["coverage"]
    out += [
        "  --- この検査が見ていない範囲 ---",
        f"  ハード制約 {cov['hard_checked']}/{cov['hard_total']} 件を検査した。"
        f"未検査：{'、'.join(HARD_UNCHECKED)}",
        f"  手動チェック {cov['manual_total']} 項目のうち、"
        f"減点として出るのは {cov['manual_scored']} 項目だけである。",
        "  スコアは「AIっぽい表層の癖がない」ことしか示さない。合格の証明ではない。",
    ]
    if sc is None:
        out.append("  --selfcheck を付けると、残りの手動チェックの候補を抽出する。")
    else:
        out += render_selfcheck(sc)
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="日本語文章のAIっぽさ検査")
    ap.add_argument("files", nargs="+", help="対象ファイル（- で標準入力）")
    ap.add_argument("--register", choices=list(REGISTER_SCALE),
                    help="文章の硬さ。SKILL.md §3 で決めてから指定する（必須）")
    ap.add_argument("--selfcheck", action="store_true",
                    help="手動チェックの候補を抽出して一覧にする")
    ap.add_argument("--diff", action="store_true",
                    help="推敲前後の2ファイルを取り、数値・固有名の保存を検査する")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fail-over", type=float, default=None,
                    help="このスコアを超えたら exit 1")
    a = ap.parse_args()

    def read(p: str) -> str:
        return sys.stdin.read() if p == "-" else open(p, encoding="utf-8").read()

    if a.diff:
        if len(a.files) != 2:
            ap.error("--diff は推敲前と推敲後の2ファイルを取る")
        print(render_diff(a.files[0], read(a.files[0]),
                          a.files[1], read(a.files[1])))
        return 0

    # レジスタを既定値で埋めると、硬さを決める判断が一度も行われない。
    if not a.register:
        ap.error("--register が必要（academic / standard / casual）。"
                 "SKILL.md §3 の表で決めてから指定する")

    results, checks = {}, {}
    for p in a.files:
        raw = read(p)
        results[p] = analyze(raw, a.register)
        if a.selfcheck:
            checks[p] = selfcheck(raw)

    if a.json:
        for p, r in results.items():
            if a.selfcheck:
                r["selfcheck"] = [{"key": k, "title": t, "candidates": c}
                                  for k, t, c in checks[p]]
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print("\n\n".join(render(p, r, checks.get(p) if a.selfcheck else None)
                          for p, r in results.items()))

    if a.fail_over is not None:
        worst = max(r["score"] for r in results.values())
        return 1 if worst > a.fail_over else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
