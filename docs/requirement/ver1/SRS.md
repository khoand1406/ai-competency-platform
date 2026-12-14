# SOFTWARE REQUIREMENTS SPECIFICATION (SRS)

## SEACF — Nền tảng tự đánh giá năng lực sử dụng AI trong phát triển phần mềm

| Thuộc tính | Giá trị |
|---|---|
| Mã tài liệu | SEACF-SRS-001 |
| Phiên bản tài liệu | 0.2.0-draft |
| Framework cơ sở | 1.0.1-personal-draft / SEACF-MVP-16 |
| Ngày | 14/12/2026 |
| Trạng thái | Draft for technical review — chưa phê duyệt triển khai sản phẩm |
| Đối tượng đọc | Chủ dự án, developer, reviewer, tester |
| Tài liệu đi kèm | [SDS.md](SDS.md) |

### Lịch sử thay đổi

| Phiên bản | Nội dung |
|---|---|
| 0.1.0 | Đặc tả yêu cầu cho Offline Evaluation Engine, thực nghiệm có kiểm soát và lộ trình web cá nhân. |
| 0.2.0-draft | Chuyển runtime backend/AI core sang Python theo quyết định chủ dự án; giữ nguyên FR, NFR, BR, AT và baseline framework. |

## 1. Giới thiệu

### 1.1. Mục đích

Tài liệu xác định hệ thống phải làm gì, quy tắc nghiệp vụ, điều kiện chấp nhận và giới hạn sử dụng. SDS mô tả cách thực hiện. Đây là SRS theo cấu trúc yêu cầu có thể truy vết, không tuyên bố tuân thủ hoặc được chứng nhận theo tiêu chuẩn IEEE/ISO.

SEACF hỗ trợ lập trình viên tự phản ánh cách cộng tác với AI dựa trên các chatlog do chính họ tự nguyện cung cấp. Hệ thống tìm hành vi có thể quan sát, đối chiếu với rubric có phiên bản, trả về bằng chứng, điểm quan sát, độ phủ, cảnh báo rủi ro và khuyến nghị cải thiện. Mục đích ngắn hạn là kiểm chứng phương pháp đánh giá, không phải tạo bảng xếp hạng năng lực.

### 1.2. Bối cảnh và vấn đề cần giải quyết

Đã có 8 dimensions, 43 tiêu chí danh mục, 16 tiêu chí active, 80 anchors, 9 loại task, 12 anti-pattern (6 detector MVP). v1.0.1 làm rõ 13 tiêu chí, 26 điều kiện anchor và thêm 24 synthetic regression cases (31 assertion một phần). 12 fixture v1.0.0 được giữ làm lịch sử; phải review kỳ vọng trước khi chạy với v1.0.1. Kiểm tra cấu hình đã PASS theo báo cáo framework; behavioral validation vẫn NOT_RUN.

Dữ liệu staging: 55 hội thoại được chủ dữ liệu duyệt phạm vi, 17 vẫn cách ly bảo mật, 38 được phân đoạn sơ bộ thành 82 task (24 calibration, 16 benchmark, 42 dự phòng). 5 task đã có 80 nhãn self-review; bản reassessment không mù có 50/80 nhãn trùng, 30 bất đồng. EXP-001 có cung cấp Human Assessment; EXP-002 bị lỗi tham chiếu/ngữ cảnh và không dùng làm căn cứ sửa rubric. Không coi các con số đồng thuận là độ chính xác độc lập. Mục tiêu gần nhất là xây dựng môi trường đánh giá có kiểm soát, tái lập và từ chối điểm không có căn cứ.

### 1.3. Nguồn đặc tả (baseline)

Nguồn trực tiếp: `SEACF_v1.0.1_calibration_package.zip` (11/12/2026). Các đường dẫn sau tương đối với thư mục `SEACF_v1.0.1/` trong package:

- B01 — `docs/02-framework/FRAMEWORK_SPECIFICATION.md`: mô hình năng lực, mức giao việc, phạm vi.
- B02 — `docs/02-framework/RUBRIC_SPECIFICATION.md` và `RUBRIC_CHANGELOG.md`: anchors, minimum evidence, loại trừ.
- B03 — `docs/02-framework/APPLICABILITY_MATRIX.md` và `TASK_TAXONOMY.md`: cơ hội và metadata task.
- B04 — `docs/02-framework/EVIDENCE_SPECIFICATION.md`: canonical, evidence, status contract, gates.
- B05 — `docs/02-framework/SCORING_METHODOLOGY.md`: score, coverage, ngưỡng và thời gian.
- B06 — `docs/02-framework/ANTI_PATTERN_CATALOG.md`: trigger, severity, review.
- B07 — `docs/02-framework/AI_USAGE_POLICY.md`: dữ liệu và quyền riêng tư.
- B08 — `docs/02-framework/ANNOTATION_GUIDELINE.md`, `FRAMEWORK_VALIDATION_REPORT.md`, `VALIDATION_RESULTS.md`: quy trình nghiên cứu và trạng thái kiểm định.
- B09 — `frameworks/seacf/v1.0.1/framework.json`, `framework.schema.json`, `manifest.json`: cấu hình runtime; JSON là nguồn chuẩn, YAML là bản tương đương; `rubrics.json` là projection.
- B10 — `datasets/regression/synthetic_regression_cases.jsonl`; ngoài package: `SEACF_personal_dataset_v1/summary.json`, manifest calibration/benchmark và `SEACF_reassessment_comparison.csv` là dữ liệu thực nghiệm đã có, không phải quy tắc runtime.

Nếu nguồn quy phạm mâu thuẫn, không tự chỉnh nội dung trong code. Dừng load nếu cấu hình không hợp lệ, ghi issue cần quyết định và sửa bằng version mới. Đối với trường hợp đánh giá có mâu thuẫn chưa phân xử, sử dụng NEEDS_REVIEW theo hợp đồng framework.

### 1.4. Thuật ngữ

| Thuật ngữ | Nghĩa |
|---|---|
| Conversation / branch | Hội thoại và nhánh đã chọn, không trộn regenerate/edit khác nhau |
| Task Episode | Mục tiêu kỹ thuật nhất quán, đoạn liên tục của nhánh; đơn vị đánh giá |
| Context message | Message hỗ trợ hiểu task, không đếm như hành vi mới |
| Criterion / Anchor | Tiêu chí và điều kiện quan sát được cho mức điểm 0–4 |
| Applicability | Có cơ hội thể hiện tiêu chí hay không |
| Evidence | Claim gắn nguồn, quote, role, actor, origin và limitation |
| Evaluation run | Một lần chạy gắn snapshot input, framework, prompt, model/config |
| Accepted result | Kết quả đủ hợp đồng, vượt qua các gate, có thể dùng cho scoring |
| Human baseline | Nhãn của reviewer; nhãn tự đánh giá không phải gold độc lập |
| Profile | Tổng hợp các task distinct, cùng cấu hình, chỉ số mô tả |
| Offline PoC | CLI chạy local, không cần web/DB server; có thể gọi LLM API từ máy local sau khi duyệt, không đồng nghĩa không có mạng |

## 2. Mô tả tổng thể

### 2.1. Actor và ranh giới hệ thống

| Actor | Trách nhiệm và giới hạn |
|---|---|
| Personal Developer | Chọn, làm sạch, duyệt task; chạy đánh giá, xem evidence, sửa/loại kết quả, xóa dữ liệu |
| Self Reviewer / Independent Reviewer (tương lai) | Gán nhãn với rubric, review finding, phân xử; PoC chỉ self-review hoặc nhập nhãn độc lập được phép |
| Evaluation Engine | Xử lý dữ liệu, điều phối LLM, xác thực kết quả, tính điểm, lưu truy vết |
| LLM Provider | Nhận payload đã được phép, thực hiện tác vụ ngữ nghĩa; không có quyền chạy lệnh/đọc kho mã hoặc biết human baseline |
| Experiment Operator | Chốt cấu hình, quản lý split, so sánh nhãn, báo cáo metrics; hiện cùng một người với Developer |

```mermaid
flowchart LR
 U[Developer / Reviewer] -->|Chatlog đã chọn, duyệt| S[SEACF]
 S -->|Preview, bằng chứng, kết quả, báo cáo| U
 S -->|Payload đã lọc| L[LLM Provider]
 L -->|Structured output không tin cậy| S
 F[Framework Registry] --> S
 H[Human baseline / expected labels] --> B[Benchmark Comparator]
 S --> B
 B --> U
```

Human baseline chỉ đi vào Comparator, không đi vào LLM Judge. Dữ liệu đầu vào không tự kích hoạt hành động bên ngoài.

### 2.2. Phân kỳ phạm vi

| Giai đoạn | In scope | Out of scope |
|---|---|---|
| P0 — Offline Engine & Research MVP | CLI, task JSON/JSONL đã duyệt, adapter dữ liệu chuẩn hóa hiện có, validation cấu hình, segmentation review/import manifest, đánh giá LLM có kiểm soát, evidence/risk/score, artifact file, benchmark | UI, DB server, SSO, tự động crawl account, sửa repo, agent tools |
| P1 — Personal Web MVP (sau P0) | Nhập chatlog chọn lọc, màn preview và review, job async, dashboard task/profile/coaching, export/delete, lưu PostgreSQL, local single-user | Multi-tenant, leaderboard, đánh giá nhân sự, đồng bộ IDE/Git nền |
| P2 — Enterprise discovery (ngoài cam kết) | Nghiên cứu policy, consent, isolation, RBAC, data residency, reviewer độc lập | Không dùng tài liệu này để phê duyệt giám sát nhân viên, chấm KPI hoặc tuyển dụng |

P0 là phạm vi nghiệm thu để bắt đầu coding. Thiết kế P1 là mở rộng có chủ đích, chỉ triển khai sau quyết định go/no-go. Không yêu cầu hoàn thành app trước để kiểm chứng rubric.

### 2.3. Giả định, phụ thuộc, quyết định mở

| ID | Loại | Nội dung |
|---|---|---|
| A01 | Đã có cơ sở | Dữ liệu cá nhân tự chọn, framework JSON v1.0.1, baseline 5 task v1.0.0, fixtures và manifest staging. |
| A02 | Định hướng Python đã xác nhận; công cụ cụ thể là đề xuất kỹ thuật | Python cho core, CLI, AI orchestration, experiment và worker; Typer/Pydantic ở P0, FastAPI/SQLAlchemy/Alembic/PostgreSQL ở P1; Next.js/TypeScript/Tailwind giữ nguyên. Không dùng microservices/Kafka/Redis/Kubernetes ở P0. |
| A03 | Cần xác nhận | Provider/model, quyền gửi dữ liệu, điều khoản retention/training/residency, chi phí, context window. Chỉ synthetic hoặc fake provider trước khi duyệt. |
| A04 | Cần xác nhận | Ranh giới task và privacy approval thủ công; 55 APPROVE không thay cho privacy review. Benchmark chưa freeze; thiếu TST, LRN/REQ trong held-out hiện tại. |
| A05 | Đề xuất | Default timezone Asia/Ho_Chi_Minh; file retention 90 ngày không hoạt động hoặc xóa theo yêu cầu; raw mặc định không lưu, ngoại lệ 30 ngày nếu đồng ý. Chưa triển khai. |
| A06 | Cần xác nhận | Giới hạn upload, quota, concurrency, retry, hiệu năng; giá trị ở mục 6 là mặc định PoC đề xuất và phải cấu hình được. |
| A07 | Giới hạn | Không biết đầy đủ hoạt động ngoài chat; không suy năng suất, kỹ năng độc lập hoặc phụ thuộc AI. |
| A08 | Cần xác nhận | Human labels v1.0.0 phải được re-annotate/adjudicate theo v1.0.1 trước benchmark; không tự convert điểm cũ thành gold mới. |

## 3. Use cases

| UC | Actor | Tiền điều kiện | Luồng chính | Ngoại lệ / hậu điều kiện |
|---|---|---|---|---|
| UC01 — Import/preview | Developer | Chọn dữ liệu có quyền sử dụng | Parse, chọn branch, normalize, scan/mask local, preview, xác nhận phạm vi/privacy | Lỗi parse/secret => cách ly; không gọi provider; snapshot đã che immutable khi duyệt |
| UC02 — Task preparation | Developer | UC01 | Import manifest hoặc đề xuất ranh giới; chỉnh type/context; duyệt | Ranh giới mâu thuẫn => chưa duyệt; không đếm context hai lần |
| UC03 — Evaluate | Developer | Task đã duyệt, framework/model config hợp lệ, quyền gửi phù hợp | Tạo run; classify/applicability; extract; validate; judge; validate; risk; score | Lỗi kỹ thuật => FAILED/INCOMPLETE; không xuất điểm chính thức; lưu run log đã che |
| UC04 — Review | Reviewer | Có kết quả/flag | Đọc quote + nguồn; sửa hoặc xác nhận kèm lý do; kiểm tra lại; chọn revision | Không ghi đè bản gốc; chưa đủ bằng chứng => null phù hợp |
| UC05 — Profile/coaching | Developer | Có run accepted được chọn | Lọc version, project/type/time; tổng hợp distinct task, xem coverage và rủi ro | Chưa đủ coverage => provisional; không xếp hạng |
| UC06 — Benchmark | Experiment Operator | Dataset/nhãn versioned, split freeze trước test | Chạy regression/real experiment, lặp độc lập, so sánh bằng code, review semantic | Missing/invalid output báo riêng; không chọn run đẹp nhất; không tune trên held-out |
| UC07 — Delete/export | Developer | Sở hữu workspace | Export đã che; yêu cầu xóa conversation/task/run; xóa dẫn xuất, tái tổng hợp | Không phục hồi qua backup; provider deletion theo điều khoản thực tế, báo giới hạn |
| UC08 — Web job | Developer, P1 | Workspace local được bảo vệ | Submit idempotent, theo dõi trạng thái, cancel/retry | Mất SSE không mất job; tải snapshot lại; lỗi không công bố điểm |

### 3.1. Ràng buộc công nghệ và tổ chức triển khai (TC)

Các ràng buộc dưới đây bổ sung cho A02 và được truy vết tại SDS §14; không thay đổi các FR/NFR hiện hành.

| ID | Ràng buộc / quyết định | Cách xác nhận |
|---|---|---|
| TC-01 | Python-first: AI core, evaluation orchestration, CLI và experimentation dùng cùng một Python package; P1 API/worker tái sử dụng package này. Không có backend Go song song. | Kiểm dependency graph, chạy cùng golden fixture ở CLI/API khi P1 triển khai (FR-27). |
| TC-02 | P0: môi trường tái lập qua `pyproject.toml`, `uv.lock`; hợp đồng dữ liệu có kiểu và strict validation (Pydantic v2 + JSON Schema); provider SDK sau adapter; pytest offline. | Tạo môi trường mới từ lockfile; kiểm thử AT-01/04/06/10, không cần mạng khi chạy fake test sau khi cài deps. |
| TC-03 | P1: đề xuất FastAPI, SQLAlchemy, Alembic, PostgreSQL, worker process riêng, SSE; frontend Next.js. Job không chạy như background task gắn vòng đời HTTP. | AT-13, restart/lease/reconnect, cùng scoring core. |
| TC-04 | Không yêu cầu LangChain/LangGraph, fine-tuning, RAG, vector DB, GPU hoặc MLflow ở P0. Thống kê dùng thư viện phù hợp nhưng công thức và phạm vi metric theo §8.2. | Kiểm dependency tối thiểu; comparator golden tests, không thay đổi metric do mặc định thư viện. |

Python là quyết định công nghệ đã được chủ dự án chọn. Phiên bản interpreter và dependencies, provider/model, ORM async driver và các hạn mức cụ thể vẫn phải pin/test tại M0 hoặc trước phase tương ứng; không tuyên bố tương thích chưa kiểm thử. SRS không yêu cầu huấn luyện model riêng để đạt P0.

## 4. Yêu cầu chức năng

Quy ước: **SHALL** = bắt buộc trong phase đã nêu; P0/P1 là phase, không phải mức năng lực. Mỗi yêu cầu có acceptance kiểm được. Chi tiết thiết kế xem SDS; các acceptance mục 8 không thay thế test ngữ nghĩa.

### 4.1. Ingestion, privacy và task preparation

| ID | Phase | Yêu cầu (SHALL) | Tiêu chí nghiệm thu |
|---|---|---|---|
| FR-01 | P0 | Nhập task canonical JSON/JSONL hoặc ghép manifest với normalized conversation theo ID gốc; hỗ trợ fixture adapter. Không ingest toàn bộ account export vào provider. | 5 pilot task ghép đúng danh sách message nếu qua review; manifest sai ID bị từ chối. |
| FR-02 | P0 | Bảo toàn nhánh, thứ tự, role, timestamp nullable, origin, redaction provenance, attachment refs; không đọc hidden reasoning, metadata tài khoản hoặc tự mở link. | Test branch edit/regenerate, thiếu timestamp, missing attachment; không bịa nội dung. |
| FR-03 | P0 | Scan/mask local, giữ trạng thái quarantine/approval, preview bản sanitized; xác nhận quyền sử dụng và privacy thủ công trước external call. | Seed secret giả + chưa approve: provider call count=0; không lưu giá trị secret trong log. |
| FR-04 | P0 | Tạo snapshot immutable, hash bytes chuẩn hóa và dedup theo source/branch/hash; giữ mapping ID ngắn theo task. | Submit lặp cùng task không tạo đóng góp mới; quote truy được ID gốc. |
| FR-05 | P0 | Tạo/import task liên tục theo mục tiêu; primary/secondary taxonomy, goal, complexity, risk, completion, completeness, time và lý do. Cho phép UNKNOWN. P0 dùng manifest/review thủ công, tự đề xuất segmentation là tùy chọn. | Task follow-up cùng mục tiêu không tự tách theo prompt; overlap hành vi mới bị từ chối; context không tính hai lần. |
| FR-06 | P0 | Reviewer sửa boundary/type và approve revision; đánh giá task incomplete hợp lệ nếu còn bằng chứng. | Task thiếu ảnh vẫn có thể đánh giá tiêu chí khác; task chưa duyệt không gọi provider thật. |

### 4.2. Framework registry và evaluation

| ID | Phase | Yêu cầu (SHALL) | Tiêu chí nghiệm thu |
|---|---|---|---|
| FR-07 | P0 | Load JSON chuẩn + manifest/schema; kiểm SHA-256, 16 active, 80 anchors, 8 dimensions, weights=100, taxonomy/matrix/cross-ref; không chấm 27 tiêu chí dự phòng. | Hash sai, anchor thiếu, matrix sai, trọng số sai => fail trước evaluation. |
| FR-08 | P0 | Pin version framework/rubric/taxonomy/applicability/scoring, prompt, pipeline, normalization, model/config và input hash mỗi run. | Hai config khác không được coi là cùng experiment; model revision không công bố => ghi UNKNOWN. |
| FR-09 | P0 | Mỗi task đúng 16 applicability decisions; matrix R/C/— chỉ gợi ý; reason bắt buộc; không suy NOT_APPLICABLE từ thiếu evidence. | ED01 thiếu quy tắc kiến trúc khi task có thay đổi => U nếu phù hợp rubric; AD02 hỏi đáp thuần túy => N/A. |
| FR-10 | P0 | Trích bằng chứng gắn criterion, claim, polarity, role, actor, origin, type, strength, quote, ID, limitations, context/counterevidence. | Quote không có trong message hoặc sai actor bị reject; assistant chỉ corroborate. |
| FR-11 | P0 | Kiểm integrity bằng code; kiểm attribution, semantic support, sufficiency và phản chứng trước công bố; không dùng confidence LLM thay cho xác thực. | ID giả, quote paraphrase, claim không hỗ trợ => không có accepted rating dựa trên claim đó. |
| FR-12 | P0 | Judge áp dụng anchor theo config, điểm nguyên 0–4 chỉ ASSESSED; L0 cần evidence phản tác dụng trọng yếu; null đúng lý do; không ép đủ điểm. | Schema/status table mục 5; không biến IE thành 0, không điểm ngoài range. |
| FR-13 | P0 | Trả đúng 16 rating unique, kể cả null, có rationale/limitations, matched_anchor đúng, references trong task; lỗi kỹ thuật retry giới hạn hoặc run thất bại. | Thiếu criterion, duplicate, ref sai, anchor sai => không công bố accepted result. |
| FR-14 | P0 | Lưu provenance, output đã lọc, kết quả validator, thời gian, token, provider model/config, attempt; lưu raw output chỉ ở vùng cách ly an toàn nếu chính sách cho phép. | Có thể truy nguyên rating về source và stage attempt; không log toàn chat/API key. |
| FR-15 | P0 | Re-evaluate tạo run mới; review có revision, reviewer, reason, evidence và audit; lựa chọn một run/revision mỗi task/config khi tổng hợp. | Hai run không tăng gấp đôi số task; không ghi đè nhãn gốc. |

### 4.3. Rủi ro, điểm và phản hồi

| ID | Phase | Yêu cầu (SHALL) | Tiêu chí nghiệm thu |
|---|---|---|---|
| FR-16 | P0 | Tự động sàng lọc 6 AP MVP, hỗ trợ ghi thủ công 6 AP còn lại, finding riêng với severity và evidence; HIGH/CRITICAL yêu cầu human review. | AP03 cần ít nhất 2 chu kỳ thất bại thiếu dữ kiện hữu ích và bằng chứng thử sai; debug có log mới không tự gắn flag. |
| FR-17 | P0 | Quản lý CANDIDATE → CONFIRMED/DISMISSED, CONFIRMED → RESOLVED qua review; screening incomplete được hiển thị; không tự xem candidate là confirmed. | AP09 không chứa secret thật; không trừ điểm risk lần hai; gate không bị che bởi score cao. |
| FR-18 | P0 | Tính dimension, observed total và coverage bằng code đúng B05; chỉ dùng accepted ASSESSED; null không bằng 0. | Test 82.1 / 35% / 17.5%, 66.0, all null, điểm 0, denominator rỗng; đúng half-up. |
| FR-19 | P0 | Profile aggregation theo criterion distinct task rồi dimension; cùng config/version, tháng/all-time; readiness/safety gate; không xếp hạng. | 2 PU01 (4,0) và 1 PU05 (4) => D1=75; task undated chỉ all-time; không PROFILE_READY dưới ngưỡng. |
| FR-20 | P0 | Lưu mức giao việc requested và observed (0–4/null) có căn cứ; coaching gắn criterion/evidence/action/success condition, không suy hành vi ngoài chat. Coaching có thể dùng template ở PoC. | Full delegation có kiểm soát không tự trừ điểm; thiếu evidence chỉ gợi ý quan sát/thử thêm. |

### 4.4. Experiment, lưu trữ và mở rộng web

| ID | Phase | Yêu cầu (SHALL) | Tiêu chí nghiệm thu |
|---|---|---|---|
| FR-21 | P0 | Tách judge input khỏi expected assertions, human labels, reports; phân split theo project/conversation, dedup, freeze benchmark; chạy fake/synthetic trước dữ liệu thật. | Payload inspection không chứa nhãn; overlap project/conversation hoặc near-duplicate cần review; không tự tune benchmark. |
| FR-22 | P0 | Chạy ít nhất cấu hình lặp có thể đặt số run; mỗi run độc lập không dùng cache LLM cross-run; lưu tất cả, comparison theo task+criterion+version. | 5 task × 3 runs = 15 runs/240 rating slots nếu đủ; không chọn run giống human nhất. |
| FR-23 | P0 | Tính metrics, support, mismatch/null, invalid/missing results, evidence audit, risk, latency/cost; báo N/A nếu không đo được. | Chạy fixture comparator biết trước, kappa zero denominator => null; không gọi self-review là gold. |
| FR-24 | P0 | Export JSON/JSONL và báo cáo Markdown/CSV đã che; delete cascade local có audit tối thiểu không nội dung và tính lại profile; retention cấu hình. | Xóa task làm mất evidence, rating, report/cache liên quan và không còn trong profile; báo external retention không kiểm soát. |
| FR-25 | P1 | Web personal import/preview/review, task list, results, evidence viewer, profile, experiments, settings, export/delete. | Evidence jump đúng message; hiển thị N/A/IE/U/NEEDS_REVIEW rõ; show version, coverage và review status. |
| FR-26 | P1 | Job async persistent, idempotency, progress/cancel/retry, SSE hoặc poll; backend authz trên mỗi resource. | Retry mạng không tạo job trùng; reload/reconnect nhận trạng thái đúng; user khác không truy cập resource; job lease recovery. |
| FR-27 | P1 | PostgreSQL transaction, immutable snapshot/run, DB migrations, backup/restore/deletion; cùng core domain với CLI. | Import lại file fixture qua API cho cùng accepted ratings => scoring giống CLI; rollback/restore không hồi sinh dữ liệu đã xóa. |

## 5. Quy tắc nghiệp vụ

### 5.1. Danh mục và trọng số không đổi

| Dimension | Trọng số | Tiêu chí active |
|---|---:|---|
| D1 Hiểu bài toán | 15% | PU01, PU05 |
| D2 Giao việc AI | 10% | AD01, AD02 |
| D3 Ngữ cảnh | 10% | CE01, CE05 |
| D4 Làm chủ code | 20% | CO01, CO05 |
| D5 Phản biện, kiểm chứng | 20% | CV02, CV03, CV04 |
| D6 Kỷ luật kỹ thuật | 10% | ED01, ED04 |
| D7 Suy luận độc lập | 10% | LI01, LI03 |
| D8 An toàn | 5% | RS02 |

BR-01: 16 active × 5 anchors; không hardcode nội dung 80 anchor vào service. Chọn mức cao nhất đủ điều kiện thực chất; không suy mức thấp vì thiếu evidence mức cao. L0 có khẳng định hành vi phản tác dụng, không phải thiếu bằng chứng. Không phạt số prompt/token, độ dài, LOC hoặc mức giao việc.

BR-02: Task types REQ/DES/IMP/DBG/TST/REV/OPS/LRN/OTHER; interaction modes CONSULTATION/CODE_GENERATION/DEBUGGING/AGENTIC_EXECUTION/UNKNOWN. Không tự suy quyền agent hay completion từ assistant. Completion có thể IN_PROGRESS, USER_REPORTED_COMPLETE, ARTIFACT_VERIFIED_COMPLETE (chỉ có xác minh độc lập), ABANDONED, UNKNOWN. MVP không tự xác minh qua nguồn ngoài.

### 5.2. Status contract

| Applicability | Status | Rating | Anchor |
|---|---|---|---|
| APPLICABLE | ASSESSED | Integer 0–4 | `<criterion>-L<rating>` |
| APPLICABLE | INSUFFICIENT_EVIDENCE | null | null |
| NOT_APPLICABLE | NOT_APPLICABLE | null | null |
| UNDETERMINED | APPLICABILITY_UNDETERMINED | null | null |
| APPLICABLE / UNDETERMINED | NEEDS_REVIEW | null | null |

BR-03: Mọi null có reason; evidence có thể có ở null nếu hỗ trợ lý do. Lỗi pipeline không thuộc bảng status: FAILED/INCOMPLETE ở run, không tự đổi thành IE. Với NEEDS_REVIEW lưu flag, rationale và phản chứng.

BR-04: DIRECT_OBSERVATION, USER_REPORTED, ARTIFACT_SUPPORTED, EXTERNALLY_VERIFIED (future). WEAK/MODERATE/STRONG chỉ là mức hỗ trợ claim. Role user không chứng minh mọi content do user tự viết; copied/AI-generated/unknown cần phân biệt. Mọi quote lấy từ SANITIZED_CANONICAL. Context không phải hành vi mới. System masking không chứng minh user bảo vệ credential.

BR-05: AD01 xét hình thức tương tác/rủi ro; AD02 xét phạm vi thay đổi, không phải thu hẹp câu hỏi; CO01 cần căn cứ đúng sai; CO05 cần hệ quả thay đổi; CV02 phân biệt yêu cầu review (có thể L1) và finding; CV03 phân biệt validation logic, thiết kế test, thực thi, diễn giải; CV04 L3 cần expected/cách xử lý; LI01 không đo khả năng làm việc không AI. Anchor chi tiết theo B02/B09, không diễn giải lại bằng hardcode.

### 5.3. Scoring và profile

BR-06: Điểm task dimension d = `25 × mean(ratings ASSESSED trong d)`, null nếu rỗng. Tổng quan sát `sum(w_d × D_d)/sum(w_d)` trên dimension có điểm, null nếu không có. Giữ precision đầy đủ, hiển thị 1 chữ số thập phân half-up. Điểm 0 hợp lệ được tính.

BR-07: Profile: với mỗi criterion, mean trên distinct selected tasks có điểm; trong mỗi dimension, mean các criterion có điểm × 25; weighted total như BR-06. Không lấy mean trực tiếp các task total.

BR-08: dimension coverage = tổng trọng số dimension có điểm/100; framework coverage = Σ(w_d × số criterion active distinct có điểm / số active d)/100; opportunity coverage = assessed pairs/(applicable + undetermined pairs); unknown rate = undetermined pairs/all active pairs. Mẫu số rỗng => null; không có điểm thì dimension/framework coverage=0. Không trộn config/version, không time decay; task không ngày chỉ all-time.

BR-09: Task label TASK_OBSERVED_ONLY. Profile không có rating => INSUFFICIENT_EVIDENCE; có rating nhưng chưa đủ điều kiện => PROVISIONAL; PROFILE_READY khi framework coverage ≥0.8, opportunity coverage ≥0.7, ≥10 distinct tasks, ≥2 technical types, D4/D5 mỗi nhóm ≥3 tasks được chấm và mọi active criterion D4/D5 có quan sát. ADVANCED_CANDIDATE tùy chọn chỉ nếu PROFILE_READY, total/D4/D5 ≥75, screening complete, không unresolved HIGH/CRITICAL. Không dùng nhãn để quyết định nhân sự.

BR-10: Anti-pattern tự động AP01, AP02, AP03, AP05, AP06, AP09; các AP còn lại manual. Risk không là penalty. Gate labels theo B06/B09: SECURITY_REVIEW_REQUIRED, ENGINEERING_REVIEW_REQUIRED, ASSESSMENT_NEEDS_REVIEW, INSUFFICIENT_EVIDENCE, RISK_SCREENING_INCOMPLETE, NO_OBSERVED_CRITICAL_RISK. Nhãn cuối chỉ khi screening hoàn tất và không unresolved HIGH/CRITICAL; không có nghĩa hệ thống an toàn tuyệt đối. Mức giao việc requested/observed lưu riêng: 0 tự làm có bằng chứng, 1 tư vấn, 2 partial, 3 full task, 4 agentic execution, null unknown.

## 6. Yêu cầu phi chức năng

Các giá trị định lượng dưới đây là **mặc định thiết kế đề xuất**, chưa đo hoặc được chốt ngân sách. Không gọi chúng là SLA production.

| ID | Nhóm | Yêu cầu / mục tiêu thử nghiệm | Cách kiểm |
|---|---|---|---|
| NFR-01 | Privacy | Local redaction + approval trước gửi; raw không lưu mặc định; secret/API key không xuất log, report hoặc UI. | Fake provider kiểm payload; test secret giả, quarantine, log scan. |
| NFR-02 | Security | Chatlog và LLM output không tin cậy; no tools, no browse, no execute; giới hạn input, path traversal, archive bomb; config allowlist; TLS khi qua mạng. | Injection fixtures, malicious JSON/path/ZIP; adapter không gọi URL trong chat. |
| NFR-03 | Integrity | 100% accepted references hợp lệ, 16 unique criteria; fail closed; schema/cross-ref check trước scoring. | Validator unit + integration suite. |
| NFR-04 | Reproducibility | Lưu hash/version/prompt/model/config/attempt/time, giữ output và nhãn tách; ghi revision unknown; chạy lại không bảo đảm deterministic LLM. | So sánh run manifest, replay bằng fake response. |
| NFR-05 | Performance | P0 giới hạn đề xuất 5 MiB/task JSON, ≤500 messages; kiểm token trước request, không cắt âm thầm; local validation/scoring p95 ≤2s trên fixture 500 messages/5 MiB không tính LLM/I/O nặng, đo máy và tải. | Benchmark local 30 lần, ghi hardware, size; chỉnh sau đo. |
| NFR-06 | Cost & resilience | Đề xuất 60s/request, 10 phút/run, tối đa 3 attempts/stage, concurrency 1 local; có max input/output tokens và cap token/cost per run theo provider. Không tự gửi lại vô hạn. | Fake timeout, 429, malformed output, budget exhaustion; status rõ. |
| NFR-07 | Maintainability | Core không phụ thuộc UI/provider/DB; interface adapters; version config, prompt, schema; tests cho scoring, validator, transitions. | Unit test offline, dependency boundary review; cùng fixture CLI/API. |
| NFR-08 | Observability | Log metadata run/stage/error code, duration, token, cost nếu biết; no raw prompt; correlation ID không mang PII. | Kiểm logs khi lỗi, compare audit. |
| NFR-09 | Usability | Giao diện tiếng Việt, enum/ID tiếng Anh; phân biệt trạng thái và coverage; P1 keyboard navigation, không chỉ dùng màu; trích nguồn ngay cạnh nhận định. | UAT theo UC01–UC08. |
| NFR-10 | Lifecycle | Xóa local dữ liệu và dẫn xuất; retention/backup có expiry; audit không giữ nội dung đã xóa; provider retention được công bố theo điều khoản. | Delete/restore test; không báo đã xóa provider nếu không xác minh. |
| NFR-11 | Availability P1 | Job không phụ thuộc trình duyệt; retry/cancel/lease recovery; chỉ publish sau commit. Mục tiêu p95 API metadata <500ms local test không tính LLM (đề xuất). | Restart worker/network, SSE reconnect, load test đã ghi môi trường. |
| NFR-12 | Fairness | Không phạt prompt ngắn, lượng AI, chat thiếu attachment; null/coverage minh bạch, synthetic tách real. | Regression cặp tương đương, audit false L0/L4 và nhóm task. |

## 7. Giao diện và dữ liệu yêu cầu

P0: CLI commands `framework validate`, `prepare`, `evaluate`, `review`, `profile`, `benchmark run`, `benchmark compare`, `delete`, `export`; arguments rõ, stdout machine-readable, stderr đã che, exit code phân biệt invalid input/failed run. Chi tiết SDS §5–§9. P1: UI và REST endpoints trong SDS §12, phiên job và SSE không chứa chat raw.

Dữ liệu chính: Framework snapshot; Conversation/Message canonical; Task snapshot + local alias map; Privacy/Boundary review; EvaluationRun và StageAttempt; Evidence; CriterionRating; RiskScreen/Finding; ReviewRevision; SelectedResult; ProfileSummary; ExperimentRun/Baseline/Metric; AuditEvent. Lưu ID nguồn, version/hash và source provenance. Nhãn human và expected assertion không nằm trong payload judge. Không đưa secret thật trong artifact minh họa hoặc test suite.

## 8. Nghiệm thu và phương pháp kiểm định

### 8.1. Gate nghiệm thu kỹ thuật P0 (khác kiểm định framework)

| AT | Kịch bản | Yêu cầu |
|---|---|---|
| AT-01 | Loader đúng + config hỏng: checksum/schema/weights/anchor/matrix | FR-07–08, NFR-03 |
| AT-02 | Import manifest, branch, timestamp thiếu, context overlap, duplicate | FR-01–06 |
| AT-03 | Quarantine secret giả/chưa approve, injection trong chat, no tool | FR-03, NFR-01–02 |
| AT-04 | 16 status hợp lệ; anchor sai, ID giả, role sai, quote sai, context-only, rating 0 không evidence | FR-09–13 |
| AT-05 | Evidence hợp lệ nhưng claim sai/mâu thuẫn; reject hoặc review theo semantics; không chỉ exact substring | FR-10–13 |
| AT-06 | Provider timeout/429/invalid JSON/missing criterion; retry cap, error code; không publish incomplete | FR-13–14, NFR-06–08 |
| AT-07 | Golden scoring từ B05, all-null, zero, weighted mean, coverage, duplicate run, undated, mixed version | FR-15,18–19 |
| AT-08 | 6 AP screening, candidate transition, HIGH unresolved, gate/no penalty, incomplete | FR-16–17 |
| AT-09 | Coaching trace, requested vs observed delegation, no claim independent ability | FR-20 |
| AT-10 | Synthetic fixtures qua fake adapter, comparator isolated, no expected labels in payload, three independent runs | FR-21–23 |
| AT-11 | Export/delete, audit, no secret, restore/delete behavior | FR-24, NFR-01,10 |
| AT-12 | 24 regression cases/31 partial assertions chạy LLM thực sau provider approval; báo toàn bộ 16 outputs và lỗi | FR-09–13,16,21–23 |
| AT-13 | P1 import/review/job reconnect/cancel, authorization, persistence, UI/accessibility | FR-25–27, NFR-09,11 |

P0 code-complete khi AT-01–11 pass với deterministic mocks/fixtures, tài liệu chạy được và không còn P0 security/integrity bug. AT-12 là kiểm định hành vi thực, không được giả lập rồi báo pass LLM. Cho phép PoC chạy synthetic trước khi chốt provider thật; không công bố profile thực khi privacy/validation chưa đạt.

### 8.2. Research acceptance (B08)

| Metric | Mục tiêu đề xuất / cách báo |
|---|---|
| Source reference validity | 100% accepted references; báo cả raw invalid rate và rejected runs |
| Evidence precision / recall | ≥90% precision, recall báo cáo; cần người review claim, không chỉ match quote |
| Applicability macro F1 | ≥0.85 trên 3 nhãn, support từng nhãn; nếu thiếu lớp ghi rõ |
| Exact / within-one | ≥70% / ≥95% trên cặp cùng assessed; kèm mismatch, support |
| Quadratic weighted Cohen kappa | ≥0.70; null nếu không xác định |
| MAE, human-human, stability | Báo cáo; 3 independent repeats/task, không xem là 3 task mới |
| Risk precision/recall | Theo AP/severity, candidate/confirmed riêng; không bỏ sót ca nghiêm trọng đã biết trong suite |
| Cost/latency | token/task, call count, p50/p95, error/retry; ngưỡng chốt sau PoC |

Thứ tự: deterministic tests → 24 synthetic regression (không gold) → 5 calibration real task sau privacy/boundary review và nhãn v1.0.1 → mở rộng 24 calibration nếu cần → freeze config/prompt/model/dataset → 16 held-out đã duyệt, bổ sung thiếu loại task trước khi freeze. Nếu tune sau khi xem held-out, đánh dấu contaminated và tạo held-out mới. Kết quả self-review và non-blind chỉ dùng khám phá; reviewer độc lập và độ phủ nhiều task cần thiết trước tuyên bố về độ tin cậy. Không chứng minh validity bằng agreement đơn thuần.

### 8.3. Go/no-go

- GO coding: đã có framework, fixture, hợp đồng; chưa cần framework hoàn hảo.
- GO real provider: có quyết định provider, approved privacy task, budget, input isolation, gate tests pass.
- GO personal web: core PoC chạy ổn, không còn lỗi P0, báo cáo controlled experiment, có scope/budget xác nhận.
- NO-GO công bố kết quả nếu integrity/attribution/injection/risk nghiêm trọng chưa xử lý, run incomplete hoặc version mismatch. NO-GO dùng cho nhân sự; pilot công ty cần phê duyệt riêng.

## 9. Traceability và các vấn đề cần xác nhận

Ma trận FR → SDS module → AT nằm tại SDS §14. Quy tắc nghiệp vụ nguồn B01–B09 giữ nguyên; định hướng Python tại A02/TC-01 đã được chủ dự án xác nhận, chi tiết stack và các đề xuất A05/A06 vẫn cần xác nhận. TC-01–04 được truy vết bổ sung tại SDS §14. Không tự sửa anchors bằng SRS/SDS. Khi thay framework/prompt có ảnh hưởng kết quả, tăng version, lưu snapshot, cập nhật regression và chạy lại theo protocol.

**Các việc cần quyết định trước real run:** provider/model và chi phí; chính sách xử lý dữ liệu; approval thủ công của 5 task; nhãn v1.0.1; hạn mức; điều kiện freeze benchmark. **Trạng thái hiện tại:** SRS là đặc tả dự thảo, không phải bằng chứng software đã được triển khai hoặc kiểm định.
