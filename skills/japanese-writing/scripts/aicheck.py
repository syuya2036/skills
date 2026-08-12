#!/usr/bin/env python3
"""aicheck — 日本語の文章から「AIっぽさ」を機械的に検出する。

依存なし（標準ライブラリのみ）。形態素解析は使わず、文字種と表層パターンで判定する。
誤検出は前提。スコアは順位付けの道具であって、合否判定の権威ではない。

使い方:
    python3 aicheck.py FILE [FILE ...]
    cat draft.md | python3 aicheck.py -
    python3 aicheck.py draft.md --register academic
    python3 aicheck.py draft.md --json
    python3 aicheck.py draft.md --fail-over 20   # スコア超過で exit 1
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
    "まとめると", "以上が", "本記事では",
    "この記事では", "本稿では以下",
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


HRULE = re.compile(r"^\s*[-=*_]{3,}\s*$", re.M)
TABLE_ROW = re.compile(r"^\s*\|.*$", re.M)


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


OPEN_Q = "「『（(【〈《"
CLOSE_Q = "」』）)】〉》"


def split_sentences(text: str) -> list[str]:
    """引用符・括弧の内側では文を切らない。"""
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
        if buf.strip():
            out.append(buf.strip())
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


REGISTER_SCALE = {
    # 体裁の硬さ。casual では表層の緩さを許すが、文法の破綻は許さない。
    "academic": {"taigen": 1.6, "symbol": 1.5, "cliche": 1.2, "hedge": 1.0},
    "standard": {"taigen": 1.0, "symbol": 1.0, "cliche": 1.0, "hedge": 0.7},
    "casual": {"taigen": 0.5, "symbol": 0.6, "cliche": 0.8, "hedge": 0.4},
}

# SKILL.md §3 の許容量。ここまでは減点しない。
# BANG は「段落に1つまで」なので段落数から算出する（allowance() 参照）。
REGISTER_ALLOWANCE = {
    "academic": {"TAIGEN": 0, "BANG": 0, "NMETA": 0},
    "standard": {"TAIGEN": 0, "BANG": 0, "NMETA": 1},
    "casual": {"TAIGEN": 1, "BANG": None, "NMETA": 2},
}


def analyze(raw: str, register: str = "standard") -> dict:
    scale = REGISTER_SCALE[register]
    allow = dict(REGISTER_ALLOWANCE[register])
    doc = strip_noise(raw)
    # 見出し・箇条書き・表・引用を除いた地の文だけを対象にする。
    # 見出しの体言止めや表中の短い語句は文章の問題ではない。
    text = "\n".join(body_lines(doc))
    sentences = split_sentences(doc)
    doc_chars = max(visible_len(doc), 1)
    chars = max(visible_len(text), 1)
    n = max(len(sentences), 1)
    prose_ratio = chars / doc_chars
    paragraphs = max(1, len([b for b in re.split(r"\n\s*\n", text) if b.strip()]))
    if allow.get("BANG") is None:  # casual の「段落に1つまで」
        allow["BANG"] = paragraphs

    warnings: list[str] = []
    w = fence_warning(raw)
    if w:
        warnings.append(w)

    findings: list[Finding] = []

    def add(code, label, hits, weight, flat=False, cap=6, advisory=False):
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
                    [str(h) for h in hits[:cap]], flat, advisory)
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
                Finding(
                    "MIX",
                    f"敬体と常体の混在（少数派 {minor_ratio:.0%}）",
                    1,
                    18.0,
                    [s for s in minority[:6]],
                    flat=True,
                )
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

    kata = KATAKANA_WORD.findall(text)
    kata_density = len(kata) / (chars / 1000)
    if kata_density > 35:
        findings.append(
            Finding("KATAKANA", f"カタカナ語が多い（{len(kata)}語 / {chars}字）",
                    len(kata), 0.6, sorted(set(kata), key=len, reverse=True)[:8])
        )

    # --- リズム ---
    lengths = [visible_len(core(s)) for s in sentences]
    mean = statistics.fmean(lengths) if lengths else 0.0
    sd = statistics.pstdev(lengths) if len(lengths) > 1 else 0.0
    cv = sd / mean if mean else 0.0

    # 均一なだけなら悪ではない。短い文が等間隔に並ぶときに読み味が機械的になる。
    if len(sentences) >= 8 and (cv < 0.33 or (cv < 0.45 and mean < 30)):
        findings.append(
            Finding("RHYTHM", f"文長が均一（平均{mean:.0f}字 変動係数{cv:.2f}）",
                    1, 12.0, flat=True)
        )
    short = [s for s, L in zip(sentences, lengths) if L < 18]
    if len(sentences) >= 8 and len(short) / n > 0.32:
        findings.append(
            Finding("SHORT", f"短文が多い（18字未満 {len(short)}/{n}文）",
                    1, 10.0, short[:6], flat=True)
        )
    if mean > 70:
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

    # 境界は SKILL.md §4 の「0〜15：合格 / 16〜35：要修正 / 36〜：不合格」に合わせる。
    if score <= 15:
        verdict = "合格（人が書いたものとして読める）"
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
        "findings": [
            {
                "code": f.code,
                "label": f.label,
                "count": f.count,
                "penalty": round(f.penalty, 1),
                "advisory": f.advisory,
                "samples": f.samples,
            }
            for f in sorted(findings, key=lambda x: (x.advisory, -x.penalty))
        ],
    }


def render(path: str, r: dict) -> str:
    out = [
        f"=== {path} ===",
        f"地の文{r['chars']}字 / 全体{r['doc_chars']}字（{r['prose_ratio']:.0%}） / "
        f"{r['sentences']}文 / 平均{r['mean_len']}字 / 変動係数{r['cv']}",
        f"敬体{r['keitai']} 常体{r['joutai']} 体言止め{r['taigen']}",
        f"スコア {r['score']}（{r['register']}）→ {r['verdict']}",
    ]
    for w in r.get("warnings", []):
        out.append(f"  !! {w}")

    scored = [f for f in r["findings"] if not f["advisory"]]
    advisory = [f for f in r["findings"] if f["advisory"]]

    if not scored:
        out.append("  指摘なし")
    for f in scored:
        out.append(f"  [{f['code']:<9}] {f['label']}  -{f['penalty']}")
        for s in f["samples"]:
            out.append(f"      · {s[:60]}")

    if advisory:
        out.append("  --- 要目視（減点なし。辞書どおりの用法なら残す） ---")
        for f in advisory:
            out.append(f"  [{f['code']:<9}] {f['label']}")
            out.append("      · " + "、".join(s[:20] for s in f["samples"]))
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="日本語文章のAIっぽさ検査")
    ap.add_argument("files", nargs="+", help="対象ファイル（- で標準入力）")
    ap.add_argument("--register", choices=list(REGISTER_SCALE), default="standard")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fail-over", type=float, default=None,
                    help="このスコアを超えたら exit 1")
    a = ap.parse_args()

    results = {}
    for p in a.files:
        raw = sys.stdin.read() if p == "-" else open(p, encoding="utf-8").read()
        results[p] = analyze(raw, a.register)

    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print("\n\n".join(render(p, r) for p, r in results.items()))

    if a.fail_over is not None:
        worst = max(r["score"] for r in results.values())
        return 1 if worst > a.fail_over else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
