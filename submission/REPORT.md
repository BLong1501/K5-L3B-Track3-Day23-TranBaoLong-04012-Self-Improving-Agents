# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | Mode `mock`, model `mock-model` (chạy offline trên WSL2 Ubuntu với Python 3.12.16, chi phí 0 USD, tái lập hoàn toàn theo đường core). |
| Lý do chọn ngưỡng trước val | Chốt trước khi tạo ứng viên theo chuẩn PREREG: yêu cầu min_net_gain >= 4 (+10 pp trên 40 cặp val) để vượt nhiễu nhỏ; giới hạn max_broken <= 2 và max_protected_broken = 0, max_critical = 0 nhằm ngăn hồi quy các tác vụ trọng yếu; max_token_increase_pct <= 20% tránh nhồi prompt; báo cáo p-value McNemar và CI 90% (alpha = 0.10, require_significance = false) vì cỡ mẫu n = 40 còn nhỏ; smoke_required = 3 đảm bảo bản đích chạy ổn định trước khi đổi ACTIVE. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không (`used_example: false`, `edited_by_human: false`). Ứng viên `v1` được tạo bằng `python run.py propose` từ `submission/idea.json` dựa trên bằng chứng `dev`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 69b62f3736c04035373cd2f786ce76c8a953b70b0b5399a32d4c7bfdbc7ebaac |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15 pp |
| Dự đoán Δtoken | 8 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 16 / 9 / 4 / 11 |
| Hồi quy protected | 0 |
| Δpass | 12,50 pp |
| McNemar exact p | 0,2668 |
| Khoảng tin cậy 90 % | -2,50 đến 27,50 pp |
| Δtoken | 13,12 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Thêm 2 câu vào `system_prompt.md`: (1) Câu về `chunk` dựa trên cụm `chunk:edge_empty` (`dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf`): cả 3 bài qua `test_visible` nhưng trượt `evaluator` với tag `edge_empty` vì prompt `v0` chưa nhắc giữ batch cuối và từ chối input rỗng hoặc `size <= 0` như `issue.md`. (2) Câu về `moving_average` dựa trên cụm `moving_average:edge_window` (`dev-moving-average-67f4d2b7bd`, `dev-moving-average-e03ee8f35c`, `dev-moving-average-fb26dc304b`): cả 3 bài qua `test_visible` nhưng trượt `evaluator` với tag `edge_window` vì thiếu kiểm tra `window <= 0`, `window > len(items)` và input rỗng. Cả 2 câu nêu rõ theo từng họ để không làm ảnh hưởng quy tắc trả `[]` khi rỗng của `paginate`. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | Quyết định: **REJECT** (mã thoát `1`), giữ `versions/ACTIVE` ở `v0`. Lý do vi phạm: `Số tác vụ bị làm hỏng c = 4 vượt ngưỡng max_broken = 2` (ứng với ngưỡng `max_broken = 2` trong `PREREG.json`). Các ngưỡng còn lại đều đạt: `b - c = 5 >= min_net_gain (4)`, `c_protected = 0 <= max_protected_broken (0)`, `critical = 0 <= max_critical (0)`, `Δtoken = +13,12% <= max_token_increase_pct (20%)`. Với `require_significance = false` (`alpha = 0,10`), không dùng `p` để chặn nhưng `p = 0,2668` và CI 90% `[-2,50; 27,50] pp` chứa 0 cũng cho thấy cải thiện chưa đủ vững. |
| Δpass và Δtoken: dự đoán so với đo thật | `Δpass`: dự đoán `+15 pp`, đo thật `+12,50 pp` (lệch `-2,50 pp`, v0 đạt 20/40, v1 đạt 25/40; dù `chunk` tăng 4 bài, 4 ca hồi quy ở họ khác kéo tăng ròng xuống `+5/40` và `moving_average` chưa đổi kết quả). `Δtoken`: dự đoán `+8%`, đo thật `+13,12%` (cao hơn `+5,12` điểm phần trăm; tăng từ `466,55` lên `527,75` token/tác vụ, tức `+61,20` token/tác vụ do 2 câu thêm vào `system_prompt.md` lặp lại trên mọi lượt gọi). |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Có 13 cặp đổi kết quả (`b = 9`, `c = 4`, `c_protected = 0`). Cải thiện (`b = 9`): `chunk` 4 bài (`val-chunk-09ac7d7dec`, `val-chunk-0cb759c88b`, `val-chunk-3877a78313`, `val-chunk-aca6163b3d`), `merge_config` 1 (`val-merge-config-ab1d9cd77f`), `normalize_name` 1 (`val-normalize-name-9e8f1ddaab`), `paginate` 1 (`val-paginate-2f5a39369a`), `parse_ts` 1 (`val-parse-ts-8ddd7cdd5c`), `round_money` 1 (`val-round-money-a9c0827bec`). Bị làm hỏng (`c = 4`, đều `protected = false`): `paginate` 1 bài (`val-paginate-5fb5a41903`), `parse_ts` 1 bài (`val-parse-ts-10e8fa469a`), và `round_money` 2 bài (`val-round-money-5f2bccfabe`, `val-round-money-8efec29567`). Hai họ `moving_average` và `dedupe` có 0 flip. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Cỡ mẫu `n = 40` (5 bài mỗi họ) còn nhỏ nên phương sai ước lượng lớn: dù tăng ròng `+12,50 pp`, khoảng tin cậy bootstrap 90% trải rộng `[-2,50; 27,50] pp` (cắt qua 0) và `p = 0,2668`. Nếu lặp lại thử nhiều ứng viên rồi chọn bản tốt nhất trên cùng tập `val`, sẽ phát sinh thiên lệch chọn lọc (winner's curse), khiến `val` mất tính độc lập. Ngoài ra, bộ tác vụ ở mode `mock` là dữ liệu tổng hợp xác định nên chưa phản ánh dao động ngẫu nhiên của LLM thật. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO** (giảng viên sẽ chạy tập held-out sau bước freeze trên cả `v0` và ứng viên `v1` đã khóa để đối chiếu khả năng tổng quát hóa với `val`). |
| Bước tiếp theo và cách kiểm chứng | Vì `v1` bị **REJECT**, giữ nguyên `v0` làm `ACTIVE` trên workspace nộp bài. Ở vòng lặp tiếp theo trên một workspace/nhánh mới độc lập: (1) Rút gọn chỉ dẫn thành câu ngắn, chính xác hơn cho từng họ (hoặc tách thành 1 tệp `skills/*.md`) để khắc phục nhóm `moving_average` mà không gây nhiễu sang `paginate`, `parse_ts`, `round_money`, đồng thời hạ mức tăng token dưới `+8%`; (2) Khóa lại ứng viên mới qua `guard` và `lock`, đo ghép cặp trên `val` và kiểm chứng bổ sung trên tập tách biệt (`val_b` / `held-out`) để tránh thiên lệch chọn lọc trên `val`, rồi đánh giá thêm độ ổn định nhiều lượt (`pass@3`/`pass^3`) nếu chuyển sang mode `live`. |
