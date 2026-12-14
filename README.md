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
cổng kỹ thuật. Các cổng này độc lập với điểm. Pipeline gọi model, lưu kết quả và
đọc dữ liệu cho các lệnh `evaluate` hoặc `profile` thuộc giai đoạn sau.

```powershell
uv run pytest tests/test_m2_evaluation.py --no-cov
```

## Chạy local

Dùng Python 3.13 và `uv`. Chạy các lệnh sau tại thư mục gốc của repo.

```powershell
uv sync --locked --extra dev
uv run python -m admin_service
```

Service mặc định nghe ở cổng `8080`. Swagger UI ở `/docs` trong môi trường phát triển. Các endpoint vận hành gồm `GET /health`, `GET /ready` và `GET /metrics`.

Đặt cấu hình qua biến môi trường `ADMIN_*` hoặc file `.env` ở thư mục gốc. Danh sách biến có trong `.env.example`.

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
docker run --rm -p 8080:8080 admin-service:dev
```
