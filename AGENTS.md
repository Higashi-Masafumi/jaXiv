# AGENTS.md

Codex と Claude Code の共通ルール。プロジェクト構成・開発手順・コーディング規約は [CLAUDE.md](CLAUDE.md) を参照する。

## 役割分担
- **Codex**: ユーザーとの壁打ちで仕様を固め、`$spec-writer` で GitHub Issue を起票するまでを担当する。
- **Claude Code**: `/implement-issue <番号>` で Issue を読み、実装・動作確認・証跡付き PR 作成までを担当する。
- エージェント同士は会話しない。受け渡しは Issue 本文だけで行う。

## 仕様を作るセッションのルール（Codex）
- コードを書かない。ファイルを編集しない。読むのはよい。
- Issue に書くのは What と契約まで（目的 / 仕様 / アーキテクチャ上の契約 / 受け入れ条件 / 検証シナリオ）。関数単位の手順やコード片は書かない。
- 未決事項が残っている Issue は起票しない。
- 1 Issue = 1 PR。粒度は `.agents/skills/spec-writer/references/sizing.md` に従う。

## 実装するセッションのルール（Claude Code）
- 仕様と契約は Issue に従い、実装方法はコードを読んだうえで自分で決める。
- 仕様が曖昧・矛盾していれば推測で埋めず、Issue に質問をコメントして止まる。
- 検証シナリオの証跡がそろわない限り PR を出さない。

## ラベル
| ラベル | 意味 |
| --- | --- |
| `agent:ready` | 仕様が確定し、Claude Code が着手してよい子 Issue |
| `review:light` | 証跡と AI レビューを見てマージする |
| `review:deep` | 人間がコードまで読む |
| `env:local` | 画面操作や手元の環境が必要。ローカルの Mac で実装する |
| `env:cloud` | ユニットテストだけで確かめられる。クラウドでも実装できる |
