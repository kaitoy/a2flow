# GCP デモ環境デプロイ改善タスクリスト

## 前提・要件

- Google Cloud の単一 VM 上で Docker Compose（`compose.yml` + `compose.https.yml` + `compose.demo.yml`）を使って A2Flow のパブリックデモ環境を稼働する。
- 稼働コストはなるべく低く抑える。
- ユーザーは HTTPS でアクセスしてサインアップし、自分のテナントでデモデータを試す。LLM API キーはユーザー自身が登録して使う（運営者の LLM キーは一切使わない）。
- テナントごとの専用 URL（`https://<tenant>.<domain>`）でもアクセス・ログインできるようにする。
- デモ用ドメインの DNS は **Cloudflare** で管理する。
- DB・スキル・MCP キャッシュは毎日リセットし、TLS 証明書（`caddy-data`）は維持する。

## 対象ファイル

- `compose.demo.yml`
- `compose.https.yml`（必要に応じて）
- `scripts/create-demo-vm.sh`
- `backend/config.py`
- `backend/infrastructure/bootstrap.py`
- `backend/infrastructure/mcp_transport_tls.py`
- （関連テスト・ドキュメント）

---

## タスク一覧

### [x] Task 1: バックエンド — System Settings の環境変数オーバーライド追加（`DEFAULT_TENANT_LLM_MODE` / `MAX_TENANTS`）

**背景・問題**
- `SystemSettings.default_tenant_llm_mode` の初期値は `system_default`（`backend/models/system_settings.py`）。
- `apply_system_settings_env_overrides()`（`backend/infrastructure/bootstrap.py`）が `SMTP_*` と `SYSTEM_DEFAULT_LLM_*` にしか対応していないため、サインアップした新規テナントが `system_default` モードで作られ、テナント管理者が自前の LLM API キーを登録できない（`TenantService.update()` が 403 を返す）。
- また `max_tenants` も日次リセットで消えるため、オープンサインアップ時のテナント数上限を維持できない。

**やること**
- `backend/config.py` の `Settings` に `default_tenant_llm_mode: str | None = None` と `max_tenants: int | None = None` を追加（空文字を `None` 扱いする validator にも含める）。
- `backend/infrastructure/bootstrap.py` の `_SYSTEM_SETTINGS_ENV_GROUPS` に両設定を追加し、起動時に `SystemSettings` へ反映されるようにする（既存グループと同じく不正値は警告ログを出してスキップ）。
- `backend/tests/` に起動時オーバーライドと不正値スキップのユニットテストを追加し、`pytest` / `ruff` / `mypy` を通す。
- 必要なら `website/docs/operations/configuration.md` にも反映する。

---

### [x] Task 2: バックエンド — `mcp_transport_tls.py` の CA 変更検知バグ修正

**背景・問題**
- `backend/infrastructure/mcp_transport_tls.py` の `_is_still_usable()` は `certificate.issuer != ca.certificate.subject`（Subject DN の文字列一致）しか確認していない。
- 日次リセットで `pgdata` を消去して新しい Root CA が同じ CN (`A2Flow MCP Approval CA`) で再生成された際、`mcp-tls` ボリュームに前日の `server.crt` が残っていると、古い CA 署名のまま有効と誤判定されて再発行されない。その結果 `backend` ⇄ `mcp-proxy` 間の mTLS が全滅する。

**やること**
- `_is_still_usable()` で `ca.certificate` による実際の署名検証（`certificate.verify_directly_issued_by(ca.certificate)` 等）を行うように修正する。
- 同じ CN で別鍵ペアの Root CA が生成されたときに `server.crt` / `client.crt` が再発行されることを検証するユニットテストを `backend/tests/` に追加し、`pytest` / `ruff` / `mypy` を通す。

---

### [ ] Task 3: テナント専用サブドメイン URL（`*.<domain>`）の HTTPS / TLS 終端対応（Cloudflare DNS-01）

**背景・問題**
- サインアップ完了画面（`backend/routers/auth.py` の `tenant_url`）および通知メール内リンク（`backend/services/notification_dispatch.py`）は `https://<tenant>.<host>` を返す。
- 現在の `compose.https.yml` は `{$$APP_BASE_URL}` 単一ホストのみで HTTP-01 証明書を取得する構成のため、テナントサブドメインで TLS 終端・ログインができない。

**やること**
- Cloudflare DNS を使った **DNS-01 チャレンジによるワイルドカード証明書**（`caddy-dns/cloudflare` プラグイン入り Caddy イメージ）で `APP_BASE_URL` のホストと `*.<host>` の両方を TLS 終端する構成を設計・実装する。
  - Caddy 用の軽量 Dockerfile（`caddy:2.11.9-builder` で `xcaddy build --with github.com/caddy-dns/cloudflare`）またはオーバーライド構成を用意し、他イメージと同様にビルド・push 手順へ組み込む。
  - `.env` に `CLOUDFLARE_API_TOKEN`（対象 Zone の `DNS:Edit` のみ権限付与）を渡す構成にする。
  - Caddyfile でメインホストとワイルドカードサブドメインの両方を受け、`ingress:8080` へプロキシする（`Host` / `X-Forwarded-Proto` を維持）。
- ドメイン構成（ルートドメイン `a2flow-demo.example` かサブドメイン `demo.example.com` か）に応じて、Cloudflare Proxy（オレンジ雲）ON/OFF の注意点もドキュメント・コメントに明記する：
  - 2 階層目（`*.demo.example.com`）は Cloudflare Free の Universal SSL 対象外のため **DNS Only（グレー雲）** にする。
  - ルートドメイン（`*.a2flow-demo.example`）なら Proxy ON + Full (Strict) で Cloudflare Free WAF も利用可能（SSE への影響は要確認）。
- 必要なら `backend` に `FORWARDED_ALLOW_IPS` 設定を検討する（SSO 時の余分なリダイレクト回避）。

---

### [ ] Task 4: `compose.demo.yml` の見直し（設定・セキュリティ・メモリ節約・リソース制限）

**やること**
- 環境変数の追加・強化：
  - `DEFAULT_TENANT_LLM_MODE: "tenant_admin"`
  - `MAX_TENANTS: ${MAX_TENANTS:-50}`（日次リセット後も上限を維持）
  - `OIDC_ALLOWED_PRIVATE_HOSTS: ""`（`compose.yml` の `keycloak.localhost` 継承を無効化）
  - `GEMINI_API_KEY: ""`、`SYSTEM_DEFAULT_LLM_MODEL: ""`（システム LLM 誤用の完全防止）
  - `SMTP_ENABLED: "true"` および `SMTP_HOST:?` / `SMTP_FROM_EMAIL:?` 等の必須化（設定漏れでサインアップボタンが黙って消えるのを防ぐ）
- メモリ節約：
  - `backend` に `EMAIL_WORKER_IN_PROCESS: "true"` を設定し、別プロセスの `worker` コンテナを無効化（`profiles: ["disabled"]` 等）して ~100–150MB 削減。
  - `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `SESSION_RUNNER_CONCURRENCY` / `EXECUTION_MAX_PARALLEL_SESSIONS` を小型 VM 向けに絞る。
- リソース制限・悪用対策：
  - `mcp-proxy`（任意コード実行環境）を中心に各コンテナへ `mem_limit` / `cpus` / `pids_limit` を設定する。
  - `SESSION_FILE_MAX_BYTES` / `SESSION_FILES_MAX_TOTAL_BYTES` / `KNOWLEDGE_SOURCE_MAX_BYTES` をデモ向けに小さめに制限する。
- コメントのビルド手順に `--platform linux/amd64` を追記し、Task 3 の Caddy イメージビルド手順と Cloudflare 用 `.env` 項目も反映する。

---

### [ ] Task 5: `scripts/create-demo-vm.sh` の見直し（コスト最適化・日次リセット堅牢化）

**やること**
- コスト最適化：
  - `--boot-disk-type pd-standard --boot-disk-size 30GB` に変更（`us-central1` の Always Free 枠で $0/月、かつ容量 +10GB）。
  - `compute addresses create` と `compute instances create` の両方に `--network-tier=STANDARD` を追加。
  - マシンタイプ（`e2-small` Spot vs `e2-micro` Always Free 非 Spot）のデフォルト・コメントを確定する。
- 日次リセット cron（`/etc/cron.d/a2flow-reset`）の堅牢化：
  - `PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin` を明記。
  - `docker volume rm -f` に `a2flow_mcp-tls` を追加。
  - `docker compose pull -q` 失敗時でも `docker compose up -d` が止まらないよう、`pull` を `down` の前に回すか `|| true` にする。
  - `up -d` 後に `docker image prune -f` を実行してディスク枯渇を防ぐ。
- その他：
  - `apt-get install -y --no-install-recommends git cron` に変更。
  - FW ルールに `udp:443`（HTTP/3 用）を追加するか検討。
  - 出力されるセットアップ手順に `sudo chmod 600 .env` と、Cloudflare の A レコード 2 本（メインホスト＋ワイルドカード `*`）設定手順を追記。

---

### [ ] Task 6: パブリック公開向けの悪用対策確認（レート制限・隔離）

**やること**
- `/api/v1/auth/signup` への IP レート制限方針を確定・実装する：
  - Cloudflare Proxy ON（ルートドメイン構成）なら Cloudflare Free の WAF Rate Limiting ルールを利用。
  - DNS Only（2 階層サブドメイン構成）なら Caddy イメージにレート制限プラグインを組み込むか、バックエンド/リバースプロキシでの制限を検討。
- GCP 側運用の最終確認：
  - デモ専用の GCP プロジェクトに隔離（`default-allow-internal` 経由での他 VM への到達防止）。
  - Budget Alert は通知のみで課金停止しない点を確認し、必要に応じてエグレスや異常時の停止手順を把握しておく。
