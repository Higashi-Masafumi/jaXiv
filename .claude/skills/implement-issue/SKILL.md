---
name: implement-issue
description: GitHub Issue 番号を受け取り、仕様に沿って実装・動作確認し、証跡付きの PR を出す。「#42 を実装して」「/implement-issue 42」で使う。
argument-hint: <issue番号>
user-invocable: true
---

# 手順（Issue 番号: $ARGUMENTS）

0. 準備: 次をすべて確かめる。1つでも欠けていれば作業を始めず、何が足りないかを報告して止まる。
   - Playwright MCP のツール（`mcp__playwright__browser_navigate`、録画用の `browser_start_video` / `browser_stop_video`）が使えること
   - フロントエンド http://localhost:5173 と API http://localhost:8001 が応答すること（`supabase start` / `docker compose up --watch` / `cd frontend && npm run dev`）
   - 作業ツリーがクリーンであること
1. `gh issue view $ARGUMENTS` で Issue を読む。`Depends on #N` の Issue が未マージなら止まって報告する。
   `git fetch origin && git switch -c agent/issue-$ARGUMENTS origin/main` でブランチを切る。
2. コードを読んで計画を立て、要約を `gh issue comment $ARGUMENTS` でコメントする。
   仕様が曖昧か矛盾していれば推測で埋めず、質問をコメントして止まる。
3. 受け入れ条件からテストを先に書き、失敗を確認してから実装する。CLAUDE.md の規約と自動生成手順（マイグレーション、openapi、hey-openapi）に従う。
4. 検証シナリオ（`yaml evidence` ブロック）を Playwright MCP で実際に操作して確かめ、ID ごとの証跡を `.agent/evidence/issue-$ARGUMENTS/` に保存する。
   - `kind: screenshot` → `<ID>.png`
   - `kind: video` → `<ID>.webm`
5. すべてのシナリオの証跡がそろったら、commit して `git push -u origin HEAD` し、`.github/pull_request_template.md` の見出しに沿った本文で PR を作る。
   ```bash
   gh pr create --title "<type>: <説明>" --body-file <file> \
     --label review:<Issue と同じ区分> \
     --attach '.agent/evidence/issue-$ARGUMENTS/S1.png#S1' --attach .agent/evidence/issue-$ARGUMENTS/S2.webm
   ```
   本文の検証結果表の「証跡」列には `![S1](./.agent/evidence/issue-$ARGUMENTS/S1.png)` のように参照を書く（`--attach` がアップロード先に書き換える）。
6. 証跡がそろわないときは PR を出さず、何が撮れなかったかを報告する。
