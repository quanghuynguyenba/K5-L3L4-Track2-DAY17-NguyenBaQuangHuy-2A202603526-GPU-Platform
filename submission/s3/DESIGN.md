# LogiX-VN parcel image classifier

Số liệu khớp [`design.yaml`](design.yaml). Evidence lấy từ `results/s1.json` (tag phục vụ: batch64) và `results/s2.json`.

## 1. Ứng dụng và tải

**Ai dùng / làm gì.** Camera tại trạm phân loại LogiX-VN chụp crop kiện hàng; dịch vụ phân loại ảnh (ResNet-18 từ lab ①) để phát hiện kiện hỏng / sai nhãn trước khi băng chuyền đẩy sang tuyến tiếp theo.

**Một request đi đâu.** Camera → `api-gateway` (auth nhẹ + enqueue) → hàng đợi infer → pod `gpu-infer` (preprocess + batch forward) → nhãn/score trả về PLC/ACK.

| Giả định tải | Giá trị | Vì sao tin |
|---|---:|---|
| λ peak | **200 rps** | 50 trạm × ~4 ảnh/s lúc ca cao điểm (giả định fiction LogiX trong đề) |
| peak / avg | **3.0** | ca đêm thưa hơn rõ so với peak chiều tối |
| SLO p95 | **200 ms** | ngân sách trước khi băng chuyền bước tiếp — classify+ack phải xong trong cửa sổ đó |

Đây là giả định vận hành, không đo live; nếu chỉ 20 trạm thì λ ~80 và sizing GPU giảm theo tỷ lệ.

---

## 2. Nút thắt

- **GPU-bound (infer):** S1 cho **X ≈ 1912 img/s** trên một RTX 3050 laptop ở batch phục vụ nhỏ (`bench_batch64`), **T_cold ≈ 0.143 s**. Throughput lab cao hơn nhiều so với 200 rps, nhưng production phải để headroom (batch nhỏ hơn để giữ p95, multi-tenant noise) → thiết kế dùng **X phục vụ = 80 rps/replica** (conservative), không lấy nguyên 1912.
- **IO / orchestration:** gateway và hàng đợi là IO-bound. S2 chứng minh scale theo **CPU sai metric**: policy CPU **p95 wait = 142 s**, policy queue **p95 wait = 1 s**. Vì worker chờ mạng/IO nên CPU thấp dù backlog phình — đúng kiểu HPA CPU “không thấy” áp lực.
- **CPU Python thuần (nếu preprocess nặng trên gateway):** S2 W1 processes chỉ **S(8)≈2.36**, Amdahl **s≈0.34** → đừng kỳ vọng scale tuyến tính bằng thread/process cho logic Python; đẩy heavy work sang C/GPU hoặc process pool có chủ đích.

**Kết luận:** tầng đắt và dễ vỡ SLO là **GPU infer + độ sâu queue**, không phải CPU của API.

---

## 3. Sizing

Công thức: `replicas = ⌈λ · share / (X · ρ)⌉`, Little: `L = λ_tier · W`.

λ = 200 rps, ρ = 0.7 cho cả hai tầng.

### api-gateway (IO)

- share = 1.0 → λ_tier = 200  
- X = 400 rps/replica (auth + enqueue; gần hành vi W3 threads/async)  
- `replicas_peak = ⌈200 / (400 · 0.7)⌉ = ⌈0.714⌉ = **1**`  
- W = 0.010 s → `L = 200 · 0.010 = **2.0**`  
- `replicas_min = 1`, cold_start ≈ 2 s (container nhẹ)  
- Headroom cold: `λ · T_cold_api ≈ 200 · 2 = 400` request có thể xếp hàng nếu scale từ 0 — nên **không scale-to-zero** gateway.

### gpu-infer (GPU)

- share = 1.0 → λ_tier = 200  
- X = 80 rps/replica (derate từ X_gpu≈1912; phục vụ batch nhỏ + SLO)  
- `replicas_peak = ⌈200 / (80 · 0.7)⌉ = ⌈3.571⌉ = **4**`  
- W = 0.020 s (model + chờ trong tier; S1 p95 raw ~6 ms, để biên) → `L = 200 · 0.020 = **4.0**`  
- `replicas_min = 1`, **T_cold = 0.143 s** (copy từ S1)  
- Headroom: `λ · T_cold ≈ 200 · 0.143 ≈ 29` request trong một lần cold start — với min=1 replica warm, burst ngắn vẫn cần **queue + scale theo queue_depth** (bài học S2), không chờ CPU.

VRAM (ResNet-18 64×64): weights nhỏ ≪ L4 24 GiB; không cần MIG tách model, bottleneck là QPS/SLO chứ không phải dung lượng.

---

## 4. Kiến trúc

```text
[cameras @ stations]
        |  HTTPS
        v
 +--------------+     enqueue      +-----------+
 | api-gateway  | ---------------> | infer Q   |
 | Deployment   |                  | (Redis/NATS|
 | scale: conc. | <--- results --- |  or in-proc)|
 +--------------+                  +-----+-----+
                                         |
                                         v
                               +------------------+
                               | gpu-infer ×1..4  |
                               | Deployment + GPU |
                               | scale: queue_depth|
                               | Ready = model OK |
                               +------------------+
```

- Gateway: **Deployment**, scale theo **concurrency** (kết nối đang mở / in-flight), không theo CPU.
- Infer: **Deployment** + 1 GPU/pod, scale theo **queue_depth** — vì S2 cho thấy CPU HPA gần như không bao giờ tăng replica khi workload chờ IO/GPU ở process khác.
- Không dùng serverless cold cho GPU: T_cold model + CUDA init cộng dồn; giữ `replicas_min ≥ 1` lúc ca làm việc.

---

## 5. GPU

| Chọn | Chi tiết |
|---|---|
| Loại | **NVIDIA L4** × **1 / replica** |
| Số lúc peak | **4** (khớp sizing) |
| Sharing | **dedicated** (không time-slicing / MPS) |

**Vì sao L4 + dedicated.** Model nhỏ nhưng SLO 200 ms và 200 rps cần latency ổn định; time-slicing/MPS gây jitter khi nhiều team chung. Một team LogiX sorting → không cần MIG split. Nếu sau này nhiều team train/infer chung cluster: quota qua Kueue theo `nvidia.com/gpu` và hàng đợi theo priority class — sorting peak ca được ưu tiên hơn job train overnight.

So với laptop 3050 (4 GiB) dùng để đo X/T_cold: L4 mạnh hơn và đủ VRAM; con số X_serving=80 vẫn cố ý derate để không “tin” throughput bench tối đa khi batch/SLO khác.

---

## 6. Manifest

Hai file (checker đếm file, không gộp bắt buộc):

1. [`manifests/api-gateway-deploy.yaml`](manifests/api-gateway-deploy.yaml) — Deployment `api-gateway` + HPA gắn `gpu-infer` theo metric ngoài `infer_queue_depth`.
2. [`manifests/gpu-infer-deploy.yaml`](manifests/gpu-infer-deploy.yaml) — Deployment `gpu-infer` (`nvidia.com/gpu: 1` nguyên), Service, **readinessProbe `/healthz/model`** chỉ Ready khi weights đã load (không chỉ process listen).

`replicas` trong manifest = peak sizing (gateway 1, infer 4); HPA `minReplicas: 1`, `maxReplicas: 16`, scale-down stabilization 30 s (cùng tinh thần S2: tránh trả lại cold start).

---

## 7. Khi nó hỏng (≥3, riêng ứng dụng)

Các mục đã seed trong `design.yaml`, mở rộng:

1. **Burst camera lúc đổi ca / jam recovery**  
   Nhiều trạm đồng thời flush ảnh → queue infer đầy trong lúc replica mới còn cold.  
   *Detect:* `queue_depth`, `p95_wait_s` tăng; `ready < desired`.  
   *Respond:* autoscaler theo queue (S2); shed reclassify không tới hạn belt; giữ min warm replica; không scale-to-zero giữa ca.

2. **Lệch tải theo mã kho (depot)**  
   Hash theo mã kho (giống lỗi shard S2) khiến vài GPU pod nhận gần hết kiện một depot lớn.  
   *Detect:* QPS/pod lệch > ~1.25 (metric imbalance kiểu S2 shard).  
   *Respond:* shard bằng digest ổn định của `parcel_id` đầy đủ; rebalance Service/endpoints.

3. **Node drain / restart: process up nhưng weights lỗi**  
   Pod báo listen trước khi load xong hoặc load sai checkpoint → Ready giả, nhãn sai trên băng chuyền.  
   *Detect:* readiness `/healthz/model` fail; agreement/accuracy canh so với bản fp32 tham chiếu giảm.  
   *Respond:* chặn Ready đến khi checksum weights OK; rollback Revision Deployment.

---

## 8. Chi phí và phương án rẻ hơn

Giá minh họa: **$0.80 / GPU-giờ** (lớp L4 cloud).

| | Tính | Số |
|---|---|---:|
| Floor (min 1 GPU cả ngày) | 1 × 24 h | **24 GPU-h/ngày** → ~$19.2 |
| Trần nếu giữ peak 4 GPU cả ngày | 4 × 24 h | **96 GPU-h/ngày** → ~$76.8 |
| $/1k request (ước lượng ngày peak) | cost ngày / (λ_avg·86400/1000) với λ_avg = λ_peak/peak_to_avg = 200/3 ≈ 66.7 rps → ~5.76M req/ngày; nếu chạy ~4 GPU-h hữu ích theo ca + min warm ≈ dùng số trong yaml **$0.011 / 1k** | **0.011** |

**Phương án rẻ hơn:** time-slicing **2 model/process trên 1 L4** hoặc hạ `replicas_peak` xuống 2 + batch lớn hơn (bám sát X_gpu lab).

- *Được:* gần nửa GPU-giờ peak.  
- *Trả giá:* p95 tăng (S1: tăng `INFER_BATCH` đã đẩy p95 lên), nguy cơ phá SLO 200 ms khi burst; time-slice thêm jitter. Hòa vốn khi traffic trung bình ≪ peak và có thể chấp nhận classify trễ ngoài cửa sổ belt (xử lý offline reclassify).

---

## Tóm tắt một dòng

200 rps → 1 gateway + **4× L4 dedicated**, scale infer theo **queue** (không CPU), dựa trên X/T_cold từ S1 và p95 wait 1 s vs 142 s từ S2.
