---
title: デモデータ
sidebar_position: 4
---

# デモデータ

管理者は、承認つきで状態を変える 3 つの例 — 「EC2 インスタンスを起動する」例、「GKE の Pod を再起動する」例、「Azure Key Vault のシークレットをローテーションする」例 — に必要なものを一式、自分のテナントにロードできます。一つずつ手で登録しなくても、すぐに動かせるものが手元にある状態になります。**Default** テナントを含め、どのテナントでもロードでき、テナントごとに別々のコピーが作られます。この 3 つの例の[ワークフロー](../guides/workflows.md)自体はあえて登録しません。これらはワークフローを生成するための材料で、実際に生成するところからの手順が[ウォークスルー](./walkthrough.mdx)です。別に、エージェントと書類を作って承認に回すワークフローが 1 件、すぐ実行できる状態で入ります。そのほかに架空の実行履歴も登録されるので、[ダッシュボード](../guides/dashboard.md)には最初から数値が表示されます。

## ロードする {#loading-it}

1. そのテナントの管理者でログインします。上位管理者は、先にアプリバーのテナントセレクタでテナントを選びます。
2. 管理サイドバーの**管理者設定**を開きます。
3. **デモデータ**の**デモデータをロード**を押し、ダイアログの**デモデータをロード**で確定します。

表示が「このテナントにロード済みです。」に変わります。あとでもう一度**デモデータをロード**を押しても問題ありません。その後に削除されたデモレコードが復元され、残りはそのままです。

- **デモユーザーのパスワードは誰も知りません。** [代理ログイン](../concepts/impersonation.md)で使います。**ユーザー**を開き、そのアカウントの行で**代理ログイン**を押して確定します。そのアカウントで直接ログインしたい場合は、先にユーザーのページでパスワードを設定してください。
- **認証情報は最初はプレースホルダーです。** 各デモシークレットには、[シークレット](../guides/secrets.md)のページで本物の値を入れるまで `REPLACE_ME` が入っています。**Default** テナントに限り、デプロイの運用者があらかじめ値を用意しておくこともできます。[設定](../operations/configuration.md#demo-data)を参照してください。その値がほかのテナントにコピーされることはありません。
- **AWS のツールは `us-east-1` を操作します。** ほかのリージョンを使うには、`AWS MCP Server` の [MCP サーバー](../guides/mcp-servers.md)のページで、環境変数の `AWS_REGION` を変更します。
- AWS のシークレットには、AWS のアクセスキー ID とシークレットアクセスキーを入れます。ツールが行う操作の権限に加えて、マネージド AWS MCP エンドポイントを呼び出す権限が必要です。
- Google Cloud のシークレットには、Google Cloud の認証情報 JSON を 1 行にして入れます。サービスアカウントの鍵か、OAuth クライアント ID とシークレットで一度ログインしたあとに `gcloud` が書き出す authorized-user JSON のどちらかを入れます。GKE MCP サーバーはここからアクセストークンを発行します。Google の MCP サーバーは API キーを受け付けません。入手方法は [Google Cloud の MCP サーバー](../guides/mcp-servers.md#google-cloud-mcp-servers)を参照してください。
- Azure のシークレットには、Azure のサービスプリンシパルを入れます。`az ad sp create-for-rbac` が表示するテナント、アプリのクライアント ID、クライアントシークレットをそのまま入れます。デモでシークレットをローテーションする Key Vault に対して、`Microsoft.KeyVault/vaults/secrets/readMetadata/action` と `Microsoft.KeyVault/vaults/secrets/setSecret/action` のデータアクションだけを持つカスタムロールを付与しておいてください。アクセスポリシー方式の Key Vault なら、シークレットの権限は **List** と **Set** だけを付与します。組み込みの **Key Vault Secrets Officer** ロールでも動きますが、すべてのシークレットの値まで読めてしまいます。

⚠️ AWS・GKE・Azure の MCP サーバーは、読み取りだけでなく、**状態を変える**操作を実行できます。AWS MCP サーバーの認証情報は実際の AWS リソースを作成・削除でき、GKE MCP サーバーの身元は実際のクラスタでワークロードのローリング再起動や Pod の削除を行え、Azure MCP サーバーのサービスプリンシパルは Key Vault のシークレットを書き込めます。いずれも使い捨てのアカウントか、権限を絞った認証情報を使ってください。実際のプロバイダにまったく触れずにデモを試す方法は、下の[試してみる](#trying-it-out)を参照してください。

## 登録されるもの {#what-gets-registered}

- **[エージェントスキル](../guides/agent-skills.md) `Demo AWS EC2 Launch`** — インスタンスの構成を聞き取り、それについて管理職の明示的な承認を得てから、MCP ツールでインスタンスを起動します。リポジトリはロード後にバックグラウンドで clone するので、使えるようになるまでの間スキルは `クローン中` と表示されます。
- **[エージェントスキル](../guides/agent-skills.md) `Demo GKE Pod Restart`** — 対象(プロジェクト・クラスタ・namespace・そして Deployment/StatefulSet 名か単一の Pod 名のいずれか)をユーザーと合意し、その対象について管理職の明示的な承認を得てから、既定では GKE MCP Server でワークロードをローリング再起動し、ユーザーが1つの Pod だけを望む場合はその Pod を削除して所有コントローラーに再作成させ、結果を報告します。リポジトリの clone も同じ仕組みなので、最初は同様に `クローン中` と表示されます。
- **[エージェントスキル](../guides/agent-skills.md) `Demo Azure Key Vault Secret Rotation`** — Key Vault と、その中にある既存のシークレットをユーザーと合意し、そのシークレットについて管理職の明示的な承認を得てから、新しく生成したランダムな値をシークレットの新しいバージョンとして Azure MCP Server で書き込み、新しいバージョンの作成日時を報告します。値はチャットに表示しません。リポジトリの clone も同じ仕組みなので、最初は同様に `クローン中` と表示されます。
- **[MCP サーバー](../guides/mcp-servers.md) `AWS MCP Server`** — AWS のマネージド AWS MCP Server に接続する `stdio` サーバーです。EC2 のツールはここから来ます。
- **[MCP サーバー](../guides/mcp-servers.md) `GKE MCP Server`** — Google Cloud のマネージド GKE(Google Kubernetes Engine)MCP サーバーのフルエンドポイントに接続する `streamable_http` サーバーです。`Authorization` ヘッダーは `Bearer ${gcp-token:demo-gcp-credentials/GOOGLE_CREDENTIALS_JSON}` なので、接続のたびに `demo-gcp-credentials` シークレットから発行したばかりのアクセストークンを送ります。ツールはクラスタや Kubernetes リソースを管理でき、ワークロードのローリング再起動や Pod の削除も含まれます。
- **[MCP サーバー](../guides/mcp-servers.md) `Azure MCP Server`** — Microsoft の Azure MCP Server を、Key Vault のツールだけに絞って動かす `stdio` サーバーです。`demo-azure-credentials` シークレットのサービスプリンシパルでサインインし、Key Vault のシークレット・キー・証明書を一覧したり書き込んだりできます。シークレットに対する操作のたびに同意を求め、その質問は実行の開始者に[チャットでの確認](../guides/workflow-executions.md#mcp-server-confirmations)として届きます。ローテーションに対する管理職の承認とは別に求められます。デモのスキルは設計エージェントにこのツールへ「質問する」印を付けるよう伝えるので、ツールを使うタスクはそれぞれ開始者の再開を待ちます。新しいシークレットの値は Key Vault に届くまでにエージェントの会話を通るので、実行のチャットはシークレットと同じように扱ってください。
- **[MCP サーバー](../guides/mcp-servers.md) `EC2 Cost Estimator`** — Python の[スクリプトサーバー](../guides/mcp-servers.md#writing-a-script)です。指定したリージョンの価格を AWS の価格表からその場で取得し、EC2 インスタンスタイプのオンデマンド月額を見積もるツール(`estimate_monthly_cost`)と、複数のタイプを安い順に並べるツール(`compare_instance_types`)を提供します。**パッケージ**で `boto3` をインストールし、`demo-aws-credentials` シークレットを使います。そのため**テスト実行**で試すには、AWS の価格表を読む権限(`pricing:GetProducts`)を持つ認証情報が必要です。読み取りしか行いません。
- **[MCP サーバー](../guides/mcp-servers.md) `Kubernetes Manifest Toolkit`** — JavaScript のスクリプトサーバーです。Kubernetes マニフェストに必須項目の抜けがないかを確認するツール(`validate_manifest`)と、Deployment・StatefulSet・DaemonSet をローリング再起動するパッチを作るツール(`build_restart_patch`)を提供します。**パッケージ**で `js-yaml` をインストールします。認証情報は不要で、クラスタには接続しないので、**テスト実行**ですぐに試せます。
- **[MCP サーバー](../guides/mcp-servers.md) `Secret Value Generator`** — JavaScript のスクリプトサーバーです。暗号論的に安全なランダムなシークレット値を生成するツール(`generate_secret_value`)を1つだけ提供します。パッケージのインストールも認証情報も不要で、Azure には接続しないので、**テスト実行**ですぐに試せます。
- **[ナレッジベース](../guides/knowledge-bases.md) `AWS EC2 Pricing`** — ソースを 1 つ持ちます。`ec2-on-demand-pricing.pdf` という価格表で、[ウォークスルー](./walkthrough.mdx)で選べる 10 種類のインスタンスタイプについて、`us-east-1`・`us-east-2`・`us-west-2` でのオンデマンドの時間単価と月額、vCPU、メモリ、それにストレージとパブリック IP の料金が載っています。数値はデモ用の参考値です。ソースは**未読**の状態で登録されるので、誰かがソースの**読み込む**を押すまで、ナレッジベースにページはありません。ウォークスルーでは AWS の開発者がこの操作をします。EC2 起動のワークフローにリンクすると、申請するインスタンスの費用にエージェントが答えられるようになります。
- **[シークレット](../guides/secrets.md) `demo-aws-credentials`** — AWS MCP Server が読む、AWS のアクセスキー ID とシークレットアクセスキーです。
- **[シークレット](../guides/secrets.md) `demo-gcp-credentials`** — GKE MCP Server がアクセストークンを発行する元になる、Google Cloud の認証情報 JSON です。
- **[シークレット](../guides/secrets.md) `demo-azure-credentials`** — Azure MCP Server がサインインに使う、Azure サービスプリンシパルのテナント ID・クライアント ID・クライアントシークレットです。
- **[ツールモック](../guides/tool-mocks.md)** — デモ実行で副作用のあるツールのスタブです。AWS MCP Server の `aws___call_aws` と `aws___run_script`(どちらも起動成功を返す)、GKE MCP Server の `patch_k8s_resource`(ローリング再起動成功を返す)と `delete_k8s_resource`(Pod 削除成功を返す)、Azure MCP Server の `keyvault_secret_get`(Key Vault のシークレット一覧を返す)と `keyvault_secret_create`(新しいシークレットバージョンを返す)、および組み込みの `request_approval`(承認済みを返す)。下書きの実行の**実行**ダイアログで選ぶと、AWS や実際の GKE クラスタ、実際の Key Vault に触れることも管理職の承認を待つこともなく、3 つのワークフローのどれも最後まで動きます。
- **[タグ](../guides/tags.md)** `AWS`・`GCP`・`Azure` — それぞれ[アクセス制御タグ](../guides/tags.md#access-control-tags)です。`Demo AWS Group`/`Demo GCP Group`/`Demo Azure Group` のメンバー(および管理者、上位管理者)以外には、そのプロバイダのタグが付いた上記のレコードは見えません。`EC2 Cost Estimator` と `AWS EC2 Pricing` ナレッジベースには `AWS`、`Kubernetes Manifest Toolkit` には `GCP`、`Secret Value Generator` には `Azure` が付いており、それぞれが補助するプロバイダのレコードと同じ扱いになります。`Approval Required` は 3 つのエージェントスキルすべてに付く普通のタグで、何も制限しません。
- **実行履歴つきの[ワークフロー](../guides/workflows.md)** — 公開済みのワークフロー 4 件（`Provision Dev EC2 Instance`、`Launch GPU Training Instance`、`Restart Crashlooping GKE Pod`、`Rotate Database Password`）と、その約 90 日分の過去の実行・タスク・承認です。[ダッシュボード](../guides/dashboard.md)に表示する中身を用意するためのもので、表示専用です。タスクテンプレートがないので実行しても意味のある処理は行われず、これらの実行のチャットは空です。いくつかの実行は常に進行中でデモの承認者を待っているため、その承認者の **承認** にも依頼が並びます。履歴はデモデータをロードした時点を終点とするので、日が経つにつれてダッシュボードの直近の数値は空いていきます。最新にしたいときは、デモデータを[クリア](#clearing-it)してからロードし直してください。クリアせずにロードし直しても履歴はそのままです。これらのワークフローで自分で開始した実行は、どちらの場合も消えずに残ります。
- **[ワークフロー](../guides/workflows.md) `Prepare Business Trip Request`** — すぐ実行できるワークフローです。組み込みの `A2Flow` [エージェントスキル](../guides/agent-skills.md)の上に、生成と公開まで済ませてあります。実行すると、フォームで出張の内容を聞き、申請書をチャットで表示・編集できる[書類](../guides/workflow-executions.md#documents-for-approval)として下書きし、その版をそのまま `Demo Approvers` の[承認](../guides/approvals.md#documents-to-decide-on)に回し、承認されたら PDF か Word のコピーをセッションに加えます。`requester` ロールを持つユーザーなら誰でも（たとえば `demo-aws-requester`）実行でき、どちらのデモ承認者でも判断できます。実行履歴とタグはありません。
- **デモユーザーとグループ:**

| ユーザー | ロール | アクセス制御グループ | 役割 |
|---|---|---|---|
| `demo-aws-developer` | 開発者 | `Demo AWS Group` | EC2 起動ワークフローを生成する |
| `demo-aws-reviewer` | レビュアー | `Demo AWS Group` | EC2 起動ワークフローを公開する |
| `demo-aws-requester` | 依頼者 | `Demo AWS Group` | EC2 起動ワークフローを実行する |
| `demo-gcp-developer` | 開発者 | `Demo GCP Group` | GKE Pod 再起動ワークフローを生成する |
| `demo-gcp-reviewer` | レビュアー | `Demo GCP Group` | GKE Pod 再起動ワークフローを公開する |
| `demo-gcp-requester` | 依頼者 | `Demo GCP Group` | GKE Pod 再起動ワークフローを実行する |
| `demo-azure-developer` | 開発者 | `Demo Azure Group` | シークレットローテーションワークフローを生成する |
| `demo-azure-reviewer` | レビュアー | `Demo Azure Group` | シークレットローテーションワークフローを公開する |
| `demo-azure-requester` | 依頼者 | `Demo Azure Group` | シークレットローテーションワークフローを実行する |
| `demo-approver-1`、`demo-approver-2` | 承認者 | `Demo Approvers`(3 つのタグすべて) | 起動、Pod の再起動、またはローテーションを承認する |

いずれもロールを直接は持ちません。それぞれ[ユーザーグループ](../guides/users-and-groups.md#user-groups) `Demo Developers`、`Demo Reviewers`、`Demo Requesters`、`Demo Approvers` から継承します。AWS・GCP・Azure の3人組はそれぞれ、もう一つのグループ `Demo AWS Group`・`Demo GCP Group`・`Demo Azure Group` のいずれかにも所属します。このグループはロールを一切付与せず、対応するアクセス制御タグを保持するためだけに存在するので、その3人組だけがそのプロバイダのタグ付きレコードを見られ、それ以外には見えません。ただし管理者(または上位管理者)は例外で、[アクセス制御タグを完全に素通り](../guides/tags.md#access-control-tags)するため、グループに所属する必要すらありません。`Demo Approvers` 自体は `AWS`・`GCP`・`Azure` の 3 つのアクセス制御タグを直接持ちます。承認者は特定のプロバイダに縛られる立場ではないためで、これにより 3 つのデモワークフローのどれから来た承認依頼でも、デモ承認者のどちらかを宛先にできます。

## 試してみる {#trying-it-out}

どの例も、生成、公開、実行、承認、結果の確認までを一気に通す手順が[ウォークスルー](./walkthrough.mdx)です。管理者で一度ログインし、デモアカウントを順に[代理ログイン](../concepts/impersonation.md)で演じます。誰が何をするかは上の表のとおりです。

`Demo AWS Group`・`Demo GCP Group`・`Demo Azure Group` はそれぞれ自分のプロバイダのレコードしか見えないため、`demo-aws-developer` は `Demo GKE Pod Restart` を開けず、`demo-gcp-developer` は `Demo Azure Key Vault Secret Rotation` を開けません。`Demo Approvers` は 3 つのアクセス制御タグすべてを直接持っているので、承認者アカウントはどの例でもどちらでも構いません。GKE の例を実際に動かすには、実際の GKE クラスタに届く権限を持つ身元の認証情報が `demo-gcp-credentials` シークレットに入っている必要があります。ローテーションを実際に動かすには、`demo-azure-credentials` のサービスプリンシパルが実際の Key Vault のシークレットを書き込める必要があります。

**AWS アカウントも GKE クラスタも Key Vault もない場合。** 公開せず、`下書き` のまま実行してください。開発者であるそのプロバイダの開発者アカウント(`demo-aws-developer`、`demo-gcp-developer`、`demo-azure-developer`)はそれができ、[ツールモック](../guides/tool-mocks.md)を選べる**実行**ダイアログが出るのは下書きの実行のときだけです。**モックツール**に並ぶ同梱のスタブ(起動用の `aws___call_aws` または `aws___run_script`、Pod 再起動用の `patch_k8s_resource` または `delete_k8s_resource`、ローテーション用の `keyvault_secret_get` と `keyvault_secret_create`、`request_approval`)にチェックを入れれば、実際のプロバイダに届くことも人の承認を待つこともなく、ワークフローが最後まで動きます。ローテーションのモックを選んだ場合は Key Vault のシークレット一覧も作り物になるので、その中から `db-password` を選んでください。

## クリアする {#clearing-it}

**管理者設定**の**デモデータ**で**デモデータをクリア**を押し、ダイアログの**デモデータをクリア**で確定します。デモレコードは自分のテナントからだけ削除され、ほかのテナントのコピーには影響しません。

意図的に残るものが 2 つあります。ほかから依存されるようになったデモレコード(デモスキルの上に作られたワークフローなど)は削除せずに残し、残した件数はクリア後のメッセージに表示されます。レコードを作成したデモユーザーはユーザー一覧から消えますが、そのレコード上では引き続き名前が表示されます。残ったレコードを削除するには、それに依存しているものを先に削除してから、もう一度クリアしてください。
