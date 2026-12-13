---
title: jaxiv-layout-analysis
emoji: 📃
colorFrom: blue
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
license: agpl-3.0
short_description: PDF Layout Analysis service using DocLayout-YOLO
---

## PDFブログ用の原文抽出

`POST /analyze/blog-document` に PDF を multipart の `file` として送ると、Docling の読み順、節とブロックのID、図表・キャプション・数式の出典位置を返します。ページ番号は1始まりです。座標はPDFポイントで、左上を原点とする `[left, top, right, bottom]` です。文書のSHA-256とページ・座標を組み合わせて原本上の証拠を指します。

ページの状態は `native`（文字層）、`ocr`（ローカル OCR）、`mixed`（両方）、`unavailable`（本文未取得）です。変換や認識の不確かさはページの `issues` とブロックの `uncertain` に出ます。図表の領域とキャプションの領域は個別に返します。変換器は初回に公開モデルをダウンロードし、OCR とレイアウト分析はローカルで実行します。

実モデルの回帰テストでは、[BERT 論文](https://aclanthology.org/N19-1423/) の PDF または先頭7ページを `JAXIV_PUBLIC_PDF` に指定します。テスト内で1ページ目を画像化し、文字のないページも作ってローカル OCR と確認不能の状態を検証します。

```bash
uv run python -m unittest discover -s tests -p test_blog_document.py -v
```
