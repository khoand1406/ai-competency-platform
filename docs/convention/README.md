# Go Service Convention v2.0 — tóm tắt rule bắt buộc

> Tài liệu tham khảo cho triển khai Go trước đây. Bố cục và lệnh cho project Python hiện tại nằm trong [README ở thư mục gốc](../../README.md).

> Bản gốc đầy đủ (40 trang): [Go_Service_Convention_v2.0.pdf](./Go_Service_Convention_v2.0.pdf) — hiệu lực 2026-05-24.
> PDF được viết cho hệ thống tích hợp/chia sẻ dữ liệu (TTST). DichVuTraCuu áp dụng **toàn bộ rule kỹ thuật**; các phần đặc thù nghiệp vụ của hệ thống cũ (bảng service §3.1, danh sách schema §12.4, bảng topic/key §14.1–15.1, luồng §21.2, §25.2–25.5) chỉ để tham khảo.
> Khi PDF mâu thuẫn với quyết định đã chốt của DichVuTraCuu, file này ghi rõ ở mục [Điểm lệch](#điểm-lệch-so-với-code-thcs) và [Cần team chốt](#cần-team-chốt).

Tài liệu chi tiết theo chủ đề: [api-standard.md](../api-standard.md) · [db-convention.md](../db-convention.md) · [code-standards.md](../code-standards.md) · [Solution_Structure.md](../HuongDan/Solution_Structure.md).

---

## 1. Mục tiêu
- Chuẩn hóa mọi Go service: đọc 1 service hiểu mọi service; giảm technical debt; hỗ trợ scale + observability.
- Mô hình được hỗ trợ: REST, gRPC nội bộ, event-driven (Kafka), batch, streaming (Flink).

## 2. Nguyên tắc kiến trúc
- Mặc định **Clean Architecture**; Hexagonal khi tích hợp nhiều hệ thống ngoài; DDD-lite khi domain phức tạp; Modular Monolith giai đoạn đầu.
- Dependency rule: `handler → service → repository → domain`, chiều phụ thuộc hướng vào trong; **domain không phụ thuộc layer nào**.
- Cấm: fat handler, business logic/SQL trong handler, global mutable state, circular dependency, god service.

## 3. Service Responsibility
- 1 service = 1 bounded context.
- **Không truy cập DB của service khác**; giao tiếp qua REST/gRPC hoặc Kafka.
- Mỗi service tự quản lý migration của mình; logic dùng chung đặt trong `src/pkg` (module `ttst/pkg`).

## 4. Naming Convention
| Đối tượng | Rule | Đúng | Sai |
|---|---|---|---|
| Service | `<domain>-svc` theo PDF; repo DichVuTraCuu dùng `<domain>-service` (xem [lệch](#điểm-lệch-so-với-code-thcs)) | `admin-service` | `AdminService` |
| Package | lowercase, **số ít**, không `_`, ngắn | `handler`, `repository` | `handlers`, `CommonUtils` |
| File | `snake_case.go` | `user_handler.go`, `create_user_request.go` | `user-handler.go` |
| Interface | **không prefix `I`**; đặt cạnh nơi dùng (consumer) | `UserRepository` | `IUserRepository` |
| Biến local / hàm unexported | camelCase | `userID`, `validateEmail` | |
| Hàm exported | PascalCase | `NewUserService` | |
| Hằng | PascalCase (hoặc ALL_CAPS cho giá trị cố định) | `MaxRetryCount` | |
| Sentinel error | prefix `Err` | `ErrUserNotFound` | |

## 5. Project Structure
- Khung chuẩn: `cmd/server/main.go` (DI wiring, bootstrap) · `internal/{config,domain,repository,service,handler,middleware,dto,mapper,kafka,redis,client,worker}` · `api/openapi.yaml` · `proto/` · `migrations/` · `configs/config.<env>.yaml` · `Dockerfile` · `Makefile` · `go.mod`.
- `internal/` = private; `pkg/` = shared; `cmd/` giữ tối thiểu logic.
- **Cấm** package `utils` trong `internal/` và package `common`.
- Shared `src/pkg` của DichVuTraCuu: `audit, notification, auth, database, errutil, httputil, logging, tracing, metrics` (+ placeholder `kafka, redis, minio, vault`).

## 6. Layer Responsibility
| Layer | Được gọi |
|---|---|
| handler | service, dto, mapper |
| service (business, orchestration, **transaction**) | repository, domain, client, kafka, redis |
| repository (CRUD/query) | domain |
| domain, dto | không phụ thuộc layer nào |
| mapper | domain, dto |
| client | domain · worker → service · middleware → pkg |
- Handler **không** gọi repository trực tiếp. Service **không** import `net/http`/`gin`. Repository **không** chứa business logic.
- Domain model **không** chứa tag framework (gorm, json). DTO và domain là 2 struct riêng, chuyển qua mapper.

## 7. Clean Code Rules
- Function: khuyến nghị **≤ 50 dòng**, hard limit **≤ 80 dòng**; vượt → extract method.
- 1 function = 1 business action.
- `ctx context.Context` là **tham số đầu tiên** của mọi function có side effect; **không** `context.Background()` trong business flow.
- Return early, tránh nesting; khởi tạo struct bằng **named fields**.

## 8. Error Handling
- **Không `panic`** trong business; chỉ cho phép trong `init()`/khởi tạo config bắt buộc.
- Luôn wrap: `fmt.Errorf("get user by id %s failed: %w", id, err)`; cấm `return err` trần.
- Business error dùng `errutil.AppError{Code, Message, Detail, HTTPStatus}` + bộ predefined (`ErrNotFound`, `ErrBadRequest`, `ErrUnauthorized`, `ErrForbidden`, `ErrConflict`, `ErrInternal`; DichVuTraCuu bổ sung `ErrUnprocessable`, `ErrTooManyRequests`); tạo bản mới bằng `errutil.NewAppError(base, detail)`.
- Handler map lỗi bằng `errors.As(err, &appErr)` → status + envelope; còn lại → 500 `INTERNAL_ERROR`. Chi tiết: [api-standard.md](../api-standard.md#4-xử-lý-lỗi-trong-handler).

## 9. Logging Convention
- Structured logging bằng **zap**; cấm `fmt.Println`/`log.Println` trong production code.
- Field bắt buộc: `traceId`, `requestId`, `service`, `module`, `action`, `userId` (nếu có), `duration`.
- Level: DEBUG (dev) · INFO (business event) · WARN (recoverable) · ERROR (cần chú ý) · FATAL (chỉ khi startup).
- **Không log** password, token, JWT, dữ liệu nhạy cảm.

## 10. HTTP API Convention
- REST danh từ: `GET/POST /api/v1/users`, `GET/PUT/DELETE /api/v1/users/{id}`, `GET /api/v1/users/{id}/roles`; cấm `/getUser`, `/createUser`.
- Version trong URL path (`/api/v1`, `/api/v2`); breaking change → tăng version; không version qua header.
- Envelope (camelCase): `{success, code, message, data, errors?[{field,message}], pagination?{page,pageSize,totalItems,totalPages}, timestamp}`.
- Status: 200 GET/PUT · 201 POST tạo · 204 DELETE · 400 input · 401 · 403 · 404 · 409 trùng/conflict · 422 business rule · 429 rate limit · 500.
- Validate request bằng `go-playground/validator` (`validate:"required,email"`…). Mẫu JSON đầy đủ: [api-standard.md](../api-standard.md).

## 11. gRPC Convention (chưa dùng ở DichVuTraCuu)
- Proto package có version: `package ttst.<domain>.v1;`.
- Service/RPC PascalCase động từ + danh từ: `GetUser`, `ListUsers`, `CreateUser`…; message `<Rpc>Request`/`<Rpc>Response`; field snake_case.
- Map lỗi: `INVALID_ARGUMENT`↔400, `UNAUTHENTICATED`↔401, `PERMISSION_DENIED`↔403, `NOT_FOUND`↔404, `ALREADY_EXISTS`↔409, `INTERNAL`↔500.

## 12. Database Convention
- Bảng snake_case **số nhiều** (`user_accounts`); cột snake_case.
- Cột bắt buộc: `id UUID DEFAULT gen_random_uuid()`, `created_at`, `created_by`, `updated_at`, `updated_by`, `deleted_at` (soft delete, có index), `version` (optimistic locking).
- Mỗi service chỉ đọc/ghi **schema của mình**; cross-schema qua API.
- Migration: **golang-migrate**, `000001_<desc>.up.sql` + `.down.sql`, **bắt buộc có cả up và down**, không sửa migration đã apply.
- Query: sqlc (khuyến nghị) hoặc GORM; **không raw SQL trong handler/service**; chỉ parameterized query.
- Chi tiết + 2 phong cách đặt tên đang tồn tại: [db-convention.md](../db-convention.md).

## 13. Security Convention
- **Không commit**: password, JWT secret, API key, private key, connection string có password. Dùng Vault hoặc env var.
- External auth: JWT (OIDC/PKCE qua SSO) · nội bộ service-to-service: mTLS · gateway: Kong + JWT plugin · RBAC do admin service quản lý.
- Validate mọi input từ ngoài (request + response API ngoài); sanitize output HTML.
- Đường đi: HAProxy L4 → Kong L7 → service nội bộ; service chỉ nghe trên private network, không expose port nội bộ.

## 14. Kafka Convention
- Topic: `<domain>.<entity>.<action>.<version>` (vd `user.account.created.v1`); retry `…v1.retry`, DLQ `…v1.dlq`.
- Event envelope: `eventId` (UUID, idempotency), `eventType`, `version`, `timestamp`, `source`, `traceId`, `correlationId`, `payload`.
- Producer: set `traceId` từ ctx; schema validation (Avro/JSON Schema); không gửi dữ liệu nhạy cảm.
- Consumer: **idempotent**; retry topic; quá max retry (3, backoff 1s/5s/30s) → DLQ; group `<service-name>-<purpose>`.

## 15. Redis Convention
- Key: `<service>:<module>:<entity>:<identifier>`; **luôn có TTL**; identifier dài → hash.
- Không lưu giá trị > 1MB; HA dùng Sentinel.

## 16. Observability
- Endpoint bắt buộc: `GET /health` → `{"status":"UP"}` · `GET /ready` → `{"status":"READY"}` (DichVuTraCuu: 503 `{"status":"NOT_READY"}` khi ping DB lỗi) · `GET /metrics` (Prometheus).
- Bắt buộc: Prometheus client_golang, OpenTelemetry → SigNoz, zap → SigNoz, alerting SigNoz.
- Metric chuẩn: `http_requests_total{method,path,status}`, `http_request_duration_seconds{method,path}`, `<service>_<entity>_<action>_total|_duration_seconds`.
- Span cho mỗi HTTP request, DB query, Kafka publish/consume, external call; propagate qua header `traceparent` và Kafka header.

## 17. Testing Convention
- Bắt buộc: unit test, integration test (testcontainers), contract test; load test khuyến nghị.
- Test đặt riêng trong `tests/unit/` và `tests/integration/`, fixture trong `tests/fixtures/`; code production không đặt test cạnh file nguồn. Tên file `<x>_test.go`, `<x>_integration_test.go`; tên hàm `Test<Struct>_<Method>_<Scenario>_<Expected>`; ưu tiên table-driven.
- Coverage: **service ≥ 80%**, **repository ≥ 70%**, **handler ≥ 60%**, **overall ≥ 70%**.

## 18. Git Convention
- Branch `<type>/<short-description>`; commit `<type>(<scope>): <description>` (feat, fix, refactor, test, docs, chore, perf).
- MR: 1 concern, có mô tả, pass CI, ≥ 1 approval.
- Repo hiện dùng hook Go ở .githooks; validator FE của template đã bỏ cùng portal-spa. Branch dùng feat/fix/refactor theo rule trong CLAUDE.md.

## 19. Docker & Deployment
- **Multi-stage** bắt buộc; runtime alpine/distroless; 1 process/container; **non-root `USER`**; **`HEALTHCHECK`**; không bake secret/.env vào image.
- Makefile target chuẩn: `build run test lint migrate-up migrate-down docker-build docker-push proto-gen swagger-gen`. `admin-service` có đủ trừ `proto-gen`/`swagger-gen` (chưa dùng gRPC/swag), thêm `migrate-create NAME=…`.
- PDF mẫu dùng `golang:1.23`; DichVuTraCuu dùng Go 1.26.x.

## 20. Performance
- **Mọi external call có timeout** (gợi ý: DB 5s, HTTP 10s, Kafka 3s) qua `context.WithTimeout`.
- Pool PG: `MaxOpenConns 25`, `MaxIdleConns 10`, `ConnMaxLifetime 5m`, `ConnMaxIdleTime 1m`.
- List API **bắt buộc phân trang**: `page`, `pageSize` (mặc định 20, tối đa 100).
- Cache: Redis 5–60 phút (hot data/session/token); Kong/CDN 5–30 phút.

## 21. Microservice Communication
- External/UI → REST qua Kong; nội bộ sync → gRPC; async → Kafka; cache/pubsub → Redis.
- Không gọi sync xuyên quá **2 hop**; circuit breaker cho external call; trigger service khác qua REST, không qua Kafka.

## 22. Configuration Management
- Không hardcode; config theo môi trường (`config.dev|staging|prod.yaml`); **env var override file**; secret lấy từ Vault/env.
- Validate config lúc startup, **fail fast**; load bằng viper (`mapstructure` tag).
- Skeleton `admin-service` hiện chỉ đọc biến môi trường (+ file `.env` nếu có), chưa dùng `configs/config.<env>.yaml`; secret không có giá trị mặc định.

## 23. Dependency Injection
- **Constructor injection bắt buộc**; cấm global `var db *sql.DB`.
- PDF khuyến nghị Google Wire (compile-time DI).

## 24. Graceful Shutdown
- Bắt SIGINT/SIGTERM, timeout 30s. Thứ tự: (1) ngừng nhận request (HTTP shutdown) → (2) chờ in-flight → (3) dừng Kafka consumer → (4) đóng DB → (5) flush trace & metric → (6) flush log.

## 25. Data Integration Rules
- Metadata và binary **tách luồng**; Kafka event **immutable** (sửa = event mới); mọi consumer có retry + DLQ, idempotent.
- Validate schema (Schema Registry, cache Redis) **trước** khi produce; không truy cập trực tiếp kho lõi (qua gateway); mọi data flow ghi audit.
- Worker pool có giới hạn (semaphore) cho tác vụ song song.

## 26. Enterprise Rules
- Traceability: `requestId` (gán tại gateway) → `traceId` (OTel, propagate) → audit log.
- Audit bắt buộc cho: `LOGIN, LOGOUT, CREATE, UPDATE, DELETE, APPROVE, REJECT, EXPORT, SHARE, DOWNLOAD` (format: auditId, traceId, userId, userName, action, resource, resourceId, detail, ipAddress, userAgent, timestamp). Xem [audit middleware](../architecture/README.md#security-model).
- Data sovereignty: lưu on-premise; không gửi dữ liệu nhạy cảm ra dịch vụ ngoài chưa phê duyệt.

## 27. Prohibited Practices
1 business logic trong handler · 2 SQL trong handler · 3 shared mutable global · 4 circular dependency · 5 hardcoded config · 6 bỏ qua lỗi (`_ = doSomething()`) · 7 `panic()` trong business · 8 log dữ liệu nhạy cảm · 9 `context.Background()` trong business flow · 10 commit secret · 11 nối chuỗi SQL · 12 bỏ qua `if err != nil` · 13 import cycle · 14 `init()` có side effect phức tạp · 15 truy cập DB trực tiếp giữa service.

## 28. Recommended Stack
gin/echo · grpc-go · sqlc (khuyến nghị)/gorm · golang-migrate · zap · viper · go-playground/validator · prometheus/client_golang · OpenTelemetry SDK → SigNoz · franz-go (Kafka) · go-redis/v9 · google/wire · testify + testcontainers-go · golangci-lint · swaggo/swag · google/uuid · minio-go/v7 · hashicorp/vault/api.

## 29. Definition of Done
Task chỉ DONE khi đủ **12 tiêu chí**: (1) review ≥ 1 approval · (2) unit test pass · (3) integration test pass · (4) SonarQube không critical/blocker · (5) Trivy không critical vulnerability · (6) đủ log + metric + trace · (7) Swagger/Proto cập nhật · (8) migration đã review · (9) CI/CD pass · (10) backward compatible hoặc có migration plan · (11) response time < SLA · (12) tài liệu cập nhật nếu đổi API.

## 30. Code Review Checklist
- **Correctness**: đúng requirement, xử lý edge case, error handling đủ.
- **Architecture**: đúng layer, không vi phạm dependency rule, không circular.
- **Naming**: package/file/function/variable đúng convention, tự mô tả.
- **Security**: không hardcode secret, validate input, không SQL injection, không log dữ liệu nhạy cảm.
- **Performance**: timeout external call, phân trang list API, không N+1, dùng pool đúng.
- **Observability**: log đủ field, propagate trace, metric phù hợp.
- **Testing**: đủ coverage, tên test rõ, có test edge case.
- **Database**: migration có up + down, index phù hợp, transaction đúng scope, optimistic locking khi cần.
- **Backward compatibility**: API không breaking, event schema tương thích, migration an toàn.

---

## Cách rule được enforce

| Công cụ | Chạy ở đâu | Rule (§ v2.0) | Hậu quả |
|---|---|---|---|
| `tools/convention-scan` | pre-commit (Docker `golang:1.26-alpine`), lọc qua `.convention-scan-baseline.txt` | xem bảng dưới | CRITICAL mới → chặn commit; WARNING → chỉ in |
| `golangci-lint run --new-from-rev=HEAD` | pre-commit, từng Go module có file staged | lint chung (§30 Naming/Correctness) | issue mới → chặn commit; **bắt buộc cài** khi commit Go |
| gitleaks | pre-commit (`gitleaks git --staged`, `.gitleaks.toml`) + Jenkins stage **Secret Scan** | §13.1, §27 #10 | local: chặn commit · CI: build `UNSTABLE` |
| `tools/unified-scanner` (Trivy; `full` = + SonarQube) | Jenkins **Code Scan** + **Quality Gate** khi có tag `[scan:…]` | §29 DoD #4, #5 | advisory: Quality Gate fail → `UNSTABLE`, **không chặn deploy** |
| OWASP Dependency-Check (`deploy/dependencies/gen_dependency_report.sh`) | Jenkins **Dependency Check** khi có tag `[scan:…]` | §29 DoD #5 | advisory, báo cáo trong `scan-reports/` |
| FE lint-staged (eslint + prettier) / FE conventions / gitflow validator | pre-commit / pre-push (chỉ khi đụng `src/web/portal-spa/`) | §18 (branch), FE convention | chặn commit/push |

Cài hook: `scripts/install-hooks.sh` (hoặc `.ps1`). Pre-commit **tự bỏ qua** convention-scan nếu máy thiếu `docker` hoặc `python3` — cài đủ để không lọt lỗi.

### Các check của `tools/convention-scan`

Số section trong scanner theo **cách đánh số cũ** (báo cáo SCAN-20260524, 31 mục): mã `20` = v2.0 **§19**, mã `28` = v2.0 **§27**; các mã khác trùng v2.0. Phạm vi: toàn repo trừ `src/web/`.

| Mã scanner | § v2.0 | Severity | Phát hiện |
|---|---|---|---|
| 2 | §2.3, §6.3 | **CRITICAL** | Hàm trong `handler/` có thân > 30 dòng **hoặc** gọi `gorm.*`/`db.*`/`tx.*`/`sql.*`/`http.Get`, `Post`, `Put`, `Delete`, `Do`, `NewRequest` |
| 13 | §13.1 | **CRITICAL** | `viper.SetDefault`/`os.Setenv` với key chứa `pass`, `secret`, `token`, `api_key`, `priv_key`, `access_key` và giá trị literal khác rỗng, không bắt đầu `$` |
| 28 | §7.3, §27 #9 | **CRITICAL** | `context.Background()`/`context.TODO()` trong file business (`handler/ service/ repository/ core/ provider/ pipeline/ usecase/`; trừ main, config, test) |
| 28 | §8.1, §27 #7 | **CRITICAL** | `panic()` ngoài `package main` (trừ test) |
| 28 | §12.6, §27 #2 | **CRITICAL** | String literal bắt đầu `SELECT `/`INSERT INTO`/`UPDATE `/`DELETE FROM` trong `handler/` |
| 4.3 | §4.3 | WARNING | Tên file `.go` chứa `-` |
| 7 | §7.1 | WARNING | Thân hàm > 50 dòng (chưa có check riêng cho hard limit 80) |
| 8 | §8.2 | WARNING | `return err` không wrap (mọi file trừ test) |
| 10 | §10.3 | WARNING | Dùng `gin.H{}` thay vì `httputil` envelope |
| 20 | §19.2 | WARNING | Dockerfile thiếu `USER` hoặc `HEALTHCHECK` |

Exit code: `2` CRITICAL · `1` WARNING · `0` sạch. Baseline `.convention-scan-baseline.txt` của DichVuTraCuu **bắt đầu rỗng** — mọi vi phạm đều là "mới"; chỉ refresh (`tools/convention-scan/refresh-baseline.sh`) khi team đồng ý chấp nhận nợ.

**Không có công cụ tự động** (kiểm qua review §30): coverage, `/health` `/ready` `/metrics`, field log bắt buộc, migration up/down, timeout, phân trang, Kafka/Redis naming, graceful shutdown.

---

## Điểm lệch so với code THCS

DichVuTraCuu khởi tạo từ base code HPC (vốn dựng từ repo THCS); những điểm sau **không** mang sang, viết lại theo v2.0:

| Chủ đề | THCS (cũ) | DichVuTraCuu |
|---|---|---|
| Response/lỗi | `bizerr` (`error_code` số 13–22/99, `ma_loi`, `message{vi,en}`) + rất nhiều `gin.H{"error": err.Error()}` | `errutil.AppError` + envelope `httputil` (§8.3, §10.3) |
| JSON tag | Báo cáo scan cũ yêu cầu json tag **PascalCase** (mục "4.7") — **không có trong v2.0**; bảng tiếng Việt dùng json = tên cột snake_case | DTO API dùng **camelCase** theo ví dụ §10.3/§10.5; domain model không có json tag (§6.3) |
| Đánh số section | Báo cáo scan cũ 31 mục (có mục "Kho DL") | v2.0 30 mục; scanner vẫn giữ mã cũ (xem trên) |
| Migration | Trộn `AutoMigrate`, SQL tay `001_*.sql`, `V<date>__*.sql`, tài liệu ghi `YYYYMMDDHHMMSS_*.sql` | chỉ golang-migrate `000001_<desc>.up/.down.sql` (§12.5) |
| Kafka topic | `ttst.<domain>.<event>` và topic chữ hoa `XXX_{MaCauHinh}` | `<domain>.<entity>.<action>.<version>` (§14.1) |
| Readiness | thiếu `/ready` ở mọi service | `/health`, `/ready`, `/metrics` có sẵn trong skeleton |
| Docker | nhiều Dockerfile thiếu `USER`/`HEALTHCHECK` | bắt buộc (§19.2) |
| Graceful shutdown | thiếu ở đa số service | có trong skeleton (§24) |
| Logging | `pkg/audit`, `pkg/notification` log bằng `slog` | v2.0 yêu cầu zap — giữ nguyên tạm, ghi nhận nợ |
| Tên service | `<x>-service` | giữ `<x>-service` (PDF: `<x>-svc`) |
| Convention-scan trên CI | README tool ghi có stage "Convention Scan" nhưng `jenkinsfile` không có | chỉ chạy ở pre-commit |

---

## Cần team chốt

1. **Đặt tên DB**: §12.1 (tiếng Anh, bảng số nhiều, cột audit `created_at…version`) hay quy ước tiếng Việt THCS (schema `quan_tri`, `nhat_ky`…; `ttst/pkg/audit` đang dùng `nhat_ky.nhat_ky_hanh_dong_quan_tri`, cột audit nhiều biến thể). So sánh: [db-convention.md](../db-convention.md#cần-team-chốt).
2. **Type branch**: `feature/bugfix/hotfix` (§18.1) hay `feat/fix…` (validator FE + thực tế team, vd `feat/tientn-init-structer`).
3. **Schema theo domain cho DichVuTraCuu** (§12.4 chỉ liệt kê schema của hệ thống cũ).
4. **Tên hiển thị chính thức** của hệ thống (UI, tài liệu — hiện tạm "Dịch vụ tra cứu").
5. **Module nền tảng nào port từ THCS** sang `admin-service` (đăng nhập/SSO, người dùng/RBAC, nhật ký, thông báo) — FE đã giữ sẵn màn hình cho các module này.
6. Có bắt buộc **Google Wire** (§23.2) hay cho phép wiring tay trong `main.go` (cách skeleton `admin-service` đang làm).
7. Có cho phép **tag GORM trên domain model** (§6.3 cấm) hay tách model persistence riêng.
8. Có thêm stage **convention-scan** và **golangci-lint** (kèm file cấu hình chung) vào Jenkins để không bypass được bằng `--no-verify`.
9. **Key JSON request/query**: FE mặc định snake_case hoá body và query trong khi v2.0 dùng camelCase (`ParsePagination` đã nhận cả `pageSize`/`page_size`; body và query khác chưa chốt) — xem [api-standard.md](../api-standard.md#7-tương-thích-fe-portal-spa).
