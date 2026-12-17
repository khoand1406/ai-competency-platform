# AI Competency Platform

Nền tảng đánh giá năng lực sử dụng AI. Backend hiện tại là một project Python dùng FastAPI.

## Cấu trúc

```text
pyproject.toml             Metadata, dependencies và cấu hình công cụ
uv.lock                    Phiên bản dependencies đã khóa
src/admin_service/         Package Python
  __main__.py              Điểm vào khi chạy bằng python -m admin_service
  main.py                  FastAPI app factory
  config.py                Cấu hình từ môi trường và .env
  api/routes/              Các HTTP endpoint
  observability.py         Prometheus metrics
src/platform_core/         Core đánh giá offline và CLI seacf
  api/                     Giao diện API của core
  application/             Điều phối use case
  adapters/                Adapter lưu trữ và tích hợp
  domain/                  Mô hình domain dùng chung
  modules/                 Các năng lực nghiệp vụ độc lập
    benchmark/             Chạy benchmark và so sánh kết quả
    datasets/              Đóng băng và nạp dataset
    evaluation/            Điều phối và kiểm định đánh giá
    evidence/, framework/, ingest/, judge/, llm/, privacy/, risk/, task/
contracts/v1/              JSON Schema của dữ liệu runtime
tests/                     Kiểm thử core và API
docs/                      Đặc tả, OpenAPI và dữ liệu đánh giá
Dockerfile                 Build image từ thư mục gốc
```

## SEACF Offline Engine

Triển khai theo M0 trong [SDS](docs/requirement/ver1/SDS.md) và [SRS](docs/requirement/ver1/SRS.md).

```powershell
uv sync --locked --extra dev
uv run seacf framework validate --path docs/description/v1
```

CLI kiểm checksum các tệp JSON runtime, JSON Schema, rubric projection và các liên kết
trong framework. Kết quả JSON trả về version, checksum và số lượng của các thành phần.
Cấu hình hỏng trả exit code 2 và JSON lỗi qua stderr. Trạng thái kiểm định hành vi được
hiển thị riêng với trạng thái kiểm tra cấu hình.

`CriterionRating` là hợp đồng cho rating đề xuất. JSON Schema kiểm cấu trúc, còn model
Pydantic kiểm điều kiện giữa status, điểm, anchor và tham chiếu bằng chứng.

### Chuẩn bị và duyệt task (M1)

Chạy thử với fixture giả lập. Bỏ tùy chọn `--dry-run` nếu muốn lưu bản để duyệt.

```powershell
uv run seacf prepare --input docs/description/v1/synthetic_regression_cases.jsonl --task reg-001 --dry-run
```

`prepare --input` nhận một object canonical có `schema_version`, `conversation` và `task`
(xem [JSON Schema](contracts/v1/canonical-task-input.schema.json)), hoặc các fixture
synthetic có sẵn. Dùng hậu tố `.jsonl` cho nhiều bản ghi và chọn đúng một bản bằng
`--task`. Với nguồn đã chuẩn hóa, chọn task bằng manifest.

```powershell
uv run seacf prepare --normalized .seacf/input/normalized_candidates.jsonl --manifest .seacf/input/task_episode_manifest.jsonl --task my-task-id
```

Adapter cũng đọc bản staging `collection-draft-1`, đối chiếu `selected_branch_id`
và `input_hash` với nhánh và hash trong manifest. Bản tự động sàng lọc vẫn chờ
review. Đường dẫn `docs/data/datasets/normalized_candidates.jsonl` được Git bỏ qua.

Sau khi kiểm tra bản xem trước đã che, xác nhận quyền sử dụng dữ liệu, ranh giới và
phân loại. Truyền `task_id`, `task_revision_id` và `snapshot_hash` lấy đúng từ bản
xem trước đã lưu. Nếu sửa ranh giới hoặc loại task, cập nhật đầu vào rồi chạy lại
`prepare` để sinh revision mới cần duyệt.

```powershell
uv run seacf review task --task reg-001 --revision <revision> --snapshot-hash <hash> --reviewer owner --approve --confirm-scope --reason "Reviewed privacy, boundary and classification."
```

`--reject` ghi quyết định từ chối. Bản `QUARANTINED` cần sửa nguồn rồi tạo revision
mới. Bộ che tự động dò theo mẫu và cần người duyệt kiểm tra lại. Artifact mặc định
nằm trong `.seacf/` và có thể đổi qua `--workspace`. Snapshot bất biến và bảng alias
được ghi nguyên tử cùng nhau, còn quyết định duyệt và revision được chọn nằm trong
`task-reviews.json`. Các lệnh này chạy local.

### Kiểm tra evidence, tính điểm và rủi ro (M2)

Luồng offline gồm `pin_run` → `validate_evidence` → `validate_result` → `score_task`
hoặc `score_profile`. Validator đối chiếu alias, quote, vai trò, origin, phản chứng
và đủ 16 rating với framework đã pin. Kết quả hợp lệ giữ điểm và coverage dưới dạng
phân số, chỉ làm tròn half-up khi hiển thị. Profile dùng một run được chọn cho mỗi
task, lọc tháng theo múi giờ, và tính mean theo criterion trước khi tổng hợp dimension.

Sàng lọc của M2 nhận quan sát có cấu trúc. Sáu AP tự động có trạng thái `UNKNOWN`
khi chưa có đầu vào phù hợp. Finding bắt đầu ở `CANDIDATE` và chỉ chuyển trạng thái
qua review có người thực hiện. AP08, AP09 và AP11 thuộc cổng bảo mật; AP11 cũng thuộc
cổng kỹ thuật. Các cổng này độc lập với điểm.

```powershell
uv run pytest tests/test_m2_evaluation.py --no-cov
```

### Chạy đánh giá offline (M3)

Chuẩn bị một fixture và chạy pipeline S00–S11 từ thư mục gốc.

```powershell
uv run seacf prepare --input docs/description/v1/synthetic_regression_cases.jsonl --task reg-001
$run = uv run seacf evaluate --task reg-001 --provider fake --select | ConvertFrom-Json
uv run seacf export --run $run.run_id --format json
uv run seacf trace --run $run.run_id --criterion PU01
uv run seacf profile --config-fingerprint $run.config_fingerprint --period all-time
```

Provider fake mặc định trả kết quả abstain để kiểm tra luồng. Kết quả có điểm, phản chứng
và các lỗi provider được thử bằng kịch bản giả lập trong `tests/test_m3_orchestration.py`.
Task cá nhân phải có phê duyệt M1 cho revision hiện hành. `--dry-run` chỉ xuất metadata
projection. `--config` nhận giới hạn JSON như `request_timeout`, `run_timeout`,
`max_attempts` và `max_run_tokens`. Ước lượng ngân sách fake dùng số byte UTF-8.

#### M3 Hardening

Fixture `tests/fixtures/m3_positive.json` chạy qua cả pipeline với ba rating và điểm
kỳ vọng `82.1`. S07 trả quyết định cho từng tiêu chí, kèm lý do, evidence đã kiểm tra
và hash của đề xuất S06. `REVISE` yêu cầu chấm lại, còn `REVIEW` yêu cầu giữ điểm
`null` với trạng thái `NEEDS_REVIEW`. Pipeline cho phép tối đa một vòng chấm lại và
chia sẻ ngân sách attempt của từng bước. Chỉ bộ rating đã qua S07 mới được commit.

Nếu tiến trình bị ngắt, dùng `uv run seacf recover --run RUN_ID` để kết thúc run sau
khi nó đã nhả khóa ghi. Recovery giữ ledger và không công bố file kết quả còn dang dở.
Chạy lại `evaluate` để tạo run mới. Lệnh `trace` hiển thị lịch sử quyết định S07
cùng lý do và các trích dẫn của người kiểm tra.

Workspace lưu manifest, attempt và output đã kiểm. Chỉ run có commit và checksum hợp lệ
được export hoặc chọn. `trace` trả quyết định applicability, lý do chấm, anchor từ bundle
đã pin, quote đã che cùng vị trí nguồn, phản chứng, phán quyết ngữ nghĩa và lịch sử các bước.
JSON/JSONL giữ chi tiết bằng chứng đã che; CSV/Markdown xuất bảng
rating. `seacf delete --task TASK_ID --confirm` xóa revision, run và lựa chọn trong
workspace. Bản export ra ngoài workspace cần quản lý riêng.

### Benchmark offline (M4)

Freeze bộ synthetic thành dataset và baseline. `benchmark lock` xác minh baseline,
rồi ghi protocol gồm hash của baseline, phiên bản metric, dataset, cấu hình đánh giá,
script và số replicate. Runner đọc protocol và snapshot từ workspace. Comparator
đọc baseline sau khi experiment đã chốt.

```powershell
$ws = ".seacf/benchmark-demo"
uv run seacf dataset freeze --input docs/description/v1/synthetic_regression_cases.jsonl --manifest "$ws/dataset.json" --baseline "$ws/baseline.json" --workspace $ws
$plan = @('--dataset', "$ws/dataset.json", '--repeats', '3', '--scripts', 'tests/fixtures/m4_scripted_responses.json', '--workspace', $ws)
uv run seacf benchmark lock @plan --baseline "$ws/baseline.json" --output "$ws/protocol.json" --max-experiment-tokens 50000000
$bench = uv run seacf benchmark run @plan --protocol "$ws/protocol.json" | ConvertFrom-Json
uv run seacf benchmark compare --experiment $bench.experiment_id --baseline "$ws/baseline.json" --format markdown --workspace $ws
```

`benchmark run` yêu cầu `--protocol` và kiểm tra cấu hình trước khi chạy. Dùng cùng
các tùy chọn dataset, config, framework, script và repeats khi khóa và khi chạy. Tạo
protocol mới khi đổi kế hoạch hoặc baseline. `compare` kiểm tra `baseline_hash`
trước khi tính metric. `protocol_hash` trong báo cáo trỏ về protocol được lưu trong
experiment. Experiment từ trước khi có protocol báo `protocol_hash: null` trong JSON.

`--max-experiment-tokens` đặt giới hạn chung khi khóa protocol. Giá trị mặc định
đọc từ `SEACF_BENCHMARK_MAX_EXPERIMENT_TOKENS`. Mỗi lần gọi provider, kể cả retry,
ghi lượng token dự trù trước khi gửi, gồm kích thước đầu vào ước lượng theo byte
UTF-8 và giới hạn đầu ra. Khi lượt gọi kế tiếp vượt giới hạn, experiment chốt
`STOPPED` với `EXPERIMENT_BUDGET_EXCEEDED` và giữ các slot còn lại trong kế hoạch.
Nếu usage do provider báo cao hơn phần dự trù, phần chênh được lưu theo attempt
và cộng vào ngân sách experiment. Nếu số đã tính vượt cap, runner dừng lượt kế
tiếp và giữ số thực tế nhận được để audit. Phản hồi timeout có usage chưa biết
vẫn giữ reservation. `status` và báo cáo JSON hiển thị `reserved_tokens`,
`usage_overage_tokens`, `accounted_tokens`, `max_experiment_tokens` và `stop_reason`.

Tạo protocol mới để chạy với chính sách hiện tại. Khi một phản hồi thiếu hoặc lệch
model revision đã khóa, experiment dừng với `MODEL_REVISION_MISMATCH` trước commit.
Experiment cũ vẫn đọc được theo phiên bản protocol đã lưu.

Runner kiểm tra lại snapshot đã khóa trước từng slot. Với task cá nhân, evaluator
kiểm tra approval hiện hành trước mỗi lần gọi provider và khi commit. Phạm vi
benchmark M4 là các fixture synthetic.

Mỗi cặp task và replicate có run ID riêng. Kết quả benchmark không được chọn vào profile.
`--scripts` đọc phản hồi giả lập riêng với baseline. Script ví dụ cung cấp điểm cho
`reg-001`, còn fake mặc định abstain ở những ca chưa có script. Các mismatch vẫn được
báo đầy đủ và kết quả chỉ dùng để kiểm thử công cụ benchmark.

Chạy cổng regression xác định cho `reg-001`. Test khóa baseline, chạy ba lượt với
script riêng và yêu cầu comparator trả exit code `0` bằng `--require-pass`.

```powershell
uv run pytest tests/test_m4_benchmark.py::test_cli_scripted_benchmark_passes_strict_gate --no-cov
```

Sau khi tiến trình benchmark dừng đột ngột, dùng tên tệp trong `$ws/experiments`
(bỏ đuôi `.json`) làm experiment ID.

```powershell
uv run seacf benchmark status --experiment $id --workspace $ws
uv run seacf benchmark recover --experiment $id --workspace $ws
```

`status` hiển thị checkpoint gần nhất. Khi còn `RUNNING`, `pending` gồm cả slot
chưa ghi trạng thái vào experiment. `recover` báo `EXPERIMENT_ACTIVE` khi runner
còn giữ khóa. Sau khi runner dừng, recovery kiểm tra commit M3, giữ nguyên run ID,
đóng run dang dở với `RUN_INTERRUPTED` và ghi riêng các slot chưa chạy trong
`not_started`. Experiment được chốt `CANCELLED` nếu còn slot chưa chạy, hoặc
`FINISHED` nếu mọi slot đã có trạng thái cuối. Nếu có commit hỏng hay run sai liên
kết, recovery báo lỗi và giữ nguyên checkpoint experiment. Có thể gọi lại
`recover` an toàn. Để chạy lại, tạo experiment mới bằng `benchmark run`.
Nếu experiment được tạo từ phiên bản chưa có khóa, hãy dừng runner cũ trước khi
chạy `recover`.

`compare` hỗ trợ `json`, `csv` và `markdown`. Dùng `--output` để tạo tệp mới.
`--require-pass` vẫn xuất báo cáo và trả exit code 6 nếu có run chưa hoàn tất, assertion
không đạt hoặc thiếu dữ liệu cho assertion. Báo cáo ghi riêng run thiếu, lỗi hoặc không
qua kiểm tra artifact. Metric cần nhãn người, số tham chiếu thô hoặc chi phí provider
trả `null` khi không đo được. Dùng thư mục mới để freeze lại demo.

### Chuẩn bị calibration cho M5

Sau khi duyệt snapshot ở M1, truyền từng revision đã chọn và kiểm tra baseline
do người review lập riêng với dataset.

```powershell
uv run seacf dataset freeze-calibration --revision $revision1 --revision $revision2 --dataset-id seacf-calibration --output calibration.json
uv run seacf dataset validate-calibration --dataset calibration.json --baseline human-labels.json
```

Baseline `HUMAN_CALIBRATION` gắn với `dataset_hash`, `framework_hash`, `rubric_version`
và `task_revision_id` cùng `snapshot_hash` của từng task. Mỗi task ghi reviewer,
loại `SELF` hoặc `INDEPENDENT`, trạng thái `ADJUDICATED` và đủ nhãn cho các tiêu chí
active. Lệnh kiểm lại approval hiện hành và tham chiếu evidence trong phạm vi task.
Hai lệnh này chuẩn bị dữ liệu offline cho M5. Giá và giới hạn chi phí cần cấu hình
khi đã chọn provider và model thật.

## Chạy local

Dùng Python 3.13 và `uv`. Chạy các lệnh sau tại thư mục gốc của repo.

```powershell
uv sync --locked --extra dev
uv run python -m admin_service
```

Service mặc định nghe ở cổng `8080`. Swagger UI ở `/docs` trong môi trường phát triển. Các endpoint vận hành gồm `GET /health`, `GET /ready` và `GET /metrics`.

Khi cài mới, dùng `Copy-Item .env.example .env` để tạo cấu hình local. Nhóm `ADMIN_*`
điều khiển service. Nhóm `SEACF_*` đặt đường dẫn workspace và framework, mặc định
cho dataset, benchmark, export, profile và giới hạn đánh giá offline. Đường dẫn
tương đối được tính từ thư mục chạy lệnh.

Tham số CLI ghi đè mặc định tương ứng. Biến môi trường của tiến trình được ưu tiên
hơn `.env`. Với `evaluate` và `benchmark run`, `--config` ghi đè đường dẫn trong
`SEACF_EVALUATION_CONFIG`. Khi dùng file JSON, các giá trị đánh giá lấy từ file
và mặc định của hợp đồng. Khi để trống đường dẫn, CLI đọc `SEACF_EVALUATION_*`.

## Kiểm tra và đóng gói

```powershell
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv build
```

Nếu dùng Docker, build từ thư mục gốc.

```powershell
docker build -t admin-service:dev .
docker run --rm --env-file .env -p 8080:8080 admin-service:dev
```
