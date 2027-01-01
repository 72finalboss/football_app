**Tiếng Việt** · [English](5_train.md)

# Bước 5: huấn luyện

File này do `scripts/ml_process.py` sinh ra từ `reports/ml_algorithm_comparison.json`. Phiên bản mô hình `c8b471d38497`, trên phiên bản đặc trưng `636b7a1455b6`.

## Cách làm

1. **Chọn thiết lập:** huấn luyện mọi thiết lập trên 56,265 trận huấn luyện (2005/06 đến 2013/14), giữ thiết lập có log-loss thấp nhất trên 12,655 trận validation (2014/15 và 2015/16).
2. **Kiểm tra:** dự báo từng mùa từ 2016/17 đến 2025/26 (62,144 trận) bằng mô hình huấn luyện lại trên mọi mùa trước đó.

Dữ liệu được chia theo thời gian, không bao giờ ngẫu nhiên: chia ngẫu nhiên sẽ cho mô hình học từ những trận đá sau các trận dùng để kiểm tra nó. Cách chia, seed,
đặc trưng và thiết lập được ghi trong `scripts/process/protocol.json`; bước này dừng nếu code khác với file đó.

## Các thiết lập đã thử

| Mô hình | Số cột | Log-loss trên validation của từng thiết lập (in đậm: được chọn) | Giây |
|---|---|---|---|
| Hồi quy logistic | 39 | **C=0.01: 1.01383**, C=0.1: 1.01397, C=1: 1.01395 | 34 |
| Logit thứ bậc | 39 | **mle: 1.01394** | 37 |
| Hồi quy Poisson | 39 | alpha=0.0001: 1.01372, **alpha=0.01: 1.01368**, alpha=1: 1.01939 | 30 |
| Naive Bayes | 39 | **default: 1.76317** | 12 |
| k láng giềng gần nhất | 39 | k=100: 1.02873, **k=300: 1.02396**, k=1000: 1.02432 | 40 |
| Rừng ngẫu nhiên | 39 | **min_leaf=25: 1.01491**, min_leaf=100: 1.01578, min_leaf=400: 1.01937 | 296 |
| XGBoost | 39 | depth=2: 1.01350, **depth=3: 1.01332**, depth=5: 1.01471 | 69 |
| Mạng nơ-ron | 39 | alpha=0.0001: 1.02096, alpha=0.01: 1.02038, **alpha=1: 1.01409** | 187 |
| Logistic + λ của ứng dụng | 41 | **C=0.01: 1.01232**, C=0.1: 1.01240, C=1: 1.01240 | 27 |
| XGBoost + λ của ứng dụng | 41 | depth=2: 1.01200, **depth=3: 1.01184**, depth=5: 1.01302 | 78 |

Các mô hình logistic và mạng nơ-ron chọn mức regularization mạnh nhất được thử, còn rừng ngẫu nhiên chọn lá nhỏ nhất, nên giá trị tốt hơn có thể nằm
ngoài lưới. Lưới không được mở rộng về sau: lúc đó đã biết điểm số kiểm tra.

## Bản ghi của lần chạy

| | |
|---|---|
| Bắt đầu | 2026-12-28T15:32:18+00:00 |
| Git commit | `431fefe7e3` |
| Dữ liệu thô | kết quả `7d87f9575acd`, cúp `f5b242b0d9f9` (các ký tự đầu của mã kiểm tra trong `data_manifest.json`) |
| Python và thư viện | Python 3.14.7, numpy 2.5.5, scipy 1.18.1, scikit-learn 1.10.0, xgboost 3.4.1 |
| Máy tính | Windows 11 AMD64, 24 luồng |
| Seed ngẫu nhiên | 20260701 |
| Thời gian | 14 phút cho đặc trưng, 5 phút cho mô hình (mỗi lúc 4 mô hình) |
