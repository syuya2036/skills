# skills

Claude Code などのコーディングエージェント向けの Agent Skills 置き場。

各スキルは `skills/<name>/SKILL.md` を起点とした自己完結のディレクトリで、参照ドキュメントや検査スクリプトを同梱している。

## Index

| Skill | 説明 |
|---|---|
| [japanese-writing](skills/japanese-writing) | 日本語の文章から「AIっぽさ」を排除して書く／推敲する。体言止め・極端な短文・動詞の比喩・敬体常体の混在・記号の多用といった生成AI特有の癖を検出して直す。判定は「教科書テスト」（その一文を教科書や査読済み論文に置いて浮かないか）で行い、`scripts/aicheck.py` による機械的なスコアリングを併用する。 |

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
python3 skills/japanese-writing/scripts/aicheck.py path/to/article.md
python3 skills/japanese-writing/scripts/aicheck.py article.md --register casual --json
```

`--register` は `academic` / `standard` / `casual` から選ぶ。`--fail-over <score>` で閾値を超えたときに非ゼロ終了するので、CI に組み込める。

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
