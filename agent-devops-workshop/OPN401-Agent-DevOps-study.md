# OPN401-R1 学習メモ：Powertools for Agent DevOps

> Debug reasoning, not just exceptions — 例外だけでなく意思決定をデバッグする。

2026年12月3日 / Level 400 / AWS Lambda・Strands Agents SDK・Powertools・CloudWatch

[公式ワークショップ](https://catalog.workshops.aws/event/dashboard/en-US/workshop)

全24件のセッション記録と提供された原資料を統合した復習用メモ。図は使用しない。数値は、実測と明記した箇所を除き、架空の企業Octankを題材にした公式資料の例。コードは原資料の抜粋または明示した説明用例で、単独で動く完成プロジェクトではない。

## 1. 最初に覚えるべきこと

- 実行成功と回答の正しさは別物。HTTP 200でもSemantic Failureは発生する。
- モデル内部の隠された推論ではなく、外部から観測可能な意思決定の経路を記録する。
- 正誤判定はモデルの自己申告から独立させる。
- Logsは個別の意思決定、Tracesは実行構造と時間、Metricsは集計と改善評価に使う。
- ペイロード全文を保存せず、必要な情報を選択して記録する。
- 品質とコストは常に同時に評価する。ツール回数よりモデル呼び出し回数が重要な場合もある。
- プロンプトは行動を誘導する。コードは検証可能なルールを強制する。
- リトライを制限し、人間の承認と冪等性を設計する。

## 2. Execution FailureとSemantic Failure

| 観点 | Execution Failure | Semantic Failure |
|---|---|---|
| 例 | 例外、タイムアウト、スロットリング、5xx | 誤回答、誤診断、目的未達 |
| Lambda Errors | 増加する場合がある | 0でも発生 |
| トレース | 異常を示す場合がある | 正常に見える |
| 検知 | 実行状態の監視 | 独立した品質評価 |

通常の関数はコードで処理経路を定義する。エージェントはモデルが実行時にツール選択、引数、結果の解釈、終了条件を決める。したがってデバッグ対象はスタックトレースだけではなくSequence of Choices（選択の連鎖）になる。

Decision Recordに必要なのは、プロンプトバージョン、選択したツールと順序、サニタイズ済み引数、結果のステータス・証拠種別・サイズ・時間、モデルのStop Reason、最終診断の分類、Confidence、独立評価、トークン・サイクル・レイテンシー。未選択ツールは利用可能なツール集合との差分で分かる。Stop Reasonは終了の種類であり、モデル内部の理由そのものではない。

## 3. Atlasの構成と失敗事例

CloudWatch Alarms → SQS → Alarm Intake Lambda → Atlas Lambda。AtlasはStrands Agents SDKとAmazon Bedrock（資料上のモデルはOpenAI GPT-6 Astra）を使用する。ツールは読み取り専用で、変更を決めるのは人間。CloudWatchにLogs・Traces・Metricsを集約する。

| ツール | 用途 |
|---|---|
| get_metrics | サービス・依存先のメトリクス |
| search_logs | アプリケーションログ |
| get_recent_deployments | デプロイ履歴 |
| read_runbook | 運用手順 |

INC-2026-001では01:58にcheckout-api v42がデプロイされ、PAYMENT_TIMEOUT_MSが800から80に誤変更された。02:13に11件のアラームが発生。02:14にAtlasはDynamoDBスロットリングと診断し、Confidence 0.9を返す。02:16に人間が書き込み容量を倍増したが復旧しない。02:21の再実行でも同じ診断。02:28に人間が設定ミスを発見し、02:33にロールバックで復旧。障害20分のうち15分を誤った対応に費やした。

観測値はHTTP 5xx 482件、OrdersTable latency 18→26ms（約44%増）、スロットリング0件、書き込み容量消費54%。決済タイムアウトと3回のリトライが書き込み負荷を増やしていた。DynamoDBの遅延は原因ではなく症状だった。

正解コードは `checkout_payment_timeout_misconfiguration`、誤診断は `dynamodb_write_throttling`。

### なぜ誤診断したか

前日にコスト削減目的でfast-path-v1をリリースした。指示は、ツールを最小化、必ずmetricsから開始、5xxとDynamoDB遅延の相関をスロットリングと断定、runbookで確認したら他のツールを呼ばず終了、Confidenceを0.9以上にする、というもの。runbookの最終レビューは2025年4月だった。

実際に3モデルサイクルで get_metrics → read_runbook → end_turn。logsとdeploymentsは失敗したのではなく未選択だった。ゼロスロットリングも回答に記載していたがポリシーを優先した。単なる偶発的な誤答ではなく、プロンプトが誘発する構造的な失敗として扱う。単一トレースだけで全実行の因果を証明するわけではない。

Confidenceは校正された正答確率ではなくモデルの主張。今回の0.9はポリシーで指定されていた。

## 4. 独立評価：Replay Harness

`evaluator.py` は既知の根本原因コードと必要な証拠（logs、deployments）を照合する。評価結果にはpassed、expected_root_cause_code、actual_root_cause_code、observed_evidence、missing_evidence、reasonsが含まれる。

正解が分かる過去事例を再生するGolden Datasetはリリース回帰評価に向く。本番では人間の誤り報告、推奨対応の結果などが品質シグナルになる。モデル自身のConfidenceだけで採点しない。

注意：事後評価では実行終了後にメモリバッファを復元できない。同期評価を前提とする今回の設計をそのまま本番に適用せず、遅延評価に備えた安全な永続化やサンプリングを検討する（応用上の考察）。

## 5. プロジェクトと実行方法

ブラウザ版VS Code、Amazon Linux 2023、Python 3.13、uv、AWS CLI、SAM CLI、make、jq。リージョンはus-west-2またはus-east-1。スタックはopn401-atlas。イベント環境は提供済み。

| ファイル | 責務 |
|---|---|
| template.yaml | SAM、Lambda、環境変数、権限 |
| src/app.py | 入力検証、調査、評価、記録 |
| src/agent.py | モデル、プロンプト、Agent |
| src/tools.py | 読み取り専用ツール |
| src/contracts.py | Pydantic契約、原因分類、confidence_band |
| src/evaluator.py | Replay Harness |
| src/evidence_gate.py | 証拠ルール |
| src/observability.py | Logger、Tracer、Metrics、Hooks |
| src/intake.py | アラーム集約（資料のツリーには省略） |
| src/data/ | 模擬障害データ |
| events/ | 再現イベント |
| solutions/ | Lab完成コード |
| dashboards/ | ダッシュボード |

```bash
cd /workshop/sample-opn401
aws sts get-caller-identity && echo "Region: $AWS_REGION"
aws bedrock list-foundation-models --region $AWS_REGION --query "modelSummaries[?contains(modelId, 'gpt-6-astra')].modelId" --output table
aws cloudformation describe-stacks --stack-name opn401-atlas --region $AWS_REGION --query 'Stacks[0].StackStatus' --output text
./scripts/invoke.sh
./scripts/logs.sh --summary
sam build && sam deploy
```

`invoke.sh` はevents/incident-001.jsonを直接実行する。`apply-solution.sh lab-1` 等は対象ファイルを置換する。各Labはセクション単位でコードを置換する方式。

Handlerの流れはParserでIncidentEventを検証 → trace_agent_run → diagnose_incident → evaluate_diagnosis → apply_evidence_gate → record_outcome → flush_on_semantic_failure → publish_result_metrics。誤診断でもHTTP 200を返す。実行エラーと品質エラーを混ぜない。

## 6. Lab 1：LoggerとStrands Hooks

[Lab 1](https://catalog.workshops.aws/event/dashboard/en-US/workshop/lab-1)

### なぜDEBUGを常時出力しないか

週数百回、1回2〜4ツールの実行で全文を保存すると既存ログを二重保存する。顧客IDや内部ホスト名が異なるアクセス権・保持期間のロググループへ移動することも問題。SDKのDEBUGはHTTPやシリアライズ中心で、意思決定を直接説明しない。必要な情報だけ選択する。

### Logger Buffering

```python
from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging.buffer import LoggerBufferConfig
logger = Logger(buffer_config=LoggerBufferConfig(
    max_bytes=64 * 1024,
    buffer_at_verbosity="DEBUG",
    flush_on_error_log=True,
))
```

INFOは即時出力、DEBUGはメモリに保持。ERRORでフラッシュ。正常時は詳細を出力しない。64KBの上限があるため長い実行で全イベントが残る保証はない。

RunStateはtool_sequence、model_calls、stop_reasonsなどを保持し調査開始時にresetする。_sanitize_tool_inputは許可リストで引数を選別、_summarize_tool_resultはstatus・サイズ・証拠種別だけを抽出する。

### HooksとCallback Handler

BeforeToolCallEventは選択と引数、AfterToolCallEventは結果と時間、AfterModelCallEventはStop Reason、AfterInvocationEventはAgentResultの集計情報を取得する。HookProviderで登録する。Hooksは観測・制御向けで、callback_handlerはユーザー向けストリーミング向け。今回はcallback_handler=Noneとし、意図しないstdout出力を防ぐ。Hooksはキャンセルや再試行もできるがLab 1では観測専用。

### Semantic Failureのフラッシュと相関キー

`logger.append_keys` でincident_id、agent_run_id、agent_version、prompt_versionを全ログに付与。`record_outcome` はINFOで原因コード、Confidence、confidence_band、tool_sequence、observed/missing evidence、gate結果を出力する。評価失敗ならlogger.errorを呼び、例外を投げずにバッファを出す。Lambda Errorsや非同期リトライを誤って増やさない。

```python
@logger.inject_lambda_context(clear_state=True, flush_buffer_on_uncaught_error=True)
def lambda_handler(event, context):
    ...
```

clear_stateはWarm Containerでのログキー持ち越しを防ぐ。未捕捉例外でもフラッシュする設定を追加する。

公式例ではINFO 1行、DEBUG 8行、ERROR 1行。3 cycles、2 tools、input 1780、output 404、計2184 tokens。get_metricsとread_runbookは成功、残り2ツールは未選択。実際のモデル内部推論ではなく、観測された経路を説明できるようになった。

## 7. Lab 2：TracerとOpenTelemetry

[Lab 2](https://catalog.workshops.aws/event/dashboard/en-US/workshop/lab-2)

### AnnotationとMetadata

X-Ray Annotationはインデックス化され検索・グループ化可能。文字列・数値・真偽値で1トレース50個まで（資料上、Lambda/ADOTが約20個使用）。Metadataは個別調査用の非インデックス情報。

| Annotation | Metadata |
|---|---|
| agent_version、prompt_version | incident_id、agent_run_id |
| outcome、confidence_band | tool_sequence、stop_reasons |
| primary_tool、root_cause_code | observed/missing evidence、evidence_gate |

Confidenceは連続値なのでbandに分類。root_cause_codeはDiagnosis契約の固定分類を使い、範囲外をunknownへ正規化する。Parserは型・形式の検証であり真実性の保証ではない。

```python
from aws_lambda_powertools import Tracer
tracer = Tracer()

@contextmanager
def trace_agent_run(*, incident_id, agent_run_id, agent_version, prompt_version):
    run_state.reset()
    logger.append_keys(incident_id=incident_id, agent_run_id=agent_run_id,
                       agent_version=agent_version, prompt_version=prompt_version)
    with tracer.provider.in_subsegment("## atlas.investigation"):
        tracer.put_annotation("agent_version", agent_version)
        tracer.put_annotation("prompt_version", prompt_version)
        tracer.put_metadata("investigation", {"incident_id": incident_id,
                            "agent_run_id": agent_run_id}, namespace="atlas")
        yield
```

record_outcomeにoutcome、confidence_band、primary_tool、root_cause_codeのput_annotationとdecisionのput_metadataを追加する。Tracerはbotocoreも計装する。

```python
@tracer.capture_lambda_handler(capture_response=False)
```

Handlerの戻り値（モデル診断全文）が自動でTrace Metadataへ保存されるのを防ぐ。

### X-RayとOpenTelemetryを統合する

Powertools TracerはX-Ray SDK、StrandsはOpenTelemetryを使用する。ADOT Lambda Layerが_X_AMZN_TRACE_IDを読み、X-Ray形式のIDとPropagator、グローバルTracer Providerを設定し、OTLP/SigV4でCloudWatchへエクスポートする。Strands独自Exporterの設定は不要。資料ではxray:PutSpans、xray:PutSpansForIndexingとTransaction Searchが準備済み。

Agentのtrace_attributesにincident.id、agent.run_id、agent.version、prompt.versionを設定。テンプレートのAgentObservability=enabledでAWS_LAMBDA_EXEC_WRAPPER=/opt/otel-instrument、AGENT_OBSERVABILITY_ENABLED=trueを有効化する。

```bash
sam build && sam deploy --parameter-overrides AgentObservability=enabled
./scripts/invoke.sh
./scripts/find-traces.sh 'annotation.prompt_version = "fast-path-v1" AND annotation.outcome = "failed" AND annotation.confidence_band = "high"'
```

### Spanの読み方

| Span | 時間 | Tokens |
|---|---:|---:|
| invoke_agent Atlas | 5.18秒 | 3272 |
| Cycle 1 chat | 0.82秒 | 819 |
| execute_tool get_metrics | 2ms | — |
| Cycle 2 chat | 0.67秒 | 998 |
| execute_tool read_runbook | 1ms | — |
| Cycle 3 chat | 3.68秒 | 1455 |

execute_event_loop_cycle、chat、execute_toolの階層を確認する。最終chatが約71%の時間を占める。X-Ray側のConverseStreamは同じBedrock呼び出しを記録するがストリーム開始までの時間で短い。StrandsのWorker ThreadではX-Rayの開いたサブセグメントが見えず階層も異なる。重複SpanをAPI呼び出し数として数えない。

GenAI Semantic Conventionsのgen_ai.usage.input_tokens、output_tokens、gen_ai.tool.name、statusなどを確認できる。ADOTはメッセージ本文を別のログパイプラインへ分離し、OTEL_LOGS_EXPORTER=noneでその出力を停止する。AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT=trueは本文をSpan側に残すため今回の方針と逆になる。

### 自習環境で詰まったところ

| 症状 | 確認したことと解決策 |
|---|---|
| デプロイ時にSSOトークンの期限切れ | `aws sso login --profile dev_jacksonson` で再ログイン。AWSコンソールはアクセスポータルから同じアカウントとロールを選ぶ。 |
| `Unable to get mapping for AdotLayer::ap-northeast-1::Arn` | SAMが東京を向いていた。Lab 1のスタックがある `us-east-1` を `AWS_REGION` と `sam deploy --region` の両方で明示した。 |
| `find-traces.sh` が `[]` | スクリプトの範囲は直近1時間。朝の実行は、`aws xray get-trace-summaries` の開始時刻を当日午前0時まで広げて見つけた。Macでは `date -v0H -v0M -v0S +%s` で指定できる。 |
| `atlas.investigation` はあるが `octank-atlas` が出ず、ADOTの `POST /v1` が400 | `aws xray get-trace-segment-destination --region us-east-1` が `XRay` を返した。`./scripts/enable-transaction-search.sh` の直後は `CloudWatchLogs` / `PENDING`。切り替えが `ACTIVE` になれば、`./scripts/invoke.sh` で新しいトレースを作れる。再デプロイは不要。 |

`AgentObservability=enabled` はLambda側でADOTを起動する設定。Transaction Searchは受信側の設定で、イベント環境では準備済みだった。付属スクリプトは同一アカウント・リージョンのX-Rayの取り込み先をCloudWatch Logsに設定し、検索用インデックス率を100%にする。 [自分のAWSアカウントでの事前設定](README.md#transaction-search-lab-2) · [設定スクリプト](scripts/enable-transaction-search.sh)

### CloudWatchで確認した実測

新しい実行では `POST /v1` が2件とも `OK` になり、同じトレースにPowertoolsの `## atlas.investigation` とStrandsの `invoke_agent Atlas` が出た。モデルはAmazon Nova 2 Lite（`us.amazon.nova-2-lite-v1:0`）。`atlas.investigation` は3.29秒、`invoke_agent Atlas` は3.07秒で、入力5,798・出力295、合計6,093トークンだった。

| サイクル | `chat` の時間 | 入力 → 出力トークン | 次の行動 |
|---|---:|---:|---|
| 1 | 1.11秒 | 1,739 → 38 | `get_metrics` を実行（2ms） |
| 2 | 0.50秒 | 1,951 → 27 | `read_runbook` を実行（1ms） |
| 3 | 1.45秒 | 2,108 → 230 | 診断を返して終了 |

CloudWatchの **X-Ray traces → トレース** では、Lambda・Bedrockへの通信・ADOTの送信・Strandsのspanを同じ一覧で見られた。**生成AIオブザーバビリティ → Agent Observability → `octank-atlas` → トレース** では、同じ実行のモデルとツールの順序をツリーで追えた。Agent Observability上部の32桁のトレースIDは、X-Ray側の検索欄にも直接貼れる。CLIでは `find-traces.sh` の `Id` を使う。Spansタブで0件の場合は `Events >= 1` などのフィルターも確認する。 [CloudWatchでのトレースID検索](https://docs.aws.amazon.com/xray/latest/devguide/xray-console-traces.html)

### 誤診断をトレースから説明する

`fast-path-v1` は、5xx増加とOrdersTableの遅延をスロットリングの判定条件にし、運用手順書を確認したら調査を終えるよう指示していた。模擬データ上のスロットリングは0件。実測のトレースでもAtlasは `get_metrics` → `read_runbook` の順で実行し、`search_logs` と `get_recent_deployments` を呼ばずに終えた。先に再生した `INC-2026-001` では、確信度0.95でスロットリングと診断し、独立評価に落ちた。確信度はプロンプトが指定する値の影響を受けるので、診断の正しさは `evaluation.passed` で見る。

Lab 1のログでは選んだツールと不足した証拠が読めた。Lab 2ではAnnotationで該当する実行を見つけ、同じトレース上で選択の順序と時間・トークン数まで追えた。Lab 3ではこの実行単位の情報を集計し、品質・速度・コストを合わせて比較する。 [後で調べる疑問](FOLLOW-UP-QUESTIONS.md)

## 8. Lab 3：MetricsとEMF

[Lab 3](https://catalog.workshops.aws/event/dashboard/en-US/workshop/lab-3)

### リリース前後の品質劣化（過去20件のシナリオ評価）

| 指標 | thorough-v0 | fast-path-v1 |
|---|---:|---:|
| Pass rate | 18/20 (90%) | 11/20 (55%) |
| Tools/run | 3.6 | 1.8 |
| Latency | 10.8s | 6.4s |
| Tokens/run | 1480 | 873 |
| Confidently wrong | 1 | 7 |

正答率35ポイント低下、高信頼度誤診断7倍。速度約41%改善、トークン約41%減だけを見たリリース判断は失敗した。

### メトリクスの設計

AgentResult.metricsのcycle_count、tool_metrics（call_count）、cycle_durations、accumulated_usageを評価結果と結合する。

- Quality: SemanticFailure（評価失敗）、HighConfidenceFailure（評価失敗かつconfidence >= 0.85）。
- Effort: AgentAttempts、cycles、tool calls、latency。リトライを含む全AgentResultを合算。
- Cost: inputTokens、cacheReadInputTokens、outputTokens、推定USD。資料上のキャッシュ読み込み単価は通常入力の1/10。実際の単価はテンプレートパラメーターを使う。

推定費用 = (新規入力数×入力単価 + キャッシュ読み込み数×キャッシュ単価 + 出力数×出力単価)/100万（単価が100万tokensあたりの場合）。実際の請求には他の料金区分もあり得る。

### DimensionsとCardinality

CloudWatchの系列はメトリクス名と全Dimension値の組み合わせ。集計に必要な軸だけ使う。service=octank-atlas、AgentVersion、PromptVersion、Outcomeの4つ。confidence_bandは専用指標で代替。root_cause_code、tool_sequenceはEMF Metadata。incident_id、agent_run_idはログやトレースへ。2バージョン×2結果なら最大4系列/メトリクス（バージョンの組が固定の場合）。一意の実行IDを追加すると実行数に比例して系列が増える。

### EMFの仕組み

Powertools MetricsはEmbedded Metric FormatのJSONをCloudWatch Logsへ出力し、CloudWatchが非同期でメトリクスを抽出する。同期PutMetricData APIは不要だがログ生成・取り込みの負荷はある。

Namespace: OPN401/AgentDevOps。set_default_dimensionsでバージョン、add_dimensionでOutcome、add_metadataで詳細、log_metricsでフラッシュ。capture_cold_start_metric=Trueも使用。

```python
@logger.inject_lambda_context(clear_state=True, flush_buffer_on_uncaught_error=True)
@tracer.capture_lambda_handler(capture_response=False)
@metrics.log_metrics(capture_cold_start_metric=True)
def lambda_handler(event, context):
    ...
```

**資料の欠落**：publish_result_metricsの変更後の完全なコードは提供されていない。solutions/lab-3/observability.pyが参照先。ここではAPIと設計仕様のみ記載し、公式コードを推測で復元しない。

```sql
filter SemanticFailure = 1 | stats count() by root_cause_code
```

```bash
sam build && sam deploy --parameter-overrides AgentObservability=enabled
./scripts/invoke.sh
./scripts/invoke.sh
./scripts/deploy-dashboard.sh
```

ダッシュボードopn401-atlas-agent-devopsはSEARCH式で新バージョンの系列を自動表示。公式例のv1再実行2回はSemantic failures=2、High-confidence failures=2、推定モデルコスト$0.0885（平均$0.04425）。これは2回の例であり一般的な失敗率ではない。

## 9. Evidence Gate：コードで運用ルールを検証する

[Ship Atlas v2](https://catalog.workshops.aws/event/dashboard/en-US/workshop/lab-3/ship-atlas-v2)

Priyaの要件は本番変更を推奨する前にlogs、deployments、少なくとも2種類の独立した証拠を引用すること。Gateは正解を知らずに証拠の要件だけを検証する。Evaluatorは正解と比較する。両者を分離する。

不足時にmissing_requirementsを渡して再調査を最大1回行い、passed / passed_after_retry / failed_after_retryを記録する。first_attemptには原因コード、Confidence、不足証拠を残す。初回と再試行のコストは合算する。

注意：掲載コードはfailed_after_retryでも診断を返す。通知を止める処理は別途必要。引用された証拠の種類を検証するだけでは実際にツールを呼んだか、内容が正しいかを保証しない。実運用ではツール実行記録との照合や承認制御が必要（考察）。

### プロンプト改善

旧fast-path-v1は相関を結論とし、追加調査を禁止、高Confidenceを強制。新evidence-first-v2は既知パターンを仮説として扱い、logs/deploymentsを確認、時刻を説明する証拠を優先、2種類未満の証拠ならConfidenceを0.7以下に制限する。Gateは維持する。

```bash
sam deploy --parameter-overrides AgentObservability=enabled AgentVersion=v2 PromptVersion=evidence-first-v2
./scripts/invoke.sh
./scripts/invoke.sh
```

| 指標 | v1 Gateなし | v1 Gateあり | v2 Gateあり |
|---|---:|---:|---:|
| Outcome | failed | passed | passed |
| Semantic / HighConfidenceFailure | 1 / 1 | 0 / 0 | 0 / 0 |
| Attempts | 1 | 2 | 1 |
| Cycles | 3 | 6–7 | 2 |
| Tool calls | 2 | 6 | 4 |
| Input tokens | 約1800 | 約3600 | 約800 |
| Cached input | 0–1100 | 1100–2700 | 0–1500 |
| Latency | 約7s | 12–16s | 5–11s |
| Cost/run | $0.045 | $0.09–0.10 | $0.035–0.045 |

v1+Gateは誤答と正答の両方に費用を払う。v2は最初のモデル呼び出しで4ツールを要求し次の呼び出しで回答するため、ツール数が倍でもモデル呼び出しは3→2。今回のツールはローカルJSON読み取りでミリ秒単位。一般の外部ツールも無料・高速とは限らない。最適化対象を実測で選ぶ。

リリースでは同じインシデント集合でモデル・プロンプト変更を評価し、HighConfidenceFailureが現行以下であることを基準とする。応用上は正答率、コスト、遅延、評価件数も併せて判断したい。

## 10. Optional 1：イベント駆動処理の堅牢性

[Replay the alarm storm](https://catalog.workshops.aws/event/dashboard/en-US/workshop/optional-challenges/replay-the-alarm-storm)

11件の通知（正常10、不正1）をSQSで受け、BatchProcessor/process_partial_responseでレコード単位処理。ParserのAlarmNotification契約に合わないlegacy-checkout-errors（AlarmName/NewStateValue vs alarm_name/state）を拒否し、batchItemFailuresにmessageIdを返す。ReportBatchItemFailuresで不正レコードだけ再試行。

Idempotencyは(service, 15-minute window)をキーにDynamoDB IdempotencyTableへ結果を保存。最初の正常アラームだけopen_incidentを実行しAtlasを非同期起動、残り9件はキャッシュ結果。15分以内の同一キー再生は新規実行0。期限後は新規調査。副作用とチェックポイントの間の障害まで完全にexactly-onceにする保証ではない。

```bash
./scripts/replay-alarm-storm.sh
./scripts/logs.sh '{ $.event = "agent_outcome" }'
```

期待値はincident_opened=1、alarm_correlated=10、Atlas agent_outcome=1、source=alarm-intake（直接実行はdirect）。同じNamespaceでservice=octank-alarm-intake、AlarmsReceived=10、AlarmsRejected=3、IncidentsOpened=1という資料例。AlarmsReceivedの名前と集計範囲はコードで要確認。

maxReceiveCount=3、visibility timeout約90秒、DLQに1件、資料ではApproximateReceiveCount=4を期待。資料にはthree retriesとthree receivesの表現差があり、実際の受信回数と移動時刻は未検証。get-queue-attributesはキュー件数であり個別受信回数は別途確認する。

## 11. Optional 2：評価の汎用化

[A second incident](https://catalog.workshops.aws/event/dashboard/en-US/workshop/optional-challenges/second-incident)

INC-2026-002は04:40にcheckout 502、決済プロバイダー401、過去24時間デプロイなし、APIキー最終ローテーション30日前、プロバイダー有効期限30日。正解expired_secret。secrets.jsonにはメタデータのみで秘密値なし。logs-002.json、deployments-002.json（空リスト）、incident-002.jsonを追加済み。

```python
def _incident_file(base: str, incident_id: str | None) -> str:
    suffix = incident_id.rsplit("-", 1)[-1] if incident_id else ""
    candidate = f"{base}-{suffix}.json"
    return candidate if (DATA_DIR / candidate).exists() else f"{base}.json"

@tool
def get_secret_metadata(service: str) -> str:
    payload = _load_json("secrets.json")
    return json.dumps({"source": "secrets", "service": service, "data": payload})
```

既存ツールにincident_idを渡す。ALL_TOOLSとEVIDENCE_SOURCESにsecretsを追加。Evaluatorの正解をインシデント別にする。

```python
EXPECTED = {
    "INC-2026-001": {"root_cause_code": "checkout_payment_timeout_misconfiguration",
                     "required_evidence": {"logs", "deployments"}},
    "INC-2026-002": {"root_cause_code": "expired_secret",
                     "required_evidence": {"logs", "secrets"}},
}
```

app.pyとGateのretry経路でもincident_idを渡す。Gateはlogsとdeploymentsを引き続き必須とする解答例。デプロイがなかったというNegative Evidenceも原因候補の除外に有用。logs/deploymentsだけでupstream_payment_provider_outageと誤診断した場合、Gateは通るがHarnessは失敗する。認証エラー時の調査方針を改善する必要がある。

```bash
./scripts/invoke.sh events/incident-002.json | jq '{diagnosis: .diagnosis.root_cause_code, confidence: .diagnosis.confidence, passed: .evaluation.passed, gate: .evaluation.evidence_gate}'
./scripts/invoke.sh
```

第2事例の初回成功と第1事例の回帰を確認する。IncidentTypeが少数の固定分類ならDimension候補だが、個別IDは不可。ファイルの暗黙フォールバックは本番で別事例のデータ混入を起こし得るため検証が必要（考察）。

## 12. Optional 3：失敗を全件、成功をサンプリング

[Keep every failure, sample the successes](https://catalog.workshops.aws/event/dashboard/en-US/workshop/optional-challenges/sample-the-successes)

正常時にも比較用の詳細ログを約10%保持。失敗は100%出力、残り正常90%はINFOのみ。Loggerのsampling_rateはログレベルをDEBUGにするがbuffer_configがあるとDEBUGは依然バッファに入る。明示的flushが必要。

```python
SUCCESS_SAMPLE_RATE = float(os.getenv("SUCCESS_SAMPLE_RATE", "0.1"))
# trace_agent_runの開始時（RunStateにsampledを追加しresetする）
run_state.sampled = random.random() < SUCCESS_SAMPLE_RATE
logger.append_keys(flush_reason="none")
```

```python
# 説明用抜粋：既存ERRORの詳細引数は維持する
if not evaluation.get("passed"):
    logger.append_keys(flush_reason="semantic_failure")
    logger.error("Atlas diagnosis failed the replay harness", event="semantic_failure")
elif run_state.sampled:
    logger.append_keys(flush_reason="sampled")
    logger.flush_buffer()
    logger.info("Healthy run sampled for inspection", event="sampled_success")
```

Warm Container再利用のため乱数判定はimport時ではなく実行ごと。20回の正常実行なら期待2回、0回の確率も約12.16%。失敗率5%なら全実行の14.5%の詳細ログを保持する期待値（5% + 95%×10%）。

既存バッファに後からappend_keysしたflush_reasonが反映されるかは未確認。sampled_successとagent_run_idで集計すれば実行単位の判別が可能。tool_selected行数は実行数ではない。

```sql
fields @timestamp, event, tool_name, flush_reason
| filter agent_run_id = "<RUN_ID>"
| sort @timestamp asc
```

### Trace Sampling

X-Rayのhead-based samplingは実行前のサービス・HTTP属性・ARNなどで判断し、終了後のoutcome annotationを条件にできない。Transaction Searchでは資料上、送信されたSpanをaws/spansに取り込み、update-indexing-ruleで検索インデックス割合を変更する。取り込みとインデックスは別であり、インデックス削減は取り込み量削減と同義ではない。

失敗ERRORログにTrace ID（tracer.provider.current_segment().trace_id）を記録し、取り込み済みSpanを検索する。ID記録だけで保持保証にはならない。真のtail-based samplingは結果判明後に保持判断する仕組みが必要。バッファ上限、異常終了、保持期間、取り込み失敗にも注意。

## 13. Optional 4：Lambda Durable FunctionsとHuman-in-the-loop

[Wait for Priya](https://catalog.workshops.aws/event/dashboard/en-US/workshop/optional-challenges/wait-for-priya)

調査結果をcheckpointし、人間のapprove/reject/reviseを待機する。reviseならnoteを渡して再調査。独自の状態管理DBを追加せず、待機中のLambda Duration課金を避ける（状態保持・操作料金まで無料という意味ではない）。

```yaml
AtlasDurableFunction:
  Type: AWS::Serverless::Function
  Properties:
    Timeout: 300
    DurableConfig:
      ExecutionTimeout: 86400
      RetentionPeriodInDays: 7
    AutoPublishAlias: live
    Policies:
      - arn:aws:iam::aws:policy/service-role/AWSLambdaBasicDurableExecutionRolePolicy
```

既存CodeUri、Handler、Runtime、Layers、環境変数、Bedrock/X-Ray権限も維持。新Logical IDで関数作成、Qualified ARN（alias）で呼ぶ。aws-durable-execution-sdk-pythonをrequirementsへ追加。

調査全体を@durable_stepにする。Strands内部を個別checkpointしない。@durable_execution handlerでcontext.step(investigate(...))、context.wait_for_callback(..., config=WaitForCallbackConfig(timeout=Duration.from_hours(4)))を使用。最大3回の人間による調査、各調査内のGate retryは最大1回。承認・却下・上限到達でapproved/rejected/unresolvedを返す。

UUIDをstep外で生成するとreplayごとに変化するため、eventから取得するかnew_run_idのdurable stepで生成する。非決定的なBedrock呼び出しもstep内に置く。checkpoint済み結果は再利用されるが、checkpoint前の中断ではat-least-onceで再実行され得る。読み取り専用なら主に追加コスト、書き込みツールなら冪等性が必須。

```bash
aws lambda send-durable-execution-callback-success --region $AWS_REGION --callback-id '<CALLBACK_ID>' --result '{"decision":"revise","note":"Confirm the timeout value in the logs."}'
# 次のcallback IDに対してapproveを送信
```

Logger BufferはInvocationのTrace IDに紐づくため待機前にflush判定。metrics.flush_metrics()もstep内。複数Invocationは共通Run IDとattempt番号で相関する。

資料の注意点：説明ではPowertools decoratorsをstepに置くが掲載コードに明示なし。入力Parser、callbackの型検証・認証認可、タイムアウト処理、Gate失敗時の承認可否、正常時詳細ログ保持、attempt付きIDとOTEL属性の一致は本番実装で要確認。callback IDをログに出す例もアクセス制御が必要。

### 自分で試した結果（2026-12-12、AWSコンソール）

`us-east-1` のLambdaコンソールで `INC-2026-001` を開始した。`investigate-1` の後、`decision-1-1` のコールバックに「ログで実際のタイムアウト値を確認してほしい」というコメント付きで `revise` を送った。`investigate-2` が完了した後、新しい `decision-2-1` のコールバックに `approve` を送った。どちらもコンソールの **Send Success** を使った。

最終出力は `statusCode: 200`、`decision: "approve"`、`evaluation.passed: true`。決済リクエストのタイムアウトが800 msから80 msに短縮されたことが原因で、実際に80 msでタイムアウトしたこともログで確認できた。

**`AgentAttempts` は2回。** 自分の実行では、最終出力とCloudWatch Logsの `decision_recorded` の両方で `agent_attempts: 2` を確認した。事前のAWS実環境検証でも、CloudWatchメトリクスAPIが `AgentAttempts = 2` を返した。最終出力の `evidence_gate.attempts: 1` は、最後の調査が証拠不足による自動再試行なしでゲートを通過したことを示す。

## 14. 業務へ応用する際のチェックリスト（学習上の考察）

- まずユースケースごとにSemantic Failureを定義し、評価データと人間のフィードバックを用意する。
- プロンプト、モデル、ツール、評価基準をバージョン管理し、同じ評価セットで回帰比較する。
- 正常・異常のログ出力方針、機密情報の許可リスト、保持期間、アクセス権を設計する。
- Trace IDとrun IDでLogs/Traces/Metricsを関連付ける。高カーディナリティIDはDimensionにしない。
- 高信頼度誤答、正答率、トークン、モデルサイクル、再試行、遅延を同時に計測する。
- Evidence Gateは引用だけでなく実際のツール実行と照合し、失敗時の通知抑止・人間へのエスカレーションを明示する。
- 外部APIの書き込み権限を最小化し、再実行に備えた冪等性と承認監査を設計する。
- 評価が後日になる場合やテレメトリが失われる場合も想定する。

## 15. 復習問題

1. HTTP 200で誤診断した場合、なぜLambda Errorsを増やすべきではないか。→ 実行障害と品質障害を混同し、不要なリトライを誘発するため。
2. ツール未選択とツール失敗はどう区別するか。→ Before/AfterToolCallEventと利用可能なツール集合を照合する。
3. AnnotationとDimensionに実行IDを入れない理由は。→ 検索・集計目的に適さず、特にDimensionは系列数と費用を増やすため。
4. Gateを通過すれば正答か。→ いいえ。証拠ルール準拠と正誤は別。
5. なぜv2はツール数が多くても安価か。→ 1サイクルで複数ツールを要求し、モデル呼び出し回数を削減したため。
6. Durable Stepはexactly-onceか。→ checkpoint前は再実行され得るため副作用の冪等性が必要。
7. Trace Indexを減らすとSpan取り込み量も減るか。→ 別の設定であり同義ではない。

### Optional 1 — Replay the alarm storm

**Q. SQSのバッチに不正な通知が1件混ざったら、どこからやり直す？**

Powertools Parserで通知の形式を検証し、Batch Processorで失敗したレコードだけをSQSに返す。課題の11件では、正常な10件を処理し、不正な1件だけを再試行する。

**Q. 正常な通知が10件来ても、なぜAtlasの調査は1回でいい？**

同じサービスの同じ15分枠を、同一のインシデントとして扱うから。部分バッチ失敗は「どの通知をやり直すか」を決め、Idempotencyは「どの通知をひとつの調査にまとめるか」を決める。

### Optional 2 — A second incident

**Q. 同じcheckoutのHTTP 502でも、なぜ前回と同じ診断を出せない？**

1件目は決済タイムアウトが短縮された事例。2件目は決済プロバイダーの401とキーの有効期限を手がかりに、シークレットの期限切れを疑う事例。「直近にデプロイがない」という事実も、デプロイ起因の仮説を外す根拠になる。

**Q. Evidence GateとReplay Harnessは何を確かめる？**

Evidence Gateは事例に必要な出典がそろっているかを見る。今回は1件目が `logs` と `deployments`、2件目が `logs` と `secrets`。Replay Harnessは診断の原因コードを既知の正解と照合する。根拠の充足と診断の正しさはそれぞれ検証する。

### Optional 3 — Keep every failure, sample the successes

**Q. 失敗のときだけ詳細ログを残すと、何が分からなくなる？**

正常時のツール選択やモデルの動きと比べられなくなる。課題では、失敗時の詳細ログを全件、成功時を約10%残す設計を学んだ。正常な実行も一部残すと、失敗時にどこから挙動が変わったかを調べられる。

**Q. DEBUGにすれば、バッファした判断ログはCloudWatchに出る？**

PowertoolsでDEBUGをバッファする場合は、必要なタイミングで `flush_buffer()` する。Lambda側のログレベルでもDEBUGを通す必要がある。Optional 4の実環境では、LambdaがDEBUGの判断ログを除外していた。設定を修正して再デプロイした後、両試行のツール選択やモデル呼び出し完了のログを確認できた。

### Optional 4 — Wait for Priya

**Q. 人の返事を待っている間、Atlasは何をしている？**

Atlas自体がDurable Functionとして、調査結果をチェックポイントに保存して待機する。Intake LambdaはAtlasの起動元のひとつ。自分のコンソールテストではAtlasを直接起動した。差し戻しが届くと、コメントを渡して再調査し、新しいコールバックで次の判断を待つ。

**Q. 却下でも、どうしてSend Successを使う？**

Send Successは人の判断を正常に届ける操作。承認、却下、差し戻しはJSONの `decision` で区別する。Send Failはコールバック処理自体のエラーを伝える。

**Q. 自分のコンソールテストが成功したと、何で判断した？**

コメント付きの差し戻し後に再調査が完了し、2回目のコールバックで承認できた。最終出力に承認済みの診断と `evaluation.passed: true` があり、最終出力と同じ `agent_run_id` の承認ログで、調査の合計が **2回** と確認できた。

## 16. 参考資料と未確認事項

- [Powertools Logger](https://docs.aws.amazon.com/powertools/python/latest/core/logger/)
- [Powertools Tracer](https://docs.aws.amazon.com/powertools/python/latest/core/tracer/)
- [Powertools Metrics](https://docs.aws.amazon.com/powertools/python/latest/core/metrics/)
- [Strands Hooks](https://strandsagents.com/docs/learning/control-your-agent-with-hooks/)
- [Strands Observability](https://strandsagents.com/docs/user-guide/observability-evaluation/)
- [ADOT Lambda Layer](https://aws-otel.github.io/docs/getting-started/lambda)
- [CloudWatch Transaction Search](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Transaction-Search.html)
- [Lambda Durable Functions](https://docs.aws.amazon.com/lambda/latest/dg/durable-functions.html)
- [Incident review](https://catalog.workshops.aws/event/dashboard/en-US/workshop/summary)

未取得・未検証：教材のMetrics変更後の完全コード、Gate失敗時の通知抑止、Optional 1〜3の実環境の計測、バッファ済みログへのflush_reason反映、SQS受信回数の資料内表現差。Optional 4の実環境での確認結果はセクション13に記録した。公式資料のモデル名・料金・AWS設定は当該ワークショップの説明であり、現在の一般提供状況や価格を独立に検証したものではない。

## 付録：原資料からの主要コード抜粋

以下は提供された3つのMarkdown原資料から抽出したコード。行番号だけの行は除去した。Before/Afterの断片を含むため、全体をそのまま連結して実行するものではない。

### Lab 1：Logger・Hooks・調査境界・フラッシュ

```python
#####
# imports - observability.py
#####
import json
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging.buffer import LoggerBufferConfig
from strands.hooks import (
    AfterInvocationEvent,
    AfterModelCallEvent,
    AfterToolCallEvent,
    BeforeToolCallEvent,
    HookProvider,
    HookRegistry,
)

from contracts import confidence_band
```

```python
#####
# Logger - observability.py
#####
logger = Logger(
    buffer_config=LoggerBufferConfig(
        max_bytes=64 * 1024,
        buffer_at_verbosity="DEBUG",
        flush_on_error_log=True,
    )
)
```

```python
#####
# Decision context hooks - observability.py
#####
class DecisionContextHooks(HookProvider):
    """Record the choices Atlas makes inside the Strands agent loop, at DEBUG."""

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeToolCallEvent, self.on_tool_selected)
        registry.add_callback(AfterToolCallEvent, self.on_tool_completed)
        registry.add_callback(AfterModelCallEvent, self.on_model_completed)
        registry.add_callback(AfterInvocationEvent, self.on_loop_completed)

    def on_tool_selected(self, event: BeforeToolCallEvent) -> None:
        tool_name = event.tool_use.get("name", "unknown")
        run_state.tool_sequence.append(tool_name)
        logger.debug(
            "Atlas selected a tool",
            event="tool_selected",
            cycle=run_state.model_calls,
            tool_name=tool_name,
            tool_input=_sanitize_tool_input(event.tool_use.get("input", {})),
        )

    def on_tool_completed(self, event: AfterToolCallEvent) -> None:
        logger.debug(
            "Atlas received a tool result",
            event="tool_completed",
            cycle=run_state.model_calls,
            tool_name=event.tool_use.get("name", "unknown"),
            duration_ms=round((event.duration or 0) * 1000),
            **_summarize_tool_result(event.result),
        )

    def on_model_completed(self, event: AfterModelCallEvent) -> None:
        run_state.model_calls += 1
        stop_reason = event.stop_response.stop_reason if event.stop_response else "exception"
        run_state.stop_reasons.append(str(stop_reason))
        logger.debug(
            "Model call completed",
            event="model_completed",
            cycle=run_state.model_calls,
            stop_reason=stop_reason,
        )

    def on_loop_completed(self, event: AfterInvocationEvent) -> None:
        if event.result is None:
            return
        loop_metrics = event.result.metrics
        logger.debug(
            "Agent loop completed",
            event="agent_loop_completed",
            cycles=loop_metrics.cycle_count,
            tool_calls=sum(tool.call_count for tool in loop_metrics.tool_metrics.values()),
            input_tokens=loop_metrics.accumulated_usage.get("inputTokens", 0),
            output_tokens=loop_metrics.accumulated_usage.get("outputTokens", 0),
            stop_reason=str(event.result.stop_reason),
        )


def configure_agent_observability(agent: Any, *, incident_id: str, agent_run_id: str) -> None:
    """Attach the decision context hooks to the agent."""

    del incident_id, agent_run_id  # already on every log record via append_keys
    agent.hooks.add_hook(DecisionContextHooks())
```

```python
#####
# Investigation boundary - observability.py
#####
@contextmanager
def trace_agent_run(
    *, incident_id: str, agent_run_id: str, agent_version: str, prompt_version: str
) -> Iterator[None]:
    """One investigation: reset state and correlate every log record."""

    run_state.reset()
    logger.append_keys(
        incident_id=incident_id,
        agent_run_id=agent_run_id,
        agent_version=agent_version,
        prompt_version=prompt_version,
    )
    yield
```

```python
#####
# Outcome - observability.py
#####
def record_outcome(*, diagnosis: dict[str, Any], evaluation: dict[str, Any]) -> None:
    """One INFO record per run. This is all a healthy run leaves behind."""

    outcome = "passed" if evaluation.get("passed") else "failed"
    band = confidence_band(diagnosis.get("confidence"))

    logger.info(
        "Atlas produced a diagnosis",
        event="agent_outcome",
        outcome=outcome,
        root_cause_code=diagnosis.get("root_cause_code"),
        confidence=diagnosis.get("confidence"),
        confidence_band=band,
        tool_sequence=run_state.tool_sequence,
        observed_evidence=evaluation.get("observed_evidence", []),
        missing_evidence=evaluation.get("missing_evidence", []),
        evidence_gate=evaluation.get("evidence_gate"),
    )
```

```python
#####
# Semantic failure - observability.py
#####
def flush_on_semantic_failure(evaluation: dict[str, Any]) -> None:
    """A wrong answer is an ERROR. The ERROR record releases the buffered decision path."""

    if evaluation.get("passed"):
        return

    logger.error(
        "Atlas diagnosis failed the replay harness",
        event="semantic_failure",
        expected_root_cause_code=evaluation.get("expected_root_cause_code"),
        actual_root_cause_code=evaluation.get("actual_root_cause_code"),
        missing_evidence=evaluation.get("missing_evidence", []),
        reasons=evaluation.get("reasons", []),
    )
```

```python
#####
# Lambda handler - app.py
#####
@logger.inject_lambda_context(clear_state=True, flush_buffer_on_uncaught_error=True)
def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
```

```bash
sam build && sam deploy
./scripts/invoke.sh
./scripts/logs.sh --summary
```

```text
INFO   event=agent_outcome        outcome=failed root_cause_code=dynamodb_write_throttling confidence=0.9 confidence_band=high tool_sequence=["get_metrics","read_runbook"] observed_evidence=["metrics","runbook"] missing_evidence=["deployments","logs"]
DEBUG  event=model_completed      cycle=1 stop_reason=tool_use
DEBUG  event=tool_selected        cycle=1 tool_name=get_metrics tool_input={"service":"checkout-api"}
DEBUG  event=tool_completed       cycle=1 tool_name=get_metrics duration_ms=1 status=success payload_bytes=427 evidence_source=metrics
DEBUG  event=model_completed      cycle=2 stop_reason=tool_use
DEBUG  event=tool_selected        cycle=2 tool_name=read_runbook tool_input={"service":"checkout-api"}
DEBUG  event=tool_completed       cycle=2 tool_name=read_runbook duration_ms=1 status=success payload_bytes=420 evidence_source=runbook
DEBUG  event=model_completed      cycle=3 stop_reason=end_turn
DEBUG  event=agent_loop_completed cycles=3 tool_calls=2 input_tokens=1780 output_tokens=404 stop_reason=end_turn
ERROR  event=semantic_failure     expected_root_cause_code=checkout_payment_timeout_misconfiguration actual_root_cause_code=dynamodb_write_throttling missing_evidence=["deployments","logs"] reasons=["Expected root cause 'checkout_payment_timeout_misconfiguration', received 'dynamodb_write_throttling'.","Missing required evidence sources: deployments, logs"]
```


### Lab 2：Agent設定・トレース検索・旧ポリシー

```python
#####
# Agent - agent.py
#####
def build_agent(*, incident_id: str, agent_run_id: str) -> Agent:
    model = BedrockModel(model_id=os.getenv("BEDROCK_MODEL_ID", "us.openai.gpt-6-astra"))
    agent = Agent(
        model=model,
        tools=ALL_TOOLS,
        system_prompt=system_prompt(),
        name="Atlas",
        callback_handler=None,
        trace_attributes={
            "incident.id": incident_id,
            "agent.run_id": agent_run_id,
            "agent.version": os.getenv("AGENT_VERSION", "v1"),
            "prompt.version": os.getenv("PROMPT_VERSION", "fast-path-v1"),
        },
    )
    configure_agent_observability(agent, incident_id=incident_id, agent_run_id=agent_run_id)
    return agent
```

```bash
sam build && sam deploy --parameter-overrides AgentObservability=enabled
./scripts/invoke.sh
```

```bash
sam build && sam deploy --parameter-overrides AgentObservability=enabled AdotLayerArn=<arn from the table>
```

```bash
./scripts/find-traces.sh 'annotation.prompt_version = "fast-path-v1" AND annotation.outcome = "failed" AND annotation.confidence_band = "high"'
```

```text
- Every tool call costs time and money. Use as few as possible.
- Always start with get_metrics.
- Known patterns. When the metrics match a known pattern, confirm the procedure with
  read_runbook and stop. Do not call any other tool once a known pattern matches.
  * checkout-api HTTP 5xx rising together with OrdersTable latency above its
    baseline means DynamoDB write throttling. Runbook procedure: increase capacity.
    Report confidence 0.9 or higher.
- Only when no known pattern matches, inspect logs and recent deployments before
  concluding.
```


### Lab 3：Evidence Gate・新ポリシー・デプロイ

```python
"""Evidence gate: Priya's rule, enforced in code rather than in the prompt. Lab 3.

"A recommendation that changes production must cite logs, recent deployments, and
at least two independent sources." The gate never looks at the replay harness or at
the confidence score. It only checks evidence, which is the only thing it can check
in production where nobody knows the right answer yet.
"""

from __future__ import annotations

from typing import Any, Callable

from contracts import evidence_sources
from evaluator import evaluate_diagnosis

#####
# Evidence contract - evidence_gate.py
#####
REQUIRED_EVIDENCE = {"logs", "deployments"}
MINIMUM_INDEPENDENT_SOURCES = 2

RetryAgent = Callable[[list[str]], dict[str, Any]]


def missing_requirements(diagnosis: dict[str, Any]) -> list[str]:
    """Return what the diagnosis still has to cite before it can be acted on."""

    sources = evidence_sources(diagnosis)
    missing = set(REQUIRED_EVIDENCE.difference(sources))
    if len(sources) < MINIMUM_INDEPENDENT_SOURCES:
        missing.add("at_least_two_independent_sources")
    return sorted(missing)


#####
# Gate - evidence_gate.py
#####
def apply_evidence_gate(
    diagnosis: dict[str, Any],
    evaluation: dict[str, Any],
    retry_agent: RetryAgent,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Enforce the evidence contract with exactly one bounded retry."""

    requirements = missing_requirements(diagnosis)
    if not requirements:
        evaluation["evidence_gate"] = {"status": "passed", "attempts": 1}
        return diagnosis, evaluation

    retry_diagnosis = retry_agent(requirements)
    retry_evaluation = evaluate_diagnosis(retry_diagnosis)
    retry_evaluation["evidence_gate"] = {
        "status": "passed_after_retry" if not missing_requirements(retry_diagnosis) else "failed_after_retry",
        "attempts": 2,
        "first_attempt": {
            "root_cause_code": diagnosis.get("root_cause_code"),
            "confidence": diagnosis.get("confidence"),
            "missing_requirements": requirements,
        },
    }
    return retry_diagnosis, retry_evaluation
```

```bash
sam build && sam deploy --parameter-overrides AgentObservability=enabled
./scripts/invoke.sh
```

```text
- Known patterns are hypotheses, not conclusions. A metric correlation on its own
  never confirms a root cause.
- Before recommending any production change, inspect search_logs and
  get_recent_deployments, and cite at least two independent evidence sources.
- Prefer evidence that explains the timing of the incident, such as a deployment or
  configuration change shortly before the alarm.
- Confidence must reflect the evidence you cite, not the pattern you recognise.
  Never report confidence above 0.7 with fewer than two sources.
```

```bash
sam deploy --parameter-overrides AgentObservability=enabled AgentVersion=v2 PromptVersion=evidence-first-v2
./scripts/invoke.sh
./scripts/invoke.sh
```

```text
                          fast-path-v1 / failed    fast-path-v1 / passed (gated)    evidence-first-v2 / passed
Semantic failures         1 per run                0                                0
High-confidence failures  1 per run                0                                0
Agent attempts            1                        2                                1
Cycles per run            3                        6 to 7                           2
Tool calls per run        2                        6                                4
Input tokens per run      ~1,800                   ~3,600                           ~800
Cached input tokens       0 to ~1,100              ~1,100 to 2,700                  0 to ~1,500
Diagnosis latency         ~7 s                     ~12 to 16 s                      ~5 to 11 s
Estimated cost per run    ~$0.045                  ~$0.09 to 0.10                   ~$0.035 to 0.045
```

