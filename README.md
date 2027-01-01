[![Tiếng Việt (đang xem)](https://img.shields.io/badge/Ti%E1%BA%BFng_Vi%E1%BB%87t-137A4B?style=for-the-badge)](README.md)
[![English](https://img.shields.io/badge/English-9CA3AF?style=for-the-badge)](README.en.md)

# Dự đoán xác suất thắng/tỷ số bóng đá có calibration

Đồ án môn NT120 · Nhóm 13

| Thành viên | MSSV |
|---|---|
| Đỗ Tuấn Anh | 25520045 |
| Nguyễn Lê Quốc Đạt | 24520279 |

**Tóm tắt.** Hệ thống dự báo xác suất thắng/hòa/thua và tỷ số của một trận bóng đá, trước trận và cập nhật liên tục trong trận.
Mô hình tiền trận học từ 131,064 trận của 18 hạng đấu châu Âu (2005–2026), chia dữ liệu theo thời gian và kiểm tra trên 62,144 trận.
Mô hình tốt nhất đạt log-loss 1.0031, đi được 84% quãng đường từ mốc đoán theo tỷ lệ trung bình (1.0760) tới tỷ lệ cược đóng cửa
của nhà cái (0.9892), và xác suất bám sát thực tế. Kết quả chạy trên web và Android với dữ liệu trực tiếp của ESPN.

**Mục lục:** [Bài toán](#1-bài-toán) · [Dữ liệu](#2-nguồn-dữ-liệu) · [EDA](#3-khám-phá-dữ-liệu-eda) · [Tiền xử lý](#4-tiền-xử-lý) ·
[Đặc trưng](#5-đặc-trưng) · [Mô hình](#6-mô-hình-và-cách-đánh-giá) · [Kết quả](#7-kết-quả) · [Hạn chế](#8-hạn-chế) ·
[Kiến trúc](#9-kiến-trúc-hệ-thống) · [Cài đặt](#10-cài-đặt-và-chạy) · [Tài liệu](#11-tài-liệu-chi-tiết)

## 1. Bài toán

| | Trước trận | Trong trận |
|---|---|---|
| Đầu vào | 39 đặc trưng biết được trước giờ bóng lăn | Dự báo tiền trận, tỷ số, đồng hồ, thẻ đỏ, cú sút |
| Đầu ra | Xác suất chủ nhà thắng / hòa / khách thắng; số bàn kỳ vọng của mỗi đội | Các xác suất đó và ma trận tỷ số chung cuộc 11 × 11 |
| Loại bài toán | Phân loại xác suất 3 lớp và hồi quy số đếm | Cập nhật tốc độ ghi bàn theo thời gian |

Người dùng là chuyên viên phân tích trận đấu và bình luận viên. Họ cần **xác suất đáng tin (calibration)**: khi hệ thống nói 60%, sự việc
phải xảy ra khoảng 60% số lần. Vì vậy chỉ số chính là log-loss, không phải tỷ lệ đoán đúng.

## 2. Nguồn dữ liệu

| Nguồn | Nội dung | Quy mô | Dùng để |
|---|---|---|---|
| [football-data.co.uk](https://www.football-data.co.uk/data.php) | CSV từng mùa: ngày, hai đội, tỷ số (`FTHG`, `FTAG`), cú sút (`HS`, `AS`), sút trúng đích (`HST`, `AST`), tỷ lệ cược | 533 file, 55 MB, từ 1997; thêm 29 file mùa 2026/27 để thử trên trận mới | Huấn luyện mô hình tiền trận. Cược chỉ để đối chiếu |
| [StatsBomb Open Data](https://github.com/hudl/open-data) | JSON từng sự kiện: vị trí và phút của cú sút, bàn thắng, thẻ, thay người | 2,357 file, 6.9 GB; 2,291 trận | Huấn luyện và kiểm tra mô hình trong trận, mô hình xG |
| ESPN scoreboard | Tỷ số, phút ghi bàn, thẻ đỏ, thời gian bù giờ; dữ liệu trực tiếp | 740 file; 15,256 trận dùng được | Nhịp ghi bàn, bù giờ, phát lại để kiểm định, chạy trực tiếp |
| [martj42/international_results](https://github.com/martj42/international_results) | Kết quả các trận đội tuyển quốc gia | 50,093 trận | Sức mạnh đội tuyển quốc gia |
| [openfootball](https://github.com/openfootball) | Phút ghi bàn của các giải; kết quả cúp châu Âu | 207 file | Phút ghi bàn; so sức mạnh giữa các giải |

- **Không mô hình nào học từ dữ liệu cá cược.** Tỷ lệ cược không có trong đặc trưng, huấn luyện, chọn siêu tham số hay ứng dụng. File của
  football-data.co.uk có sẵn các cột này; nhóm chỉ đọc chúng khi kiểm tra dữ liệu và làm mốc đối chiếu lúc đánh giá ([mục 7](#7-kết-quả)).
- **Tập tiền trận:** 18 hạng đấu của 11 nước (Anh 3 hạng; Đức, Ý, Tây Ban Nha, Pháp, Scotland mỗi nước 2; Hà Lan, Bỉ, Bồ Đào Nha,
  Thổ Nhĩ Kỳ, Hy Lạp mỗi nước 1), 21 mùa từ 2005/06 đến 2025/26. Mỗi dòng là một trận, nhãn là kết quả sau 90 phút.
- **Phân phối nhãn:** chủ nhà thắng 44.6%, hòa 26.7%, khách thắng 28.7%; trung bình 2.63 bàn mỗi trận.
- **Phiên bản:** cả 3,868 file thô có mã SHA-256 trong [`data_manifest.sha256`](backend/data_manifest.sha256). Quy trình dừng nếu một file thay đổi.
- **Điều khoản:** dữ liệu thô không nằm trong repo, trừ 5 trận StatsBomb đã chuyển đổi cho ứng dụng và một file kiểm thử. Điều khoản của
  từng nguồn: [báo cáo bước 1](backend/reports/process/1_sources.vi.md).

## 3. Khám phá dữ liệu (EDA)

Các số dùng để xét thiết kế được tính trên 56,265 trận huấn luyện. EDA được làm sau phiên bản mô hình đầu tiên, nên nó **kiểm tra lại**
thiết kế chứ không phải nguồn gốc của thiết kế.

| Phát hiện | Số liệu | Hệ quả |
|---|---|---|
| Số bàn gần với phân phối Poisson | Phương sai chỉ cao hơn trung bình 4% (đội nhà) và 7% (đội khách) | Dùng mô hình Poisson cho số bàn |
| Lợi thế sân nhà giảm dần | Chủ nhà thắng 45.6% (huấn luyện) → 43.7% (kiểm tra), thấp nhất 41.0% ở mùa COVID 2020/21 | Chia theo thời gian, huấn luyện lại trước mỗi mùa |
| Số cú sút bị thiếu theo giải và theo thời kỳ, không ngẫu nhiên | 10/18 hạng đấu gần như không có trước 2017/18; thiếu 47–48% ở tập huấn luyện, 5% ở tập kiểm tra | Điền giá trị **và** thêm cột đánh dấu |
| Số cú sút nhảy đột ngột giữa hai mùa | 14/479 lần đổi từ 20% trở lên (thường chỉ 3–4%), 12 lần trong đó số bàn đổi dưới 10% | Có thể nguồn đổi cách đếm; đã thử chuẩn hóa theo giải, không tốt hơn |
| Tỷ lệ hòa khác nhau giữa các giải | Từ 23.0% (Hà Lan) đến 31.8% (hạng hai Pháp); Cramér's V = 0.05 | Tỷ lệ hòa mùa trước của giải là một đặc trưng |
| Chênh lệch Elo tách rõ thắng và thua, không tách được hòa | Chủ nhà thắng 22% ở nhóm Elo thấp nhất, 74% ở nhóm cao nhất; với hòa, mọi đặc trưng có \|r\| ≤ 0.06 | Đánh giá bằng xác suất, không bằng một đáp án duy nhất |
| Một số đặc trưng gần trùng nhau | 6 cặp có \|r\| > 0.8 | Dùng L2; bỏ bớt cột không đổi kết quả |

**Kết quả theo mùa:** lợi thế sân nhà giảm dần.

![Tỷ lệ chủ nhà thắng, hòa, khách thắng theo mùa](backend/reports/process/img/3_seasons_vi.png)

**Tỷ lệ giá trị thiếu theo đặc trưng** (tập huấn luyện, validation và kiểm tra):

![Tỷ lệ giá trị thiếu theo đặc trưng](backend/reports/process/img/4_missing_vi.png)

Đủ biểu đồ (histogram, ma trận tương quan, nhịp ghi bàn, bù giờ): [bước 3](backend/reports/process/3_eda.vi.md) và [bước 4](backend/reports/process/4_features.vi.md).

## 4. Tiền xử lý

1. **Kiểm tra:** 19 quy tắc trên 287,499 dòng kết quả và 2,291 trận StatsBomb (tỷ số vô lý, trận trùng, sai mùa, sai tên đội...). Có 102 lỗi,
   mỗi lỗi được ghi cách xử lý trong [`known_issues.json`](backend/scripts/process/known_issues.json). Gặp lỗi mới, quy trình dừng.
2. **Sửa:** 16 trận có số sút trúng đích lớn hơn số cú sút: giữ trận, coi số sút trúng đích là thiếu. Tên đội được thống nhất giữa các nguồn;
   đội của StatsBomb được ghép theo mã.
3. **Lọc:** mọi dòng bị loại đều có lý do.

   | 132,276 dòng thô | Loại |
   |---|---|
   | Dòng trống | 107 |
   | Không có tỷ số | 3 |
   | Một đội chưa đủ 5 trận trước đó để tính phong độ | 1,013 |
   | Một đội không có trận nào trong 8 năm mà mô hình bàn thắng nhìn lại | 89 |
   | **Còn lại để huấn luyện và kiểm tra** | **131,064** |

4. **Giá trị thiếu:** điền bằng trung vị và thêm 10 cột "bị thiếu" (0/1), để mô hình phân biệt số điền vào với số thật.
5. **Chuẩn hóa** (trừ trung bình, chia độ lệch chuẩn) cho mô hình tuyến tính, k-NN và mạng nơ-ron.
6. **Chống rò rỉ:** trung vị, trung bình và độ lệch chuẩn chỉ tính từ phần huấn luyện. Đặc trưng chỉ dùng các ngày trước trận đấu. Để kiểm
   chứng, nhóm xóa toàn bộ tương lai của 8 ngày thi đấu (760 trận) rồi tính lại: 39 đặc trưng giống hệt.

**Các bước này có cần không?** Đổi từng bước rồi huấn luyện lại hồi quy logistic (log-loss kiểm tra, dương là kém đi):

| Thay đổi | Log-loss |
|---|---|
| Bỏ 8 đặc trưng cú sút | +0.0033 ± 0.0003 |
| Chỉ học từ trận đủ dữ liệu | +0.0004 ± 0.0002 |
| Bỏ cột đánh dấu thiếu | +0.0003 ± 0.0001 |
| Điền trung bình thay trung vị; không chuẩn hóa; thêm cột hạng đấu; chuẩn hóa cú sút theo giải | Không khác biệt rõ |

## 5. Đặc trưng

39 đặc trưng: 17 cho mỗi đội và 5 chung cho trận đấu. Tỷ lệ cược **không bao giờ** là đầu vào.

| Nhóm | Số cột | Nội dung |
|---|---|---|
| Phong độ | 12 | Bàn thắng, bàn thua, điểm trung bình trong 5 và 20 trận gần nhất |
| Cú sút | 8 | Cú sút và sút trúng đích, của đội và của đối thủ, trong 20 trận gần nhất |
| Sân nhà / sân khách | 6 | Bàn thắng, bàn thua, điểm trong 10 trận gần nhất trên cùng loại sân |
| Lịch đấu | 8 | Số ngày nghỉ, số trận trong mùa, số trận có trong dữ liệu, thăng hoặc xuống hạng |
| Sức mạnh | 2 | Chênh lệch Elo và mức Elo trung bình của hai đội |
| Giải đấu | 3 | Bàn đội nhà, bàn đội khách, tỷ lệ hòa của giải ở mùa trước |

## 6. Mô hình và cách đánh giá

**Mô hình tiền trận của ứng dụng ("prior ứng dụng").** Trộn ba ước lượng log số bàn kỳ vọng $\lambda$ của mỗi đội: Elo (trọng số 0.6), hồi quy Poisson
trên cú sút (0.3) và trên bàn thắng (0.1); khi không có số cú sút thì chỉ còn Elo (0.6) và bàn thắng (0.4). Trận càng cũ càng ít ảnh hưởng (chu kỳ bán rã 90 ngày với cú sút, 270 ngày với
bàn thắng). Sau đó hiệu chỉnh theo phong độ và thăng hạng. Phân phối Dixon–Coles ($\rho = -0.0498$) đổi $\lambda$ thành xác suất từng tỷ số.

**Các mô hình so sánh**, cùng 39 đặc trưng: logistic đa lớp, ordered logit, hồi quy Poisson, Naive Bayes, k-NN, random forest, XGBoost, mạng nơ-ron
(64–32). Hai mô hình **xếp chồng** (logistic và XGBoost) nhận thêm $\log\lambda$ của prior ứng dụng.

**Chia dữ liệu theo thời gian**, không ngẫu nhiên, để mô hình không học từ những trận diễn ra sau trận cần dự đoán:

| Tập | Mùa | Số trận | Dùng để |
|---|---|---|---|
| Huấn luyện | 2005/06 – 2013/14 | 56,265 | Học |
| Validation | 2014/15 – 2015/16 | 12,655 | Chọn siêu tham số theo log-loss |
| Kiểm tra | 2016/17 – 2025/26 | 62,144 | Đánh giá; trước mỗi mùa huấn luyện lại trên mọi mùa trước đó |

**Chỉ số:** log-loss là chính; Brier, sai số hiệu chuẩn (ECE) và accuracy là phụ. Hai mốc so sánh: luôn đoán theo tỷ lệ trung bình, và tỷ lệ cược đóng cửa.

**Mô hình trong trận.** Số bàn còn lại của mỗi đội theo Poisson, với tốc độ = $\lambda$ tiền trận × phần thời gian còn lại × ảnh hưởng của thẻ đỏ ×
ảnh hưởng của tỷ số × cập nhật Bayes từ xG trong trận. Dixon–Coles và tỷ số hiện tại cho ra ma trận tỷ số 11 × 11; từ đó có mọi xác suất khác.
Ma trận được hiệu chuẩn bằng temperature scaling theo từng giai đoạn của trận (nhiệt độ 0.97–0.99, gần 1 nên chỉ chỉnh rất ít).
Tham số được ước lượng bằng hợp lý cực đại trên tỷ số chung cuộc của 1,730 trận StatsBomb, kiểm định chéo 5 phần chia theo trận.

## 7. Kết quả

### Trước trận (62,144 trận, 2016/17 – 2025/26)

| Mô hình | Log-loss | Brier | Accuracy | ECE |
|---|---|---|---|---|
| *Tỷ lệ cược đóng cửa (62,091 trận có cược)* | *0.9892* | *0.5905* | *51.3%* | *0.0098* |
| **Logistic + prior ứng dụng** | **1.0031** | **0.5999** | **50.2%** | **0.0072** |
| XGBoost + prior ứng dụng | 1.0040 | 0.6005 | 50.2% | 0.0054 |
| Prior ứng dụng (đang chạy trong app) | 1.0044 | 0.6007 | 50.2% | 0.0120 |
| Hồi quy Poisson | 1.0048 | 0.6010 | 50.2% | 0.0079 |
| Ordered logit | 1.0048 | 0.6010 | 50.1% | 0.0067 |
| Logistic đa lớp | 1.0050 | 0.6011 | 50.1% | 0.0086 |
| Mạng nơ-ron | 1.0054 | 0.6015 | 50.0% | 0.0053 |
| XGBoost | 1.0059 | 0.6018 | 50.0% | 0.0069 |
| Random forest | 1.0068 | 0.6024 | 49.9% | 0.0092 |
| k-NN | 1.0140 | 0.6071 | 49.4% | 0.0182 |
| *Tỷ lệ trung bình* | *1.0760* | *0.6510* | *43.7%* | *0.0181* |
| Naive Bayes | 1.9287 | 0.7802 | 46.8% | 0.2049 |

**Chênh lệch log-loss so với mô hình tốt nhất** (khoảng tin cậy 95%, càng về bên phải càng kém; "Mô hình của ứng dụng" trong biểu đồ là prior ứng dụng):

![Chênh lệch log-loss so với mô hình tốt nhất](backend/reports/process/img/6_models_vi.png)

**Calibration:** xác suất dự báo (trục ngang) so với tần suất thật (trục dọc); đường chéo là hoàn hảo.

![Xác suất dự báo so với tần suất thật](backend/reports/process/img/6_calibration_vi.png)

- **Calibration tốt:** độ dốc hiệu chuẩn của mô hình tốt nhất là 0.98 / 1.05 / 0.99 cho thắng / hòa / thua (hoàn hảo là 1).
- **Mô hình đơn giản thắng:** kết quả bóng đá rất nhiễu, nên các mô hình tuyến tính tốt ngang hoặc hơn cây và mạng nơ-ron. Naive Bayes đoán đúng 46.8%
  nhưng quá tự tin, nên log-loss tệ hơn cả mốc trung bình.
- **Vì sao app không dùng mô hình tốt nhất:** nó chỉ hơn prior ứng dụng 0.0013 ± 0.0003 và chỉ phủ 18 hạng đấu. Prior ứng dụng phủ 29 hạng đấu, cúp
  châu Âu và đội tuyển quốc gia.
- **Trận mới, sau khi dữ liệu kết thúc** (4,307 trận của 29 giải, 03/07 – 11/12/2026): prior ứng dụng đạt 1.0093; tỷ lệ trung bình 1.074; nhà cái 0.990.

### Trong trận

Phát lại 15,256 trận ESPN (8/2024 – 6/2026), chỉ dùng tỷ số, đồng hồ và thẻ đỏ. Mốc so sánh là cùng mô hình nhưng xuất phát từ trung bình giải:

| Phút | 0' | 30' | 60' | 75' | 90' |
|---|---|---|---|---|---|
| Log-loss | 0.9996 | 0.9020 | 0.7029 | 0.5470 | 0.2990 |
| So với mốc (âm là tốt hơn) | −0.0692 | −0.0449 | −0.0197 | −0.0102 | −0.0029 |

- **Tỷ số chính xác** (138 trận StatsBomb để riêng): tỷ số đúng nằm trong 3 dự báo đầu ở 47.8% số trận lúc 0', 63.0% lúc 45' và 91.3% lúc 75'.
  Log-loss thắng/hòa/thua trung bình từ 0' đến 75' là 0.853, ECE 3.4%. Tập này đã được chấm lại qua nhiều phiên bản, nên chỉ để tham khảo.
- **Dữ liệu ESPN là đủ:** trên cùng 138 trận, dùng đầu vào kiểu ESPN không kém dữ liệu StatsBomb đầy đủ (chênh 0.0006 ± 0.0017).
- **Mô hình xG** (logistic trên vị trí cú sút): ROC-AUC 0.742 trên 3,304 cú sút không dùng để huấn luyện.

### Sản phẩm

- Theo dõi trực tiếp 32 giải đấu, cập nhật mỗi 20 giây; ma trận tỷ số, biểu đồ xác suất theo thời gian, phát lại trận đã đấu.
- Mô phỏng tình huống "What-If" (bàn thắng, thẻ đỏ) bằng câu tiếng Việt hoặc tiếng Anh; trận tự tạo; màn hình đồ họa cho bình luận viên.
- Trang `/scorecard` ghi dự báo **trước** khi có kết quả rồi tự chấm điểm: đây là phép thử sạch nhất của hệ thống.
- Web (PWA) và Android: [tải file APK](https://github.com/72finalboss/football_app/releases/download/android-latest/football-live-prob.apk). Bản iOS được build trên GitHub Actions.

## 8. Hạn chế

- **Chưa vượt được nhà cái** (kém 0.014 log-loss): mô hình chưa có đội hình ra sân và tin chấn thương.
- **Hầu như không bao giờ chọn hòa** là kết quả khả dĩ nhất (recall 0.3%), dù xác suất hòa đúng về trung bình. 10% số trận có xác suất hòa cao
  nhất kết thúc hòa 31.5% số lần, gấp 1.2 lần bình thường.
- **Tập kiểm tra đã được xem nhiều lần** trong lúc phát triển. Bằng chứng sạch hơn là các trận mới và trang `/scorecard`.
- **Gợi ý thay người** chỉ là ước lượng, chưa được kiểm chứng trên kết quả thật.

Đầy đủ các quyết định và giới hạn đã biết: [`docs/PROCESS.vi.md`](docs/PROCESS.vi.md).

## 9. Kiến trúc hệ thống

```mermaid
flowchart TB
    RAW["Dữ liệu thô<br/>football-data · StatsBomb · ESPN"] --> PIPE["Quy trình ML (Python)<br/>kiểm tra · EDA · huấn luyện · đánh giá"]
    PIPE --> PARAMS["calibrated_params.json"]
    PARAMS --> API["Backend FastAPI<br/>mô hình tiền trận + trong trận"]
    ESPN["ESPN trực tiếp"] --> API
    API <--> DB[("SQLite / Postgres<br/>nhật ký dự báo")]
    API -- "REST + WebSocket" --> WEB["Next.js<br/>Web · PWA · Android · iOS"]
    PARAMS --> WEB
```

| Tầng | Công nghệ | Thư mục |
|---|---|---|
| Quy trình ML | NumPy, SciPy, scikit-learn, XGBoost, Matplotlib | [`backend/scripts/`](backend/scripts), kết quả ở [`backend/reports/`](backend/reports) |
| Mô hình và API | Python, FastAPI, SQLAlchemy, Redis (tùy chọn) | [`backend/app/`](backend/app) |
| Giao diện | Next.js 15, React 19, TypeScript, Tailwind CSS, Capacitor | [`frontend/`](frontend) |
| Triển khai | Docker, Render, GitHub Actions | [`docker-compose.yml`](docker-compose.yml), [`render.yaml`](render.yaml) |

Trình duyệt có bản sao của mô hình trong trận để chạy What-If và trận tự tạo ngay trên thiết bị; kiểm thử tự động bảo đảm hai bản cho cùng kết quả.

## 10. Cài đặt và chạy

**Cách 1: Docker**

```bash
git clone https://github.com/72finalboss/football_app.git
cd football_app
docker compose up --build -d
```

Nếu Docker báo tên `liveprob-...` hoặc cổng 3000, 8000, 6379 đang được dùng thì một bản tải trước đó vẫn đang chạy: chạy `docker compose down`
trong thư mục của bản đó rồi thử lại (lệnh này xóa cả các trận đã lưu trong bản đó).

**Cách 2: chạy trực tiếp** (Python 3.12, Node.js 22), mỗi phần trong một cửa sổ lệnh. Trên Windows, dùng Command Prompt (`cmd`): PowerShell
mặc định chặn `activate` và `npm`, trừ khi đã chạy `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

```bash
# Backend
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

```bash
# Giao diện
cd frontend
npm install
npm run dev
```

Mở `http://localhost:3000` (ứng dụng) và `http://localhost:8000/docs` (tài liệu API). Không cần khóa API. Nếu mạng chặn ESPN, vẫn xem được các trận phát lại.

**Chạy lại quy trình ML** (trong `backend/`, đã bật môi trường ảo):

```bash
pip install -r requirements-research.txt
python scripts/ml_process.py         # 7 bước: nguồn, kiểm tra, EDA, đặc trưng, huấn luyện, đánh giá, tóm tắt
python scripts/fit_and_backtest.py   # ước lượng lại mô hình của ứng dụng (khoảng 35 phút khi đã có dữ liệu)
```

Cần khoảng 7 GB dữ liệu thô không có trong repo. `fit_and_backtest.py` tải phần lớn dữ liệu còn thiếu, và **ghi đè** tham số của ứng dụng
(`calibrated_params.json`). `ml_process.py` dừng ở bước 1 nếu có file thiếu hoặc khác bản đã ghi; cách xử lý ở [`docs/PROCESS.vi.md`](docs/PROCESS.vi.md).
Không có dữ liệu thô vẫn đọc được mọi báo cáo và chạy được kiểm thử.

**Kiểm thử:** trong `backend/`, `pip install -r requirements-research.txt` (một lần) rồi `pytest`; trong `frontend/`, `npm run lint` và `npm test`.

## 11. Tài liệu chi tiết

| Tài liệu | Nội dung |
|---|---|
| [`docs/PROCESS.vi.md`](docs/PROCESS.vi.md) | Quy trình dữ liệu và ML từng bước, các quyết định và lý do |
| [Tóm tắt lần chạy cuối](backend/reports/process/7_summary.vi.md) | Kết quả 7 bước, dẫn tới từng báo cáo |
| [Notebook tiếng Việt](backend/notebooks/prematch_process_vi.ipynb) | Toàn bộ quy trình tiền trận kèm biểu đồ |
| [`docs/LIVE_MODEL.vi.md`](docs/LIVE_MODEL.vi.md) | Chi tiết mô hình của ứng dụng, độ chính xác theo phút và theo nguồn dữ liệu |
| [`docs/OPERATIONS.vi.md`](docs/OPERATIONS.vi.md) | Triển khai lên Render, build Android/iOS, nguồn dữ liệu trực tiếp |

Dữ liệu sự kiện: Hudl StatsBomb Open Data. Kết quả và tỷ lệ cược: football-data.co.uk. Dữ liệu mở (CC0): martj42/international_results, openfootball.
