# skills

Claude Code などのコーディングエージェント向けの Agent Skills 置き場。

各スキルは `skills/<name>/SKILL.md` を起点とした自己完結のディレクトリで、参照ドキュメントや検査スクリプトを同梱している。

## Index

| Skill | 説明 |
|---|---|
| [japanese-writing](skills/japanese-writing) | 日本語の文章から「AIっぽさ」を排除して書く／推敲する。体言止め・極端な短文・動詞の比喩・敬体常体の混在・記号の多用といった生成AI特有の癖を検出して直す。判定は「教科書テスト」（その一文を教科書や査読済み論文に置いて浮かないか）で行い、`scripts/aicheck.py` による機械的なスコアリングと、機械では判定できない項目の自己申告を併用する。 |

## Installation

[skills CLI](https://github.com/vercel-labs/skills) を使う。

リポジトリ全体（すべてのスキル）を入れる場合:

```bash
npx skills add syuya2036/skills
```

スキルを指定する場合:

```bash
npx skills add syuya2036/skills --skill japanese-writing
```

サブディレクトリを直接指定してもよい:

```bash
npx skills add https://github.com/syuya2036/skills/tree/main/skills/japanese-writing
```

エージェントとインストール先の指定:

```bash
# Claude Code にグローバル（~/.claude/skills/）で入れる
npx skills add syuya2036/skills --skill japanese-writing -a claude-code -g -y
```

`-a` で対象エージェント、`-g` でグローバル（省略時はプロジェクトローカル）、`-y` で対話プロンプトの省略。

### 手動でインストールする場合

`skills/<name>/` をそのまま `~/.claude/skills/<name>/`（グローバル）または `.claude/skills/<name>/`（プロジェクト）にコピーする。

```bash
git clone https://github.com/syuya2036/skills.git
cp -r skills/japanese-writing ~/.claude/skills/
```

## Usage

インストール後はエージェントが `SKILL.md` の `description` に書かれたトリガー条件に応じて自動で読み込む。明示的に使わせたいときは「japanese-writing スキルを使って推敲して」のようにスキル名で指示する。

`japanese-writing` の検査スクリプトは単体でも動く（依存なし、Python 3 のみ）:

```bash
S=skills/japanese-writing/scripts/aicheck.py
python3 $S article.md --register standard --selfcheck   # 通常はこれを使う
python3 $S article.md --register academic               # 論文・技術文書
python3 $S article.md --register standard --json
python3 $S article.md --register standard --fail-over 15   # CI用
python3 $S --diff before.md after.md                    # 推敲で数値・固有名が消えていないかを検査
```

`--register` は `academic` / `standard` / `casual` から選ぶ。既定値はなく、指定は必須である。レジスタによって平均文長の下限も記号の許容量も変わるため、硬さを決めないまま採点しても意味がない。

`--selfcheck` は、機械では判定できない項目（因果が本当に因果か、抽象語を具体に置換できるかなど）について、判断すべき候補を本文から抜き出して未回答の一覧にする。スコアが低くても、この一覧に答えるまで推敲は終わっていない。

`--fail-over <score>` は閾値を超えたときに非ゼロ終了するので、CI に組み込める。ただしスコアが見ているのはハード制約13件のうち12件と手動チェック10項目のうち2項目であり、通過は合格を意味しない。

## Structure

```
skills/
  <skill-name>/
    SKILL.md          # 本体（YAML frontmatter に name / description）
    references/       # 必要に応じて読み込む参照ドキュメント
    scripts/          # 補助スクリプト
    eval/             # 評価用のフィクスチャとレポート
```

## License

[MIT](LICENSE)
