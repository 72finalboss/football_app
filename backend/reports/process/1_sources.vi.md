**Tiếng Việt** · [English](1_sources.md)

# Bước 1: nguồn dữ liệu

File này do `scripts/ml_process.py` sinh ra. Cả 3,868 file thô khớp với bản ghi trong `data_manifest.sha256`.

| Nguồn | Dùng để | Số file | MB | Ngày của file | Phiên bản |
|---|---|---|---|---|---|
| Kết quả các giải quốc nội, football-data.co.uk | Mô hình tiền trận: kết quả, số cú sút và (chỉ để đối chiếu) tỷ lệ cược đóng cửa; xếp hạng CLB của ứng dụng | 533 | 55 | 2026-12-11 | chỉ có mã kiểm tra |
| football-data.co.uk, các trận sau khi bộ dữ liệu kết thúc | Xác nhận các mô hình đã hoàn thành trên những trận chưa dùng cho lựa chọn nào (`predict_new_matches.py`) | 29 | 7 | 2026-12-12 | chỉ có mã kiểm tra |
| Hudl / StatsBomb Open Data | Mô hình trong trận: bàn thắng, cú sút kèm vị trí, thẻ và thay người theo phút | 2,357 | 6,942 | 2026-12-11 đến 2026-12-16 | `hudl/open-data` tại `4b73468fc5` (2026-09-07) |
| Kết quả các trận quốc tế, martj42 | Xếp hạng đội tuyển quốc gia của ứng dụng và tỷ lệ thắng của đội sút luân lưu trước | 2 | 4 | 2026-12-11 đến 2026-12-18 | `martj42/international_results` tại `ca84241bb3` (2026-11-23) |
| openfootball football.json | Mô hình trong trận: phút ghi bàn của các trận ở giải | 177 | 18 | 2026-12-11 | `openfootball/football.json` tại `3b8066e9c5` (2026-12-10) |
| openfootball champions-league | Xếp hạng CLB: kết quả cúp châu Âu, nối các giải quốc nội với nhau | 30 | 0 | 2026-12-11 | `openfootball/champions-league` tại `abfaeddc2e` (2026-07-02) |
| Bảng tỷ số theo tháng của ESPN | Mô hình trong trận: bảng bù giờ, nhịp ghi bàn và phát lại dữ liệu trực tiếp | 740 | 167 | 2026-12-16 đến 2026-12-17 | chỉ có mã kiểm tra |

- **Ngày của file** là ngày trên máy của dự án. Lúc tải về không ghi lại nhật ký.
- **Phiên bản**: commit mới nhất trên GitHub có đúng các file của nhóm, tìm bằng cách so mã kiểm tra của chính git. Các nguồn
  khác không công bố phiên bản, nên mã kiểm tra của nhóm là bản ghi duy nhất.
- Số địa chỉ trả lời "không tìm thấy": openfootball football.json 86, openfootball champions-league 60
  (các mùa hoặc cúp mà nguồn không có).

## Điều khoản sử dụng

Đọc ngày 2026-12-28. Đây là cách nhóm hiểu các trang đó, không phải tư vấn pháp lý.

| Nguồn | Nguồn viết gì | Ở đâu | Repo này có gì |
|---|---|---|---|
| Kết quả các giải quốc nội, football-data.co.uk | Không nêu giấy phép. Trang data.php viết "its use is intended for private individuals only, NOT commerical or data training products using automated bots/scrapers/AI" (chỉ dành cho cá nhân, không dành cho sản phẩm thương mại hay sản phẩm huấn luyện dữ liệu dùng bot, công cụ cào dữ liệu hoặc AI) và "All data provided by Football-Data are made available for the purposes of league match prediction only." (dữ liệu chỉ để dự đoán các trận của giải) | [link](https://www.football-data.co.uk/data.php) | Không có file thô; chỉ có tổng số, xếp hạng và điểm số tính từ chúng |
| football-data.co.uk, các trận sau khi bộ dữ liệu kết thúc | Như trên | [link](https://www.football-data.co.uk/data.php) | Không có file thô; chỉ có điểm số |
| Hudl / StatsBomb Open Data | StatsBomb Public Data User Agreement: dùng cho phân tích và nghiên cứu. Người dùng không được "edit, distort, distribute, reproduce, sell or in any way provide the data to any external or third party" (sửa, bóp méo, phân phối, sao chép, bán hay cung cấp dữ liệu cho bên thứ ba; mục 1.2.1) hoặc khai thác thương mại (1.2.2), và phải ghi nguồn bằng logo StatsBomb khi công bố phân tích (1.4) | [link](https://github.com/hudl/open-data/blob/master/LICENSE.pdf) | Năm trận đã chuyển đổi cho ứng dụng (`app/data/statsbomb_bundled/`) và một file kiểm thử |
| Kết quả các trận quốc tế, martj42 | CC0 1.0 (phạm vi công cộng) | [link](https://github.com/martj42/international_results/blob/master/LICENSE) | Không có file thô |
| openfootball football.json | CC0 1.0 (phạm vi công cộng) | [link](https://github.com/openfootball/football.json) | Không có file thô |
| openfootball champions-league | CC0 1.0 (phạm vi công cộng) | [link](https://github.com/openfootball/champions-league) | Không có file thô |
| Bảng tỷ số theo tháng của ESPN | Một địa chỉ công khai, không có tài liệu và không nêu giấy phép. Điều khoản chung của Disney cấm trích xuất tự động và sử dụng ngoài mục đích cá nhân; chưa xác nhận được chúng có áp dụng cho địa chỉ này không | [link](https://disneytermsofuse.com/english/) | Không có file thô |
