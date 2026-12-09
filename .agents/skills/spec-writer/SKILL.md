---
name: spec-writer
description: 壁打ちで固まった機能を、Claude Code が実装する GitHub Issue（親1つ＋PR単位の子）として起票する。「Issueにして」「起票して」で使う。
---

# 手順
1. 会話から 目的 / 仕様 / アーキテクチャ上の契約 / 受け入れ条件 / 検証シナリオ / 非目標 / 未決事項 を抜き出す。
2. 起票前に未決事項を解消する。判断が必要な点はユーザーに確認し、未決事項が残っている間は起票しない。
   - DB のテーブル・列・制約・権限を追加または変更する場合は、既存のモデルとマイグレーションを確認し、`templates/agent-task.md` の「DB スキーマ契約」に沿って定義を固める。
   - 会話で未確定の DB 設計は、テーブル定義案を示してユーザーと確定する。DB 定義の選択を Claude Code に委ねる記述も未決事項として扱う。
3. `references/sizing.md` に従って PR 単位に分割し、子 Issue ごとにレビュー区分（`review:light` / `review:deep`）と実行環境（`env:local` / `env:cloud`）を決める。
4. 子 Issue を `templates/agent-task.md` の見出しどおりに埋めて一時ファイルに書き出し、次のコマンドで起票する。
   ```bash
   gh issue create --title "<タイトル>" --label agent:ready --label review:<light|deep> --label env:<local|cloud> --body-file <file>
   ```
   依存がある子 Issue は、依存先を先に起票し、本文に `Depends on #N` を書く。
   DB スキーマの正本はスキーマ変更を担当する子 Issue の本文に置く。後続の子 Issue はその Issue を参照する。
5. 親 Issue を作り、子 Issue へのリンクを実装順に並べたチェックリストを書く。親 Issue には `agent:ready` を付けない。
6. 起票した Issue の URL 一覧を返す。

# 書かないこと
- 関数の中身、ファイル内部の実装手順、コード片
  （契約として固定する型やインターフェース、API のパスやスキーマは書いてよい）
