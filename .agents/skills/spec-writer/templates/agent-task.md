## 目的
（誰のどんな課題を解くか。1〜3行）

## 仕様
- 振る舞いを箇条書き。実装手段は書かない

## アーキテクチャ上の契約
- 配置するレイヤー / 守るインターフェースと型 / 依存の向き / 不変条件

## 受け入れ条件
- Given … When … Then …

## 検証シナリオ
（kind は screenshot | video | test。画面操作のない変更は test で、確かめるテストを steps に書く）
```yaml evidence
- id: S1
  kind: screenshot
  steps: "/settings を開く → 通知トグルを ON → 保存 → リロード"
  expect: "リロード後もトグルが ON"
- id: S2
  kind: video
  steps: "S1 の操作を通しで録画"
  expect: "保存トーストが表示される"
```

## レビュー区分
light | deep

## 依存
（なければ「なし」。あれば `Depends on #N`）

## 非目標

## 未決事項
（空でなければ起票しない）
