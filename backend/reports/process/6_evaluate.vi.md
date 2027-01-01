**Tiếng Việt** · [English](6_evaluate.md)

# Bước 6: đánh giá

File này do `scripts/ml_process.py` sinh ra. 62,144 trận kiểm tra, 2016/17 đến 2025/26; mọi mô hình được huấn luyện lại trước mỗi mùa, chỉ trên các mùa trước đó.
Phiên bản đặc trưng `636b7a1455b6`, phiên bản mô hình `c8b471d38497`: đã kiểm tra rằng đặc trưng, dự báo và báo cáo đều từ cùng một phiên bản.

> Các thiết lập được chọn trên 2014/15 và 2015/16. Nhưng các mùa kiểm tra này đã được xem nhiều lần trong lúc làm dự án, và
> các phép thử dưới đây được làm sau thiết kế. Hãy đọc chúng như một phần mô tả, không phải lần đầu và duy nhất nhìn vào dữ liệu chưa thấy. Mục cuối
> có các trận đá sau khi dữ liệu kết thúc.

± là một sai số chuẩn, coi các trận cùng ngày là phụ thuộc nhau. Cải thiện nghĩa là log-loss thấp hơn.

"Mô hình của ứng dụng" là mô hình tiền trận đang chạy trong app; README gọi nó là "prior ứng dụng". "λ của ứng dụng" là số bàn kỳ vọng mà nó tính ra.

## Các mô hình

![Các mô hình](img/6_models_vi.png)

| Mô hình | Log-loss | Brier | RPS | Accuracy | Macro F1 | Sai số hiệu chuẩn | Kém mô hình tốt nhất (âm: hơn) |
|---|---|---|---|---|---|---|---|
| Tỷ lệ cược đóng cửa | 0.9892 | 0.5905 | 0.1998 | 51.3% | 0.385 | 0.0098 | -0.01418 ± 0.00061 |
| Logistic + λ của ứng dụng | 1.0031 | 0.5999 | 0.2041 | 50.2% | 0.371 | 0.0072 |  |
| XGBoost + λ của ứng dụng | 1.0040 | 0.6005 | 0.2044 | 50.2% | 0.370 | 0.0054 | +0.00088 ± 0.00029 |
| Mô hình của ứng dụng | 1.0044 | 0.6007 | 0.2044 | 50.2% | 0.369 | 0.0120 | +0.00132 ± 0.00029 |
| Hồi quy Poisson | 1.0048 | 0.6010 | 0.2046 | 50.2% | 0.369 | 0.0079 | +0.00165 ± 0.00025 |
| Logit thứ bậc | 1.0048 | 0.6010 | 0.2046 | 50.1% | 0.369 | 0.0067 | +0.00170 ± 0.00029 |
| Hồi quy logistic | 1.0050 | 0.6011 | 0.2046 | 50.1% | 0.370 | 0.0086 | +0.00186 ± 0.00019 |
| Mạng nơ-ron | 1.0054 | 0.6015 | 0.2049 | 50.0% | 0.366 | 0.0053 | +0.00227 ± 0.00037 |
| XGBoost | 1.0059 | 0.6018 | 0.2050 | 50.0% | 0.365 | 0.0069 | +0.00284 ± 0.00037 |
| Rừng ngẫu nhiên | 1.0068 | 0.6024 | 0.2053 | 49.9% | 0.364 | 0.0092 | +0.00371 ± 0.00043 |
| Logistic chỉ với chênh lệch Elo | 1.0105 | 0.6048 | 0.2063 | 49.7% | 0.360 | 0.0148 | +0.00737 ± 0.00049 |
| k láng giềng gần nhất | 1.0140 | 0.6071 | 0.2074 | 49.4% | 0.356 | 0.0182 | +0.01085 ± 0.00068 |
| Luôn đoán tỷ lệ nền | 1.0760 | 0.6510 | 0.2285 | 43.7% | 0.203 | 0.0181 | +0.07286 ± 0.00152 |
| Naive Bayes | 1.9287 | 0.7802 | 0.2796 | 46.8% | 0.418 | 0.2049 | +0.92557 ± 0.01081 |

- Mô hình huấn luyện tốt nhất hơn mô hình của ứng dụng +0.00132 ± 0.00029: khác biệt thật (z 4.5), nhưng nhỏ.
- Tỷ lệ cược đóng cửa của nhà cái tốt hơn mọi mô hình ở đây ít nhất 0.0142. Nó được chấm trên 62,091 trận
  có tỷ lệ cược và không bao giờ là đặc trưng.
- Naive Bayes kém hơn cả việc đoán theo tỷ lệ nền: giả định các đặc trưng độc lập với nhau khác xa thực tế ở đây.

## Calibration: xác suất có đáng tin không?

![Calibration](img/6_calibration_vi.png)

| Nguồn dự báo | Độ dốc chủ thắng / hòa / khách thắng | Sai số hiệu chuẩn | Brier mất do hiệu chuẩn sai | Brier được nhờ phân biệt các trận |
|---|---|---|---|---|
| Logistic + λ của ứng dụng | 0.98 / 1.05 / 0.99 | 0.0072 | 0.00023 | 0.04828 |
| Mô hình của ứng dụng | 1.10 / 1.20 / 1.13 | 0.0120 | 0.00062 | 0.04811 |
| Tỷ lệ cược đóng cửa | 1.09 / 1.16 / 1.10 | 0.0098 | 0.00044 | 0.05769 |

Độ dốc bằng 1 là hoàn hảo, dưới 1 là quá tự tin, trên 1 là quá dè dặt. Ứng dụng kỳ vọng 1.48 bàn đội nhà và 1.18 bàn đội khách mỗi trận;
thực tế là 1.48 và 1.18.

## Lấy kết quả khả dĩ nhất làm dự đoán

| Thực tế (hàng), dự đoán (cột) | Chủ thắng | Hòa | Khách thắng |
|---|---|---|---|
| Chủ thắng | 22,221 | 57 | 4,883 |
| Hòa | 11,434 | 48 | 4,872 |
| Khách thắng | 9,668 | 48 | 8,913 |

| Kết quả | Precision | Recall | Tỷ lệ báo nhầm | F1 | F2 |
|---|---|---|---|---|---|
| Chủ thắng | 0.513 | 0.818 | 0.603 | 0.630 | 0.731 |
| Hòa | 0.314 | 0.003 | 0.002 | 0.006 | 0.004 |
| Khách thắng | 0.477 | 0.478 | 0.224 | 0.478 | 0.478 |

Hòa hầu như không bao giờ là kết quả khả dĩ nhất: xác suất hòa dự báo chỉ nằm trong khoảng 5% đến 38%. Vì vậy accuracy và F1 nói được ít về kết quả hòa, và
dự án được đánh giá bằng xác suất. Nếu dùng làm cảnh báo, 10% số trận có xác suất hòa cao nhất kết thúc hòa 31.5% số lần,
gấp 1.20 lần trung bình. Ngưỡng có F2 tốt nhất trên validation (0.1475) đánh dấu tới 97% số trận: F2 thưởng recall nhiều đến mức
không dùng được để chọn cảnh báo ở đây.

Theo hạng đấu, tỷ lệ hòa dự báo và thực tế lệch nhau quá mức ngẫu nhiên (|z| > 1.96) ở 4 trong 18 hạng: League One (dự báo 27.9%, thực tế 25.8%), Serie A (dự báo 23.2%, thực tế 25.5%), Serie B (dự báo 29.4%, thực tế 32.5%), La Liga (dự báo 24.5%, thực tế 26.2%).
Nếu chỉ do ngẫu nhiên thì khoảng một hạng.

## Từng bước tiền xử lý có đáng giữ không?

![Các bước tiền xử lý](img/6_ablation_vi.png)

Mỗi lần đổi một điều trong hồi quy logistic trên 39 đặc trưng.

| Thay đổi | Cải thiện trên validation | z | Cải thiện trên tập kiểm tra | z |
|---|---|---|---|---|
| Bỏ 8 đặc trưng cú sút | +0.00003 ± 0.00050 | +0.1 | -0.00332 ± 0.00029 | -11.5 |
| Chỉ học từ trận đủ dữ liệu | -0.00180 ± 0.00049 | -3.6 | -0.00042 ± 0.00020 | -2.1 |
| Bỏ cờ báo thiếu | -0.00027 ± 0.00019 | -1.4 | -0.00034 ± 0.00010 | -3.5 |
| Thêm hạng đấu (18 cột 0/1) | -0.00011 ± 0.00045 | -0.2 | -0.00017 ± 0.00019 | -0.9 |
| Chia cú sút cho trung bình của giải | +0.00036 ± 0.00018 | +2.0 | -0.00005 ± 0.00008 | -0.6 |
| Bỏ 1 cột trong mỗi cặp \|r\| > 0.8 | +0.00015 ± 0.00010 | +1.5 | -0.00003 ± 0.00005 | -0.7 |
| Điền trung bình thay vì trung vị | -0.00000 ± 0.00001 | -0.6 | +0.00000 ± 0.00000 | +1.1 |
| Giữ 6 dòng cú sút vô lý | +0.00000 ± 0.00000 | +0.0 | -0.00000 ± 0.00000 | -1.9 |
| Điền trung vị theo hạng đấu | +0.00009 ± 0.00013 | +0.7 | +0.00004 ± 0.00003 | +1.4 |
| Không chuẩn hóa | -0.00010 ± 0.00025 | -0.4 | +0.00014 ± 0.00008 | +1.7 |

- Các thay đổi làm kém đi rõ ràng trên validation hoặc tập kiểm tra (|z| > 2.81, ngưỡng đã tính đến việc so sánh 10 lần): bỏ 8 đặc trưng cú sút; chỉ học từ trận đủ dữ liệu; bỏ cờ báo thiếu.
- Các thay đổi có ích rõ ràng trên một trong hai: không có, nên mọi lựa chọn được giữ nguyên.
- Các thay đổi trông tốt hơn theo ngưỡng thông thường cho một lần so sánh (z > 1.96) nhưng không theo ngưỡng này: chia cú sút cho trung bình của giải (z +2.0 trên validation, -0.6 trên tập kiểm tra).
  Ngưỡng chặt hơn được đặt ngày 2026-12-28, sau khi đã biết các kết quả này. Theo ngưỡng nào cũng không có thay đổi nào có ích trên cả hai.
- Các lần nhảy số cú sút tìm thấy ở bước 3 không ảnh hưởng: chia cho trung bình của giải làm log-loss kiểm tra đổi -0.00005.
- Các số sút trúng đích vô lý làm thay đổi đặc trưng của 218 trận và không làm đổi điểm số nào.

## Kết quả chính có phụ thuộc vào các lựa chọn khác không?

Mức cải thiện của mô hình tốt nhất so với mô hình của ứng dụng:

| Biến thể | Số trận được chấm | Cải thiện | z |
|---|---|---|---|
| Như đã báo cáo | 62,144 | +0.00132 ± 0.00029 | +4.5 |
| Không chấm các trận bị xử thắng thua | 62,091 | +0.00128 ± 0.00029 | +4.4 |
| Không chấm và không huấn luyện trên các trận bị xử thắng thua | 62,091 | +0.00128 ± 0.00029 | +4.4 |
| Bỏ 2010/11 đến 2015/16, các mùa đã dùng để chọn thiết lập của ứng dụng | 62,144 | +0.00076 ± 0.00033 | +2.3 |
| Thêm hạng đấu (18 cột 0/1) | 62,144 | +0.00115 ± 0.00033 | +3.5 |

- 53 trận kiểm tra không có tỷ lệ cược nào; gần như tất cả là kết quả do ban tổ chức xử, không phải do thi đấu. Chúng được tìm ra nhờ thiếu
  tỷ lệ cược, cách này chỉ dùng được từ 2016/17 trở đi.
- Thiết lập của chính ứng dụng được chọn trên 2010/11 đến 2015/16, cũng là các mùa mô hình tốt nhất dùng để huấn luyện. Bỏ các mùa đó thì mức cải thiện
  nhỏ hơn, một phần vì khi đó mô hình học từ ít trận hơn.
- Mạng nơ-ron với 3 seed ngẫu nhiên: log-loss 1.00539 đến 1.00581. Seed không làm đổi thứ hạng của nó.

## Các trận đá sau khi dữ liệu kết thúc

`predict_new_matches.py` chấm các mô hình đã hoàn thành trên 2,424 trận của cùng các hạng đấu, 2026-07-03 đến 2026-12-11. Không thiết lập nào được chọn trên
các trận này, dù chúng được chấm lại sau mỗi phiên bản mới của mô hình của ứng dụng. Mô hình tốt nhất lại hơn mô hình của ứng dụng, +0.00169 ± 0.00134 (0.9964 so với 0.9981). Cùng chiều và cùng độ lớn, nhưng với
ít trận như vậy thì riêng nó chưa phải bằng chứng (z 1.3).
