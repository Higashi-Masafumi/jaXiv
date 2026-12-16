# ライセンス

## jaXiv のライセンス

jaXiv のソースコードは、GNU Affero General Public License v3.0（AGPL-3.0）で公開しています。全文はリポジトリの [LICENSE](https://github.com/Higashi-Masafumi/jaXiv/blob/main/LICENSE) にあります（原文は [GNU のページ](https://www.gnu.org/licenses/agpl-3.0.html)）。

Copyright (C) 2025-2026 東 真史

AGPL-3.0 に従い、このサービスを利用するすべての方は、いま稼働している版のソースコードを入手できます。

## 稼働中の版のソースコード

ソースコードは [GitHub のリポジトリ](https://github.com/Higashi-Masafumi/jaXiv) で公開しています。いま稼働している版は、次のコミットです。

| 部分                               | 稼働中のコミット    |
| ---------------------------------- | ------------------- |
| 画面（Cloudflare Workers）         | {{frontend_commit}} |
| API と生成処理（Google Cloud Run） | {{backend_commit}}  |

構築の手順はリポジトリの README、`backend/Dockerfile.render`、`cloudbuild.yaml`、`frontend/wrangler.jsonc` にあります。依存パッケージの版は `backend/uv.lock` と `frontend/package-lock.json` で固定しています。API キーなどの秘密情報と利用者のデータは、ソースコードに含めていません。

## 第三者のソフトウェアとモデル

PDF の処理と日本語PDF（レイアウトを保った翻訳）に、次のソフトウェアとモデルを使っています。いずれもサーバー上で使い、ソースは改変せずに依存パッケージとして使っています（jaXiv 側から設定や振る舞いを変えている部分は、jaXiv のソースコードに含まれます）。

| 名前                                                                                                        | 版                          | 著作権者・配布元                                                                                                                      | ライセンス | 用途                                   |
| ----------------------------------------------------------------------------------------------------------- | --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- | ---------- | -------------------------------------- |
| [PyMuPDF](https://github.com/pymupdf/PyMuPDF)                                                               | 1.28.0                      | Artifex Software, Inc.                                                                                                                | AGPL-3.0   | PDF の検査と描画                       |
| [BabelDOC](https://github.com/funstory-ai/BabelDOC/tree/v0.8.1)                                             | 0.8.1                       | Copyright (C) 2024 funstory.ai limited                                                                                                | AGPL-3.0   | レイアウトを保った翻訳と組版           |
| [DocLayout-YOLO DocStructBench（ONNX 版）](https://huggingface.co/wybxc/DocLayout-YOLO-DocStructBench-onnx) | BabelDOC 0.8.1 が指定する版 | 重み: [juliozhao/DocLayout-YOLO-DocStructBench](https://huggingface.co/juliozhao/DocLayout-YOLO-DocStructBench)、ONNX への変換: wybxc | Apache-2.0 | ページのレイアウト解析（モデルの重み） |

DocLayout-YOLO のプログラム（[opendatalab/DocLayout-YOLO](https://github.com/opendatalab/DocLayout-YOLO)、AGPL-3.0）は使っていません。モデルの重みは、BabelDOC が自身のプログラムで読み込みます。

## フォント

日本語PDF の組版に使うフォントです。[BabelDOC-Assets](https://github.com/funstory-ai/BabelDOC-Assets) から取得したもので、生成した PDF には使った文字だけを埋め込みます。

| フォント                                                                                           | 版           | 著作権表示                                                             | ライセンス  |
| -------------------------------------------------------------------------------------------------- | ------------ | ---------------------------------------------------------------------- | ----------- |
| [Source Han Sans](https://github.com/Pal3love/Source-Han-TrueType)（CN・HK・JP・KR・TW）           | 2.004        | © 2014-2021 Adobe, with Reserved Font Name 'Source'                    | SIL OFL 1.1 |
| [Source Han Serif](https://github.com/Pal3love/Source-Han-TrueType)（CN・HK・JP・KR・TW）          | 2.003        | © 2017-2024 Adobe, with Reserved Font Name 'Source'                    | SIL OFL 1.1 |
| [Noto Sans・Noto Serif](https://github.com/notofonts/latin-greek-cyrillic)                         | 2.013〜2.015 | Copyright 2022 The Noto Project Authors                                | SIL OFL 1.1 |
| [Go Noto Kurrent](https://github.com/satbyy/go-noto-universal)                                     | 2.012        | Copyright 2022 The Noto Project Authors                                | SIL OFL 1.1 |
| [LXGW WenKai GB](https://github.com/lxgw/LxgwWenKaiGB)・[TC](https://github.com/lxgw/LxgwWenkaiTC) | 1.520        | Copyright 2022-2025 LXGW, Copyright 2020 The Klee Project Authors      | SIL OFL 1.1 |
| [Klee One](https://github.com/fontworks-fonts/Klee)                                                | 1.000        | Copyright 2020 The Klee Project Authors                                | SIL OFL 1.1 |
| [MaruBuri](https://help.naver.com/service/30016/contents/18088?osType=PC)                          | 1.000        | Copyright (c) 2010 NAVER Corporation, with Reserved Font Name MaruBuri | SIL OFL 1.1 |

このほか BabelDOC は、文字コードの対応表（CMap、BabelDOC-Assets が配布）と、トークン数の計算に使うデータ（[tiktoken](https://github.com/openai/tiktoken) の cl100k_base）をサーバー上で使います。どちらも配布元に利用条件の記載がないため、確認を続けています。

## ライセンスの本文

- [GNU Affero General Public License v3.0](https://www.gnu.org/licenses/agpl-3.0.html)
- [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0)
- [SIL Open Font License 1.1](https://openfontlicense.org/open-font-license-official-text/)

## 条件をどう満たしているか

- **AGPL-3.0（jaXiv・PyMuPDF・BabelDOC）**: jaXiv 全体を AGPL-3.0 で公開し、稼働中の版のソースコードを上のコミットから入手できるようにしています。PyMuPDF と BabelDOC のソースコードは、それぞれの配布元から記載の版で入手できます。
- **Apache-2.0（モデルの重み）**: 重みはサーバー上でだけ使い、利用者には配布していません。著作権者・配布元とライセンスの本文をここに示しています。
- **SIL OFL 1.1（フォント）**: フォントはサーバー上で組版に使い、フォントそのものを販売・配布していません。生成した PDF へのフォントの埋め込みは、OFL が認めている使い方です。フォントを改変していないため、予約フォント名の制限は当たりません。
