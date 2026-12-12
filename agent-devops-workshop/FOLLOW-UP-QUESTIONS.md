# ワークショップで後から調べる疑問

## Lab 2で出た疑問

### CodexでもADOT Lambda LayerやOpenTelemetryを使える？

Lab 2では、ADOT Lambda LayerでLambdaのトレースとStrandsのspanをつなぎ、CloudWatchで確認する。Codex自身のAPI呼び出しやツール実行も、同じように観測できるかが気になった。

- **現時点の答え** — Codex CLIは `[otel]` 設定からOpenTelemetryでテレメトリを送信できる。CloudWatchに送る場合は、OpenTelemetry Collectorを経由する構成がある。Codexで開発したLambdaを観測する場合は、デプロイ先のLambdaにADOT Layerを付けられる。
- **後で確認すること** — 普段使っているデスクトップ版でも同じ設定が使えるか。Codex自身のテレメトリから、ツール実行の順序や所要時間をどこまで追えるか。

[Codexのテレメトリ設定](https://learn.chatgpt.com/docs/config-file/config-advanced#observability-and-telemetry) · [CloudWatchへのOpenTelemetry送信](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/GettingSetup.html) · [ADOT Lambda Layer](https://aws-otel.github.io/docs/getting-started/lambda/)

### Pythonで関数の上に付く `@` は何をしている？

Lab 1の `@logger.inject_lambda_context(...)` とLab 2の `@tracer.capture_lambda_handler(...)` がきっかけ。関数定義の上に置く `@` はデコレータを適用する構文で、ここではLambdaハンドラーの呼び出しにログやトレースの処理を加えている。

- **後で確認すること** — 簡単なデコレータを自分で書き、`@` を使わずに書くとどうなるか、複数付けた場合にどの順で処理が実行されるかを確かめる。

### X-Rayの検索用インデックス率とは？

CloudWatch Transaction Searchに取り込んだspanを、X-Rayの検索で見つけられるトレースサマリーとしてインデックスに載せる割合。Lab 2の `enable-transaction-search.sh` では、この割合を100%に設定する。

- **後で確認すること** — インデックス率が低いときに、X-RayのAnnotation検索とCloudWatchのspan検索で何が見えるか。取り込み前のトレースサンプリングとの違いも確かめる。 [AWSのTransaction Search設定](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Enable-TransactionSearch.html)

### トレースに `octank-atlas` が出ると何が分かる？

自分の最初のトレースには `atlas.investigation` とBedrockへのHTTP呼び出しがあり、ADOTの送信はHTTP 400だった。教材では `octank-atlas` の下に、Strandsが記録した `invoke_agent Atlas`、`chat`、`execute_tool` がある。

- **後で確認すること** — Transaction Search有効化後のトレースと最初のトレースを見比べる。同じ障害調査で、モデルとツールの実行順、各処理の所要時間、モデル呼び出しごとのトークン数がどこまで分かるかを確かめる。

### なぜ `octank-atlas` はCloudWatchのAgent Observabilityにも出る？

Lab 2では `AgentObservability=enabled` でAtlasのLambda上のADOTを起動し、Strandsが作るOpenTelemetryのspanを `service.name=octank-atlas` として送る。Transaction Searchを有効にしたあと、CloudWatchのAgent Observabilityでモデル呼び出しとツール実行を確認できた。BedrockはAtlasが呼ぶモデルの実行先。

- **後で確認すること** — CloudWatchがどのspan属性を使ってエージェントを識別するか。X-Rayのトレース画面とAgent Observabilityで、同じトレースのどの情報をそれぞれ表示するかを見比べる。 [AWSのエージェントテレメトリ設定](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html)

## Lab 3で出た疑問

### 優先して議論｜手動テスト作成にEvidence GateとReplay Harnessを取り入れられるか？

PBIから手動テスト仕様書を作るSkillを改善している。今のフローでは、必要情報の充足を判断してケースを実行可能・暫定・保留に分け、レビュー後にMarkdownの構造を検証してからレビュー用HTMLを生成する。

- **Evidence Gateの候補** — 既存の構造検証に、実行可能ケースの根拠を確かめるチェックを加える。たとえば後続バッチのケースでは、起動手順と合否の確認先が、入力として渡した承認済み手順や機能仕様の該当箇所を参照しているかを検証する。根拠が足りないケースは実行可能扱いにせず、既存フローの確認・暫定・保留につなぐ。参照先の実在までコードで確認できるか、参照先が主張を支えるかはどこまでレビューで見るかを議論したい。
- **Replay Harnessの候補** — 過去PBIの要件・変更差分・関連仕様と、人が合意した必須観点や期待する業務結果を用意する。同じ入力でSkillの変更前後を再実行し、必須観点の漏れ、根拠のない期待結果、確認・保留すべきケースの扱いを比べる。修正のきっかけになったPBIに加え、別のPBIでも改善するかを見たい。
- **最初に議論したいこと** — 後続バッチが絡むケースを題材に、「実行可能とするための最低条件」と「生成結果の品質を測る採点項目」をそれぞれ一つ決める。2件目以降のPBIで回すベンチマーカーにどう組み込めるか考える。

### Evidence Gateはログとデプロイ履歴の引用をどう確かめる？

- **現時点の答え** — 診断JSONの `evidence` 配列から各要素の `source` を集め、`logs` と `deployments` がそろっているかを確認する。
- **後で確認すること** — `evidence` が空の場合、片方しかない場合、両方ある場合を見比べる。引用元のラベルを実際のツール呼び出しや取得結果と照合しているか、デプロイ時刻まで確認しているかをコードで追う。

[`evidence_sources`](src/contracts.py) · [Lab 3のEvidence Gate](solutions/lab-3/evidence_gate.py)
