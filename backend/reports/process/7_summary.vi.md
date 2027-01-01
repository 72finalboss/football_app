**Tiếng Việt** · [English](7_summary.md)

# Quy trình dữ liệu và ML: tóm tắt

File này do `scripts/ml_process.py` sinh ra; script chạy mọi bước dưới đây theo thứ tự và dừng ở lỗi đầu tiên. Lý do của từng lựa chọn: [`docs/PROCESS.vi.md`](../../../docs/PROCESS.vi.md).

|  | Bước | Kết quả |
|---|---|---|
| 1 | [sources](1_sources.vi.md) | 3,868 file thô từ 7 nguồn khớp với mã kiểm tra đã ghi |
| 2 | [checks](2_checks.vi.md) | Kiểm tra 287,499 dòng bằng 19 quy tắc: 102 lỗi đã biết, lỗi nào cũng có quyết định xử lý, và không có lỗi mới. 132,276 dòng thành 131,064 trận, mọi dòng còn lại đều có lý do bị loại |
| 3 | [eda](3_eda.vi.md) | Số bàn, kết quả, hạng đấu, số cú sút và nhịp ghi bàn, kèm ý nghĩa của từng phát hiện với thiết kế; 14 lần nhảy trong cách đếm cú sút |
| 4 | [features](4_features.vi.md) | 39 đặc trưng, tất cả trong khoảng cho phép; 8 ngày thi đấu tạo lại chỉ từ quá khứ cho kết quả giống hệt |
| 5 | [train](5_train.vi.md) | 10 mô hình: chọn thiết lập trên 12,655 trận, kiểm tra trên 62,144 trận sau đó |
| 6 | [evaluate](6_evaluate.vi.md) | Tốt nhất: Logistic + λ của ứng dụng, log-loss 1.0031, hơn mô hình của ứng dụng 0.0013; nhà cái 0.9892 |

Các báo cáo đã được đối chiếu với nhau: cùng các trận, cùng phiên bản đặc trưng `636b7a1455b6`, cùng file thô.
Các mô hình được huấn luyện ngày 2026-12-28 từ git commit `431fefe7e3`; [bước 5](5_train.vi.md) có bản ghi đầy đủ của lần chạy.
