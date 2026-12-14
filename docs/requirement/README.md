# SEACF — Python-based Technical Design Package

Ngày: 14/12/2026. Version tài liệu: **0.2.0-draft**. Framework: **1.0.1-personal-draft** (không đổi).

## Tài liệu

- [SRS](docs/03-technical/SRS.md): 27 FR, 12 NFR, 13 acceptance scenarios giữ nguyên; 4 technical constraints (TC-01–04) mới.
- [SDS](docs/03-technical/SDS.md): 14 chương, 11 ADR (ADR-011 chuyển Python), 12 logical evaluation stages giữ nguyên; module layout, Python Protocol/Pydantic, strict JSON, async pipeline, scoring, CLI, benchmark, FastAPI/SQLAlchemy/Alembic/worker/SSE và traceability.
- [CHANGELOG](CHANGELOG.md): thay đổi và quyết định còn mở.
- [VALIDATION_RESULTS](VALIDATION_RESULTS.md): kiểm tra tài liệu và smoke test ví dụ minh họa.

Copy `docs/03-technical/` vào repository chứa bộ `SEACF_v1.0.1_calibration_package.zip` đã giải nén. Lưu bản v0.1.0 trong Git history; không ghi đè framework/config/labels. Các file Markdown có thể review bằng Git; dùng renderer hỗ trợ Mermaid cho diagram.

## Trình tự triển khai

1. M0–M2: Python package với uv/Typer, Pydantic/JSON Schema, framework registry, canonical preparation, evidence validator, scoring và pytest/fake.
2. M3–M4: async orchestration, prompt/schema implementation, file persistence và benchmark tooling.
3. M5: provider được duyệt, regression và controlled experiment, nhãn v1.0.1 và privacy/boundary review.
4. M6: FastAPI, SQLAlchemy/Alembic, PostgreSQL, worker riêng, SSE và Next.js sau go/no-go.

Python là định hướng chủ dự án đã chọn. Python 3.12, uv, Pydantic v2, FastAPI và các lựa chọn thư viện/driver cụ thể là thiết kế đề xuất; pin và kiểm tra tương thích tại M0/P1. Chưa có repository executable, lockfile, migration hoặc provider được chọn. Không chứa chatlog thật, human label, credential hoặc framework package trong ZIP tài liệu này. Không tuyên bố framework đã được kiểm định hành vi.
