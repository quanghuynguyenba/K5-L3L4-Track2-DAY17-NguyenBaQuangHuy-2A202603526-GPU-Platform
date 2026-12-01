# Báo cáo cá nhân · Lab 17

## 1. Thông tin học viên

- Họ và tên: Nguyễn Bá Quang Huy
- MSSV: 2A202603526
- Lớp: K5 · L3/L4 · Track 2
- Email: *(điền email VinUni/LMS của bạn nếu cần trên LMS)*
- Link repo bài nộp: https://github.com/quanghuynguyenba/K5-L3L4-Track2-DAY17-NguyenBaQuangHuy-2A202603526-GPU-Platform
- Ngày học Day17 theo lịch lớp: 2026-12-01 (GMT+7)
- Môi trường S1 và laptop S2:
  - **S1 (GPU local):** Windows 11 · Python 3.12.10 · PyTorch 2.6.0+cu124 · NVIDIA GeForce RTX 3050 Laptop GPU 4 GiB · driver 617.42 · xem [`results/env.json`](../../results/env.json)
  - **S2 (cùng laptop, CPU):** spawn OK, IO server OK · `suggested_n_workers=8` · xem [`results/local.json`](../../results/local.json)
- Nguồn S1: **số đo GPU thật của mình** (không dùng fixture). `submission/student.txt` = `2A202603526`.

## 2. Tóm tắt cách làm

1. **S1:** `check env` → đọc stack → profile baseline (data_wait vs compute) → mỗi lần sửa một knobs (`batch64`, `workers2` thất bại, `infer64`) → bench → export tag `batch64`.
2. **S2:** ghi/commit [`predictions.yaml`](../../submission/s2/predictions.yaml) **trước** matrix → sửa `run_processes` (pickle/spawn) + `run_async` → matrix → scale W1 processes → shard → `policy_queue` → export.
3. **S3:** thiết kế LogiX-VN parcel classifier 200 rps với sizing + queue-based scale, dựa X/T_cold từ S1 và so sánh policy từ S2.

Checkpoint: CP1–CP5 đã có sản phẩm trong repo (`python run.py status` → 14/14). Giới hạn bằng chứng: S1 đo trên laptop 3050 (không phải L4 cloud); X phục vụ ở S3 đã derate có chủ đích; không làm stretch YOLOX / Ray / gloo.

## 3. Kết quả và bằng chứng

### S1 — GPU

- Phân tích: [STACK.md](../../submission/s1/STACK.md), [OPTIMISE.md](../../submission/s1/OPTIMISE.md)
- Export: [s1.json](../../results/s1.json) ← nguồn `bench_batch64.json`
- Raw: [`bench_baseline.json`](../../results/s1/bench_baseline.json), [`bench_batch64.json`](../../results/s1/bench_batch64.json), [`bench_workers2.json`](../../results/s1/bench_workers2.json), [`bench_infer64.json`](../../results/s1/bench_infer64.json), [`profile_baseline_summary.json`](../../results/s1/profile_baseline_summary.json)

| Tag | Ý | Kết quả chính |
|---|---|---|
| baseline | mốc | train ~779 img/s · infer ~2221 img/s |
| **batch64** (export) | `BATCH_SIZE` 16→64 | train **~1462 img/s**; X_gpu export **1912 img/s**; T_cold **0.143 s** |
| workers2 | `NUM_WORKERS` 0→2 | **không giúp** — train ~783, infer ~185, cold **~13 s** (spawn Windows) |
| infer64 | `INFER_BATCH` 16→64 | infer ~2098 img/s, p95 tăng |

Thay đổi không giúp: **workers2** — tưởng data_wait cần thêm worker; trên Windows/spawn overhead nuốt hết lợi ích (chi tiết trong OPTIMISE).

### S2 — Cụm worker

- Dự đoán (khóa trước đo): [predictions.yaml](../../submission/s2/predictions.yaml) — commit `729a7c4` (*S2: predictions before matrix*)
- Phân tích: [FINDINGS.md](../../submission/s2/FINDINGS.md)
- Export: [s2.json](../../results/s2.json)
- Matrix / scale / shard / autoscale: [`matrix.json`](../../results/s2/matrix.json), [`scale_w1_processes.json`](../../results/s2/scale_w1_processes.json), [`shard.json`](../../results/s2/shard.json), [`autoscale_cpu_sim.json`](../../results/s2/autoscale_cpu_sim.json), [`autoscale_queue_sim.json`](../../results/s2/autoscale_queue_sim.json)

Điểm chính: W1/W2 threads đúng hướng GIL; processes W1 chỉ ~1.7× ở n=8 (Amdahl **s≈0.34**, S(8)≈2.36). Shard 6000/6000 once. Queue policy **p95 wait = 1 s** vs CPU **142 s**.

### S3 — Thiết kế scale

- [design.yaml](../../submission/s3/design.yaml), [DESIGN.md](../../submission/s3/DESIGN.md)
- Manifests: [api-gateway-deploy.yaml](../../submission/s3/manifests/api-gateway-deploy.yaml), [gpu-infer-deploy.yaml](../../submission/s3/manifests/gpu-infer-deploy.yaml)
- Ứng dụng: **LogiX-VN parcel image classifier**, λ peak 200 rps, SLO p95 200 ms → 1 API + 4× L4 dedicated, scale infer theo `queue_depth`. Tám câu hỏi nằm đủ trong DESIGN.md. `python run.py s3 check` → 19/19.

## 4. Quyết định kỹ thuật

- Export S1 theo **batch64** vì train gần 2× và agreement=1.0; không giữ workers2 dù đã “sửa một thứ”.
- S2 scale GPU/IO theo **queue**, không CPU — bằng chứng sim cùng seed.
- S3 derate X phục vụ xuống 80 rps/replica thay vì 1912 để giữ SLO khi batch nhỏ / nhiễu production.

**Số bảo vệ trong vấn đáp 2 phút:**  
**Queue policy p95 wait = 1 s vs CPU policy p95 wait = 142 s** (`results/s2.json` → `autoscale_*_sim`).  
Đơn vị: giây chờ p95 của task. Cùng seed 1078, T_cold = 0.143 s từ S1. CPU không scale vì metric CPU thấp trên workload IO-bound → backlog; queue nhìn `waiting` nên scale và gần như hết SLO violation. Nếu đổi sang job CPU-bound thật, khoảng cách hai policy sẽ hẹp lại.

Số dự phòng nếu hỏi throughput: **X_gpu = 1912.21 img/s** từ `results/s1.json` (infer batch 16 sau train batch64).

## 5. Khó khăn và cách xử lý

| Vấn đề | Dấu hiệu | Xử lý | Kiểm lại |
|---|---|---|---|
| `run_processes` fail dưới spawn | `Can't get local object '...lambda'` | Bỏ lambda → helper top-level `_call_task` | Matrix processes chạy được |
| `run_async` TODO | `NotImplementedError` | `asyncio.Semaphore(n)` + `gather` giữ thứ tự | W3 async ~6.7× |
| workers2 chậm bất ngờ | cold ~13 s, infer ~185 img/s | Giữ làm “thay đổi không giúp”; trả `NUM_WORKERS=0` | Ghi trong OPTIMISE bằng số đo |
| W1 processes không ~6× như đoán | S(8)≈2.36 | Fit Amdahl s≈0.34 trong FINDINGS | Scale curve `1,2,4,8` |

Không dùng fixture GPU.

## 6. Tự đánh giá

- Tự kiểm: `status` 14/14 · `s3 check` 19/19 · `grade` ước tính script (điểm chính thức còn seed ẩn + TA).
- CP1–CP5: đủ file submission + results; chưa làm bonus YOLOX/Ray/all-reduce.
- **AI (Cursor / Composer):** hỗ trợ đọc lỗi spawn/pickle, gợi ý cấu trúc STACK/OPTIMISE/FINDINGS/DESIGN/báo cáo, và scaffold sizing S3. **Tôi đã tự chạy** `check env`, bench/profile S1, matrix/scale/shard/autoscale S2, `s1/s2 export`, `s3 check`, và đối chiếu số trong JSON với các file chữ trước khi nộp. Predictions S2 viết trước matrix và không sửa sau đo (commit `729a7c4`).

## 7. Tài liệu tham khảo

- Repo đề bài / starter: https://github.com/VinUni-AI20k/K5-L3L4-Track2-Day17-GPU-Platform (docs `s1-gpu.md`, `s2-cluster.md`, `s3-design.md`, `guide/`)
- Perfetto UI (đọc trace profiler): https://ui.perfetto.dev
- PyTorch DataLoader / multiprocessing spawn docs (hiểu lỗi pickle lambda)
- Không dùng dataset ngoài: chỉ `data/cifar10k.npz` do `run.py s1 data` tạo trong lab
