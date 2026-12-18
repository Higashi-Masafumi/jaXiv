# jaXiv 応募資料（Q6）

Applied AI Engineer 選考の Q6 向け資料です。A4・3 枚の PDF を Markdown から作ります。

## ファイル

| パス | 内容 |
|---|---|
| `jaxiv-q6.md` | 本文 |
| `style.css` | 印刷用スタイル |
| `jaxiv-q6.pdf` | 提出用 PDF |
| `diagrams/*.drawio` | インフラ構成・AI 処理フローの draw.io ソース |
| `images/` | UI キャプチャ |

## 再生成

図は `diagrams/*.drawio` を draw.io で直接編集します。ビルド時に SVG を生成します。

前提：draw.io デスクトップアプリ、pandoc、Google Chrome。

```sh
./build.sh
```
