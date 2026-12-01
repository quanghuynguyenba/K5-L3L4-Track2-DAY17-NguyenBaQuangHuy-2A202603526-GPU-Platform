# FINDINGS · S2

Nguồn số: `results/s2/matrix.json`, `scale_w1_processes.json`, `autoscale_*_sim.json`, `results/s2.json`.  
`n_workers = 8` (predictions đã khóa trước matrix). Speed-up = `t_sequential / t_mode`.

## 1. Predictions vs matrix

| Ô | Dự đoán | Đo được | Δ |
|---|---:|---:|---|
| W1 threads | 1.1× | **1.05×** | gần đúng |
| W1 processes | 6.0× | **1.70×** | đoán cao quá |
| W1 async | 1.0× | **0.83×** | đúng hướng (không giúp) |
| W2 threads | 5.5× | **6.29×** | gần đúng |
| W2 processes | 6.5× | **1.71×** | đoán cao quá |
| W2 async | 1.2× | **0.97×** | gần đúng |
| W3 threads | 7.0× | **6.85×** | gần đúng |
| W3 processes | 4.0× | **4.42×** | gần đúng |
| W3 async | 7.5× | **6.74×** | gần đúng |

Thời gian thô (n=8): W1 seq 2.18 s → proc 1.28 s; W2 seq 1.48 s → thr 0.24 s; W3 seq 6.26 s → thr 0.91 s / async 0.93 s.

### Đoán sai gì, vì sao

- **W1 processes (6.0 → 1.70):** Tôi tưởng Python thuần + 8 process ≈ gần tuyến tính. Thực tế đường cong scale cho S(8)≈2.36 — phần lớn thời gian là serial/overhead (spawn, pickle, IPC trên Windows), không phải chỉ 8× phần parallel.
- **W2 processes (6.5 → 1.71):** sha256 nhả GIL nên **threads** đạt ~6×; processes phải trả cold spawn + copy dữ liệu lớn → thua threads rõ. Tôi đánh đồng “CPU-bound C” với “process luôn tốt”.
- Các ô còn lại (W1/W2 threads·async, cả W3) khớp hướng: GIL chặn W1 threads; C nhả GIL cho W2 threads; IO chờ mạng cho W3 threads/async.

---

## 2. Amdahl · W1 processes

Từ `scale_w1_processes.json` (baseline n=1 = 2.292 s):

| n | wall s | S(n) |
|---|---:|---:|
| 1 | 2.292 | 1.00× |
| 2 | 1.316 | 1.74× |
| 4 | 1.123 | 2.04× |
| 8 | 0.973 | **2.36×** |

Fit `S(n) = 1 / (s + (1−s)/n)` tại **S(8) = 2.36**:

\[
s + \frac{1-s}{8} = \frac{1}{2.36} \approx 0.424
\quad\Rightarrow\quad s \approx 0.34
\]

**s ≈ 0.34** nghĩa là khoảng **1/3 thời gian không song song được** (khởi tạo pool, pickle/unpickle, import lại dưới spawn, gom kết quả). Phần parallel chỉ ~66%, nên trần speed-up khi n→∞ là **1/s ≈ 2.9×** — khớp với việc S(4) đã gần bão hòa (2.04) và S(8) chỉ thêm một chút (2.36). Thêm worker sau đó gần như chỉ tốn tiền, không mua throughput.

---

## 3. Autoscaler · CPU vs queue

Cùng seed `1078`, `T_cold = 0.143 s` (từ S1 `batch64`), 1790 task phục vụ.

| | policy **cpu** | policy **queue** |
|---|---:|---:|
| p95 wait | **142 s** | **1 s** |
| SLO violation (>2 s) | 93.6% | 0.11% |
| worker-seconds | 226 | 335 |
| late-task-seconds | 127190 | 2 |
| **cost** (= workers + 0.2×late) | **25664** | **335** |
| scale changes | 0 | 6 |

**Đọc số:** workload autoscaler là IO-bound — worker sẵn sàng nhưng `cpu` báo ~0.15 dù hàng đợi phình tới >1000. Policy CPU (kiểu HPA) không bao giờ scale (`scale_changes=0`), giữ 1 worker → p95 142 s và cost bị phạt late. Policy queue nhìn `waiting`/`capacity`, scale lên (đến ~7 ready lúc cao điểm), trả thêm worker-seconds (335 vs 226) nhưng gần như xóa hết chờ → cost thấp hơn **~76×**.

Bài học mang sang ③: metric scale phải khớp nút thắt thật (hàng đợi / latency), không phải CPU khi worker chủ yếu chờ IO hoặc GPU khác process.

---

## Bằng chứng đã export

`python run.py s2 export` → `results/s2.json` gom matrix, scale, shard (6000/6000 once, imbalance ≈1.02), và cả hai sim autoscaler ở trên.
