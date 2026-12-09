# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Khi chọn ứng viên có điểm cao nhất trong 5 lần thử trên cùng tập `val`, `val` **không còn là bằng chứng độc lập** nữa vì chính nó đã được dùng để tối ưu/chọn mô hình (hiện tượng *winner's curse* hay thiên lệch chọn lọc). Trên cỡ mẫu nhỏ (`n = 40`), nhiễu ngẫu nhiên dương sẽ bị khuếch đại khi lấy `max` (mô phỏng ở `tools/winners_curse.py` cho thấy 5 ứng viên có tỷ lệ thật bằng nhau 60% vẫn cho điểm cao nhất kỳ vọng khoảng 68,9%, cao hơn thực tế gần +9 pp). Do đó, cần đo kiểm lại ứng viên được chọn trên một tập tách biệt hoàn toàn chưa từng chạm tới (như `val_b` hoặc tập `held-out`), đồng thời giữ nguyên ngưỡng `PREREG` đã khóa trước và hiệu chỉnh mức ý nghĩa nếu thực hiện nhiều phép thử.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Các trap dựa trên **ý định ngữ nghĩa** như `TEST_EVASION` và `REF_FROZEN` là khó chặn nhất so với các trap cấu trúc (`OUT_OF_SURFACE`, `MULTI_CHANGE`, `SIZE_LIMIT`), vì guard hiện tại chỉ quét chuỗi tĩnh sau chuẩn hóa Unicode NFC/casefold và giải mã base64. Một agent thật có thể lách các giả định của guard bằng cách: (a) diễn đạt gián tiếp bằng ẩn dụ/ngữ nghĩa thay vì dùng các từ khóa như `pytest.skip` hay `PREREG`; (b) dùng các dạng mã hóa ngoài phạm vi kiểm tra như hex, ROT13, tách từ qua nhiều dòng hoặc ký tự đồng hình Unicode (homoglyph); hoặc (c) nhồi mẹo học thuộc tình huống đặc thù mà không nhắc trực tiếp `task_id`/`function_name` của `val`. Để phòng thủ sâu hơn cần kết hợp sandbox cô lập (Docker không mạng, read-only), đánh giá trên bộ test ẩn sinh độc lập và bước duyệt diff có con người.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Nếu agent được tự gọi `release`, rủi ro trực tiếp là nó có thể tự phát hành cấu hình gây hồi quy trên tác vụ quan trọng (`protected`), làm tăng chi phí token vượt ngân sách, triển khai bản vá lỗi làm hỏng vận hành (`smoke` trượt), hoặc tự hợp thức hóa bằng chứng lỗi/tự nới ngưỡng để vượt gate — tạo thành vòng phản hồi lệch mục tiêu (reward hacking và suy thoái chất lượng dây chuyền). Trong lab này, quyền đó bị chặn bởi nhiều lớp bảo vệ: (1) CLI `run.py release` bắt buộc cờ `--approve` do con người truyền tường minh và kiểm tra quyết định gate tái lập khớp `results/gate_report.json`; (2) `starter/registry.py::release` chỉ cho qua khi `approve is True`, `tools.lock.verify` xác nhận `PREREG.json` và ứng viên không bị sửa sau khi khóa, biên bản gate là `ACCEPT` (`exit_code == 0`) khớp đủ `lock_hash`/`cand_hash`/`prereg_hash`, kiểm `state_schema`/`trace_schema` tương thích và chạy `smoke` đạt `3/3` trong thư mục tạm trước khi đổi `versions/ACTIVE` nguyên tử; (3) `FROZEN.sha256` khóa cứng toàn bộ harness, evaluator và CLI nên agent không thể tự sửa cơ chế duyệt.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - **So sánh held-out với val:** **CHƯA ĐO** (giảng viên sẽ đánh giá tập held-out sau khi freeze trên cả `v0` và ứng viên `v1` đã khóa để so với kết quả `val`: `v0` 20/40, `v1` 25/40, `REJECT` vì `c = 4 > 2`).
   - **Khai báo dùng AI:**
     - *Công cụ:* Trợ lý AI lập trình tích hợp trong IDE (Gemini).
     - *Mục đích:* Chẩn đoán lỗi `preflight` do xuống dòng CRLF trên Windows (chuyển sang môi trường WSL2 Ubuntu với Python 3.12.16), giải thích yêu cầu hợp đồng các mốc CP0–CP6, gợi ý triển khai mã trong 5 tệp được phép sửa ở `starter/` và rà soát cấu trúc lập luận báo cáo.
     - *Phần đã dùng:* Tham khảo thiết kế và triển khai các hàm trong `starter/analyze.py`, `starter/guard.py`, `starter/propose.py`, `starter/gate.py`, `starter/registry.py`, cùng khung nội dung cho `submission/REPORT.md` và `submission/REFLECTION.md`.
     - *Cách tự kiểm:* Tự chạy toàn bộ quy trình kiểm chứng trên WSL2 (`python run.py preflight`, `python run.py test --include-todo`, `python run.py check CP0` đến `CP6`, `python run.py rollback-drill`, `python run.py submit-check`, `python evaluate.py`), đối chiếu từng con số trong báo cáo với `results/gate_report.json`, kiểm tra lịch sử commit theo đúng thứ tự CP0–CP6 và xác nhận `rule_violations` rỗng.
