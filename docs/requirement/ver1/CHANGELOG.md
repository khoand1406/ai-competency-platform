# Change log — Technical design 0.2.0-draft

Ngày 14/12/2026; source: SRS/SDS 0.1.0-draft và SEACF 1.0.1-personal-draft.

## Thay đổi

| Phạm vi | 0.1.0 | 0.2.0 |
|---|---|---|
| SRS §2–3, §9 | Go core/HTTP | Python-first, TC-01–04 và traceability |
| SDS §1–2 | Go core library, internal packages | Python package src layout, uv, ADR-011, dependency boundaries |
| SDS §5 | JSON Schema + Go cross-field checks | Strict JSON + Pydantic v2 + schema/cross-ref; model ví dụ giữ wire contract |
| SDS §6–7 | Go LLM port/validator | Python Protocol/async adapter, timeout/budget/cancel, validator quote/role; gates giữ nguyên |
| SDS §8–9 | Rational/decimal Go, CLI | Fraction/exact half-up, Typer/uv, local file storage giữ nguyên |
| SDS §10–11 | Metric spec, Go ports/test | Python/scikit-learn metric helper, typed Protocol, pytest, project milestones |
| SDS §12–13 | Go API/worker | FastAPI, SQLAlchemy async + Alembic, worker process và SSE, container chung |
| SDS §14 | 39 FR/NFR traces | Giữ nguyên ma trận, thêm 4 TC và open issue về dependency pin |

## Giữ nguyên

27 FR, 12 NFR, 13 AT, 10 BR, framework 1.0.1, 16 active criteria, 80 anchors, 8 dimensions/weights, rating/null status, evidence/risk gates, score và coverage, experiment metrics và thresholds, 12 stages, file storage P0, PostgreSQL + Next.js P1. Không dùng kết quả LLM cũ bị lỗi để đổi rubric. Không bổ sung tính năng doanh nghiệp vào MVP.

## Quyết định và giới hạn

Python là quyết định của chủ dự án. Baseline Python 3.12 và thư viện cụ thể là đề xuất cần pin/smoke test; provider/model, quota, retention, dữ liệu được phép gửi, boundary review và held-out freeze vẫn mở. Không bắt buộc agent framework hoặc training. Ví dụ code có thể có type/adapter chưa định nghĩa vì là interface design; chỉ các helper tự chứa được smoke test, không phải application. Không chạy benchmark LLM hoặc tích hợp web/DB trong lần sửa tài liệu.
