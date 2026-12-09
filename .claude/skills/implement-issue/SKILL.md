---
name: implement-issue
description: GitHub Issue 番号を受け取り、仕様に沿って実装・動作確認し、証跡付きの PR を出す。「#42 を実装して」「/implement-issue 42」で使う。
argument-hint: <issue番号>
user-invocable: true
---

# 手順（Issue 番号: $ARGUMENTS）

0. `gh issue view $ARGUMENTS` で Issue を読む。`Depends on #N` の Issue が未マージなら止まって報告する。
1. 準備: 次を確かめる。1つでも欠けていれば作業を始めず、何が足りないかを報告して止まる。
   - 常に: 作業ツリーがクリーンであること
   - 検証シナリオに `screenshot` / `video` があるとき（`env:local`）のみ:
     - Playwright MCP のツール（`mcp__playwright__browser_navigate`、`video` があれば録画用の `browser_start_video` / `browser_stop_video`）が使えること
     - フロントエンド http://localhost:5173 と API http://localhost:8001 が応答すること（`supabase start` / `docker compose up --watch` / `cd frontend && npm run dev`）
     - `gh --version` が 2.99 以上であること（`gh pr create --attach` に必要）
   準備ができたら `git fetch origin && git switch -c agent/issue-$ARGUMENTS origin/main` でブランチを切る。
2. コードを読んで計画を立て、要約を `gh issue comment $ARGUMENTS` でコメントする。
   仕様が曖昧か矛盾していれば推測で埋めず、質問をコメントして止まる。
   Issue が実装手段（制約の書き方など）まで指定していて CLAUDE.md や `.claude/rules/` のコーディング規約に反する場合は、規約を優先し、その旨を計画のコメントに書く。
3. 受け入れ条件からテストを先に書き、失敗を確認してから実装する。CLAUDE.md の規約と自動生成手順（マイグレーション、openapi、hey-openapi）に従う。
4. 検証シナリオ（`yaml evidence` ブロック）を実際に確かめ、ID ごとの証跡を `.agent/evidence/issue-$ARGUMENTS/` に保存する。
   - `kind: screenshot` → Playwright MCP で操作して `<ID>.png`
   - `kind: video` → Playwright MCP で録画して `<ID>.webm`
   - `kind: test` → 該当テストを実行し、コマンドと結果の要約を PR 本文の検証結果表に書く（ファイル添付は不要）
5. すべてのシナリオの証跡がそろったら、commit して `git push -u origin HEAD` し、`.github/pull_request_template.md` の見出しに沿った本文で PR を作る。
   ```bash
   gh pr create --title "<type>: <説明>" --body-file <file> \
     --label review:<Issue と同じ区分> \
     --attach '.agent/evidence/issue-$ARGUMENTS/S1.png#S1' --attach .agent/evidence/issue-$ARGUMENTS/S2.webm
   ```
   本文の検証結果表の「証跡」列には `![S1](./.agent/evidence/issue-$ARGUMENTS/S1.png)` のように参照を書く（`--attach` がアップロード先に書き換える）。
   `kind: test` だけの Issue では `--attach` を付けない。
6. 証跡がそろわないときは PR を出さず、何が撮れなかったかを報告する。
