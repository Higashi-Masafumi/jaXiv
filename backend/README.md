# jaXiv Backend

arXiv ID を受け取り、ソースをダウンロードして翻訳・TeX 再コンパイルを行う FastAPI サーバー。

## 構成

- FastAPI + SQLModel / SQLAlchemy (async)
- Postgres（Alembic でマイグレーション管理）
- Qdrant（ベクトル検索）
- TeX コンパイル（`texlive-full` 依存）
- PDF レイアウト解析サービス（`pdf_analysis/`）と連携

ディレクトリは `domain / application / infrastructure / controller` の層構成。

## セットアップ

```bash
pip install uv
uv sync
```

環境変数は `.env` に記載します（`docker-compose.yml` の `env_file` 参照）。

Qdrant / PDF 解析サービスはリポジトリルートの `docker compose up`、Postgres とオブジェクトストレージは Supabase CLI で起動します（詳細は[ルート README](../README.md) 参照）。

## ブログ生成の接続先

既定では、従来どおり `GEMINI_API_KEY` で Gemini Developer API に接続します。Vertex AI を使う場合は、ブログを生成する API またはワーカーに次を設定します。

| 環境変数 | 設定 |
| --- | --- |
| `BLOG_GEMINI_BACKEND` | `vertex` |
| `GOOGLE_CLOUD_PROJECT` | Vertex AI API と請求が有効な Google Cloud プロジェクト ID |
| `GOOGLE_CLOUD_LOCATION` | モデルを利用できるロケーション。既定は `global` |
| `BLOG_GEMINI_MODEL` | 利用するモデル ID。既定は `gemini-3-flash-preview` |

Vertex AI では Application Default Credentials（ADC）を使用します。実行環境に Vertex AI の推論権限を持つ認証情報を設定してください。Render で認証ファイルを使う場合は Secret File として登録し、`GOOGLE_APPLICATION_CREDENTIALS` にファイルのパスを設定します。

ブログ生成の切り替えは、PDF と arXiv のブログに適用されます。独立した図検索と、生成ワーカーのレイアウト維持翻訳は引き続き既存の API キーを使用します。

## 論文チャットの接続先

Cloud Run の論文チャットはサービスアカウントの ADC で Vertex AI に接続します。プロジェクトとロケーションはブログと共通の Google Cloud 設定を使います。

| 環境変数 | 設定 |
| --- | --- |
| `CHAT_GEMINI_BACKEND` | `vertex` または `developer`。未設定時は `GOOGLE_CLOUD_PROJECT` があれば Vertex AI、なければ Developer API |
| `CHAT_GEMINI_MODEL` | 既定は `gemini-3.8-flash` |
| `CHAT_GEMINI_THINKING_LEVEL` | Gemini 3 系の思考レベル。`LOW`（既定）、`MEDIUM`、`HIGH` |

ローカルで Vertex AI を使うには ADC と `GOOGLE_CLOUD_PROJECT` を設定します。Developer API を使う場合は `CHAT_GEMINI_BACKEND=developer` と `GEMINI_API_KEY` を設定します。

## オブジェクトストレージ（翻訳 PDF・図表）

翻訳済み PDF とブログ図表は S3 互換のオブジェクトストレージへ保存し、公開 URL で配信します。実装は `infrastructure/s3/` にあり、`IFileStorageRepository` / `IFigureStorageRepository` を満たします。エンドポイントと認証情報を差し替えるだけで **Cloudflare R2 / AWS S3 / Backblaze B2 / MinIO** など任意の S3 互換プロバイダを利用できます。

本番環境では、公開アセットの配信（下り）が支配的な用途のため **Cloudflare R2** を使用します。バケットは「公開バケット」としてカスタムドメインに紐付け、その配信元 URL を `*_PUBLIC_BASE_URL` に設定します。ローカル開発では Supabase Storage の S3 互換エンドポイントを使用します。

| 環境変数 | 必須 | 説明 |
| --- | --- | --- |
| `S3_ENDPOINT_URL` | ✅ | S3 互換エンドポイント。R2 は `https://<account_id>.r2.cloudflarestorage.com`、ローカルは `http://localhost:54321/storage/v1/s3` |
| `S3_ACCESS_KEY_ID` | ✅ | アクセスキー ID（シークレット） |
| `S3_SECRET_ACCESS_KEY` | ✅ | シークレットアクセスキー（シークレット） |
| `S3_REGION` | - | リージョン。R2 は `auto`、ローカルは `local` |
| `TRANSLATED_ARXIV_BUCKET_NAME` | - | 翻訳 PDF 用バケット名（既定 `translated-arxiv-bucket`） |
| `BLOG_FIGURES_BUCKET_NAME` | - | 図表用バケット名（既定 `blog-figures`） |
| `TRANSLATED_ARXIV_PUBLIC_BASE_URL` | ✅ | 翻訳 PDF バケットの公開配信元 URL（例: `https://pdf.example.com`） |
| `BLOG_FIGURES_PUBLIC_BASE_URL` | ✅ | 図表バケットの公開配信元 URL（例: `https://figures.example.com`） |

### Cloudflare R2 本番構成

| 用途 | バケット | 公開ドメイン |
| --- | --- | --- |
| 翻訳 PDF | `translated-arxiv-bucket` | `https://pdf.jaxiv.utstudent-scienceblog.com` |
| ブログ図表 | `blog-figures` | `https://figures.jaxiv.utstudent-scienceblog.com` |

両バケットは APAC / Standard で作成し、カスタムドメインの最小 TLS バージョンは 1.2 に設定します。`r2.dev` の公開URLは無効化し、CORS は本番フロントエンド、Workers デフォルトURL、ローカル開発元からの `GET` / `HEAD` のみ許可します。

本番用の S3 認証情報は Cloudflare R2 で Object Read & Write 権限のAPIトークンを作成し、上記2バケットのみにスコープします。Access Key ID と Secret Access Key は `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` として本番環境のシークレットに設定し、リポジトリへはコミットしません。

> 既存ファイルの移行は別途。本変更は**新規書き込みのみ** S3 互換ストレージへ切り替えるものです（過去に Supabase Storage に保存済みの URL はそのまま有効）。

### ローカル開発構成

Cloudflare のローカル R2 は Wrangler / Miniflare の Workers binding として提供され、S3 API endpoint としては公開されません。このバックエンドは boto3 の S3 API を利用するため、ローカルでは Supabase Storage の S3 互換エンドポイントを R2 の代替として使用します。

`supabase start` を実行すると、`supabase/config.toml` に定義した次の公開バケットが自動で作成されます。

| 用途 | バケット | 公開 URL |
| --- | --- | --- |
| 翻訳 PDF | `translated-arxiv-bucket` | `http://localhost:54321/storage/v1/object/public/translated-arxiv-bucket` |
| ブログ図表 | `blog-figures` | `http://localhost:54321/storage/v1/object/public/blog-figures` |

S3 のアクセスキーは `supabase status -o env` の `S3_PROTOCOL_ACCESS_KEY_ID` / `S3_PROTOCOL_ACCESS_KEY_SECRET`（ローカル固定値）で、`docker-compose.yml` と `.env.template` に設定済みです。オブジェクトは Supabase Studio（`http://127.0.0.1:54323`）の Storage 画面で確認できます。バケットはアップロードできる MIME タイプを制限していません。ただし過去の Supabase Storage 利用時に作られたバケットが残っている環境では、古い MIME 制限が残っていることがあります。その場合は `storage.buckets.allowed_mime_types` を `null` にしてください。

Supabase Storage は R2 固有機能まで再現する完全なエミュレーターではありません。現在のバックエンドが使う基本的な S3 オブジェクト書き込みと公開読み取りはローカルで確認できますが、R2 の CORS、カスタムドメイン、ライフサイクルなどは Cloudflare 側の環境で確認してください。

## `just` レシピ

`.justfile` に開発用タスクを定義しています。[`just`](https://github.com/casey/just) をインストール後、`backend/` ディレクトリで以下のコマンドが使えます。

| コマンド | 内容 |
| --- | --- |
| `just start` | `uvicorn main:app --host 0.0.0.0 --port 8001 --reload` で起動 |
| `just format` | `ruff check --fix` と `ruff format` を実行 |
| `just lint` | `ruff check` と `mypy` を実行 |
| `just migrate` | `alembic upgrade head` |
| `just rollback` | `alembic downgrade -1` |
| `just gen-migration <name>` | `alembic revision --autogenerate -m "<name>"` でマイグレーションを生成 |
| `just gen-oapi` | `scripts.generate_openapi` を実行して `openapi.json` を更新 |
| `just register-local-worker-secrets` | ローカルの Supabase Vault に、定期起動が Docker Compose のワーカーを呼ぶための値を登録 |

`just` のインストール例:

```bash
# macOS
brew install just
# cargo
cargo install just
```

## Docker イメージ

`texlive-full` のインストールに時間がかかるため、ベースイメージを分離しています。

1. ベースイメージ (`texlive-full` + `uv`) をビルド:

    ```bash
    docker build -f backend/Dockerfile.base -t backend-base:local backend
    ```

2. アプリイメージをビルド:

    ```bash
    docker build \
        -f backend/Dockerfile \
        --build-arg BASE_IMAGE_URL=backend-base:local \
        -t jaxiv-backend:dev \
        backend
    ```

3. 起動:

    ```bash
    docker run --rm -it -p 8000:8000 jaxiv-backend:dev
    ```

## 生成ワーカー

PGMQ の `generation` キューにある生成（翻訳・ブログ）を処理するワーカーは、API とは別の
HTTP サービス（`worker.py`）です。本番は Cloud Run で動かし、Supabase の `pg_cron` が
キューにメッセージがあるときだけ起動エンドポイントを呼びます。

```bash
# backend/ で起動する（API と同じイメージでも、起動コマンドだけ変えて同じように動く）
uv run --extra layout-translation uvicorn worker:app --host 0.0.0.0 --port 8080

# 1 回の起動: キューが空になるか持ち時間に達するまで処理して 200 を返す
curl -X POST http://localhost:8080/api/v1/internal/generation-worker/runs \
    -H "Authorization: Bearer $GENERATION_WORKER_TOKEN"
# => {"processed_messages": 2, "stop_reason": "queue_empty"}
```

- `GENERATION_WORKER_TOKEN` と一致しない、または付いていないリクエストは 401 で拒否し、処理しません。未設定のあいだは 503 を返します。
- 呼び出し元が応答を待たずに切断しても、処理は続きます。
- 1 回の持ち時間は `WORKER_RUN_TIME_BUDGET_SECONDS`（既定 3,540 秒）です。Cloud Run の 60 分のタイムアウトより 1 分早く終わらせます。持ち時間で打ち切ったメッセージは、不可視期間（`WORKER_VISIBILITY_TIMEOUT_SECONDS`）が過ぎると後続の起動が処理し直します。
- 本番イメージ（`Dockerfile.render`）には翻訳用の依存（`layout-translation`）と BabelDOC のモデル・フォントを含めています。起動のたびに取得しません。
- Docker Compose の `worker` はホストの 8002 番で待ち受けます。トークンはローカル専用の固定値 `local-generation-worker-token` です。

### 定期起動（Supabase pg_cron）

マイグレーション `92154a966ec9` が、次の定期起動を作ります。

- `pg_cron` のジョブ `request-generation-worker-run` が、毎分 `generation_worker.request_run_if_messages_ready()` を実行します。ジョブは `postgres` DB にだけ登録します（`pg_cron` は `cron.database_name` の DB でしか動かないため。統合テストの使い捨て DB には登録しません）。
- この関数は、`generation` キューにいま配信できるメッセージがあるときだけ、Vault の値を使って起動エンドポイントを `pg_net` で呼びます。処理中や再試行待ちのメッセージは不可視なので、それしかないときは呼びません。クライアントロール（`anon`・`authenticated`）からは使えません。
- `pg_net` はワーカーを起こすだけで、応答は 30 秒しか待ちません（コールドスタートでリクエストが受け付けられるまでの分）。Cloud Run は、呼び出し元が切断した後も、コンテナが応答するまでリクエストを処理中として扱い、CPU を割り当て続けます（実機で確認済み）。`pg_net` のワーカーは、送信中のリクエストがある間は次のリクエストを取り出さず、トランザクションも開いたままにするので、長く待たせないようにしています。
- Cloud Run は最大 1 台・同時 1 件なので、実行中に次の起動が来ると 429 で断られます。キューは実行中の起動が空になるまで処理するので、問題ありません。
- 起動が重なっても、#116 の条件付き確定により結果は 1 回だけ確定します。

Vault には次のキーを登録します。値がないと、配信できるメッセージがあるあいだ毎分のジョブが失敗し（`cron.job_run_details` に残る）、ワーカーは呼ばれません。

| キー | 値 |
| --- | --- |
| `generation_worker_base_url` | ワーカーの URL（パスなし）。本番は Cloud Run サービスの URL、ローカルは `http://host.docker.internal:8002` |
| `generation_worker_token` | 共有シークレット（[次の節](#共有シークレットの登録)） |

ローカルでは `just register-local-worker-secrets` で、Docker Compose のワーカーを指す値を登録します（何度実行してもかまいません）。実際の定期起動を確かめるテストは `uv run pytest -m local_stack` で実行します。`supabase start` と `docker compose up` が必要で、開発用の `postgres` DB を使い、`pg_cron` の周期を待つので 1〜2 分かかります（既定の `pytest` では実行しません）。

### 共有シークレットの登録

同じ値を、受ける側（Cloud Run）と送る側（Supabase）の両方に登録します。

1. 値を作る: `openssl rand -hex 32`
2. Cloud Run: Secret Manager の `jaxiv-generation-worker-token` にバージョンとして追加する（手順は `terraform/README.md`）。Terraform がワーカーの環境変数 `GENERATION_WORKER_TOKEN` として渡す
3. Supabase: ダッシュボードの Vault 画面で、同じ値を `generation_worker_token` として登録する。`generation_worker_base_url` には `terraform output -raw worker_url` の URL を同じ画面で登録する

値はリポジトリ・ログ・Terraform の変数・マイグレーションに置きません。SQL エディタで登録するとクエリの文面に値が残るので、ダッシュボードの画面から登録します。値を変えるときは、Secret Manager と Vault の両方を更新します。

## OpenAPI

`just gen-oapi` で生成される `openapi.json` は、フロントエンドの型生成 (`openapi-ts`) に利用されます。

## アップロード PDF のレイアウト維持翻訳

API とワーカーの両方で `GENERATION_ENABLED_KINDS=["translation"]` を設定すると、
アップロード PDF の日本語翻訳を受け付けます。既定は空の配列です。ワーカーの起動方法は
[生成ワーカー](#生成ワーカー)を参照してください。

翻訳は、ブログ・チャットと同じ Google Cloud プロジェクトの Vertex AI（OpenAI 互換エンドポイント）で
行います。接続先は `GOOGLE_CLOUD_PROJECT` と `GOOGLE_CLOUD_LOCATION`（既定は `global`）で決まり、
翻訳を有効にするときは `GOOGLE_CLOUD_PROJECT` が必須です。`GEMINI_API_KEY` は使いません。
認証は Application Default Credentials（ADC）で、本番は Cloud Run のサービスアカウント、ローカルは
開発者の ADC（`gcloud auth application-default login`）を使います。アクセストークンは送信のたびに
期限を確かめて更新するので、1 時間を超える翻訳でも認証が切れません。ADC を取得・更新できないときは、
ほかの API には送らず、生成の再試行の対象として失敗させます。

既定のモデルは Gemini 3.5 Flash-Lite で、`LAYOUT_TRANSLATION_MODEL` で変えられます（例: `gemini-3.8-flash`）。
送信頻度は `LAYOUT_TRANSLATION_REQUESTS_PER_MINUTE` で指定でき、既定はワーカー1台あたり毎分15リクエストです。
Vertex AI には翻訳対象のテキストが送られます。PDF 原本と訳文は非公開のアップロード PDF 用バケットに保存します。

ローカルで実際に翻訳して確かめるときは、ADC を使えるホストで翻訳用の依存を入れて実行します。

```bash
gcloud auth application-default login
cd backend
GOOGLE_CLOUD_PROJECT=<プロジェクト ID> uv run --extra layout-translation python <検証用スクリプト>
```

再組版は [BabelDOC 0.8.1](https://github.com/funstory-ai/BabelDOC/tree/v0.8.1)（AGPL-3.0）
を使用します。初回の実行時には [DocLayout-YOLO](https://github.com/opendatalab/DocLayout-YOLO) の
レイアウトモデルとフォントを取得します。DocLayout-YOLO のコードは AGPL-3.0 です。
[フォントの配布元とライセンス](https://github.com/funstory-ai/BabelDOC-Assets#fonts-and-licenses)
には Source Han TrueType などの SIL OFL 1.1 フォントが含まれます。本番公開の判断時は
BabelDOC とレイアウトモデルのソース提供条件、および再配布するフォントの個別条件を確認します。

### Mac での検証結果

Gemini 3.5 Flash-Lite で公開論文を全ページ翻訳し、Poppler で原本と訳文を描画して
日本語テキストを抽出しました。ピークメモリは BabelDOC のログ値です。

| 論文 | ページ数 | 所要時間 | ピークメモリ |
| --- | ---: | ---: | ---: |
| [CT Image Segmentation Using FEM with Optimized Boundary Condition](https://doi.org/10.1371/journal.pone.0031116) | 9 | 5分41秒 | 1.85 GB |
| [Development of a Finite Element Model of Decompressive Craniectomy](https://doi.org/10.1371/journal.pone.0102131) | 9 | 4分41秒 | 1.95 GB |
