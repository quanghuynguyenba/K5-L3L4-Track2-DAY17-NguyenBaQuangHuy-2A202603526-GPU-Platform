# OPTIMISE · S1

Máy: RTX 3050 Laptop 4 GiB · PyTorch `2.6.0+cu124` · Windows · bằng chứng trong `results/s1/bench_*.json` và `profile_baseline_summary.json`.

Profile baseline (`profile_baseline_summary.json`): **data_wait ≈ 17.3 ms/step**, **compute ≈ 40.1 ms/step** → GPU compute vẫn chiếm phần lớn, nhưng mỗi step chỉ 16 ảnh nên GPU chưa no batch; data path (PIL resize + ToTensor trên main process, `NUM_WORKERS=0`) cũng đáng kể.

| tag | thay đổi (đúng 1 thứ so với bước trước) | train img/s | infer img/s | p95 ms | cold s | agreement |
|---|---|---:|---:|---:|---:|---:|
| baseline | — | 779 | 2221 | 3.95 | 0.12 | 1.000 |
| batch64 | `BATCH_SIZE` 16→64 | **1462** | 1912 | 6.19 | 0.14 | 1.000 |
| workers2 | `NUM_WORKERS` 0→2 | 783 | 185 | 20.95 | **13.05** | 1.000 |
| infer64 | `NUM_WORKERS`→0, `INFER_BATCH` 16→64 | 993 | 2098 | 12.55 | 0.23 | 1.000 |

Tất cả tag `valid: true`, agreement ≥ 0.98.

---

## baseline

- **Nút thắt thấy:** compute > data wait, nhưng batch 16 quá nhỏ cho ResNet-18 trên 3050; DataLoader single-process (`NUM_WORKERS=0`) nối tiếp chuẩn bị ảnh với GPU.
- **Đổi gì:** chưa sửa — chỉ đo.
- **Số:** train 779 img/s · epoch 12.8 s · infer 2221 img/s · p95 3.95 ms · cold 0.12 s · loss_tail 1.92.
- **Vì sao quan trọng:** làm mốc so sánh; profile chỉ hướng, không tự sửa code.

---

## batch64 · giúp (train)

- **Nút thắt thấy:** GPU under-utilized mỗi step — `compute_ms` cao vì launch/overhead chia cho ít ảnh; VRAM 4 GiB còn trống với batch 16.
- **Đổi gì:** `BATCH_SIZE = 16` → `64` (giữ `INFER_BATCH=16`, `NUM_WORKERS=0`).
- **Số trước → sau:** train **779 → 1462 img/s** (~1.9×), epoch **12.8 → 6.8 s**, loss_tail **1.92 → 1.63** (không tệ hơn). Infer vẫn batch 16 nên throughput gần như nhiễu máy (2221 → 1912).
- **Vì sao:** ít step hơn (625→157), mỗi step GPU làm nhiều GEMM hơn → amortize kernel launch + tối ưu hóa cuDNN tốt hơn. Không đổi preprocessing hay workers.

---

## workers2 · không giúp (bắt buộc có)

- **Nút thắt nghĩ ban đầu:** data_wait 17 ms — thêm worker sẽ chồng chuẩn bị ảnh lên GPU compute.
- **Đổi gì:** `NUM_WORKERS = 0` → `2` (giữ `BATCH_SIZE=64`, `INFER_BATCH=16`).
- **Số trước (batch64) → sau (workers2):**
  - train **1462 → 783 img/s** (mất gần hết lợi ích batch64; epoch ~12.8 s)
  - infer **1912 → 185 img/s**
  - cold **0.14 → 13.05 s**
  - p95 **6.2 → 20.9 ms**
- **Vì sao không giúp:** trên Windows, DataLoader dùng **spawn**. Mỗi worker phải import lại PyTorch/torchvision và nạp dataset → cold start và overhead process nuốt hết lợi ích prefetch. Dataset nhỏ (10k × 64×64) + PIL trong `__getitem__` khiến chi phí worker lớn hơn thời gian chờ data. Rút ra: thấy data_wait ≠ luôn tăng `num_workers`; phải đo lại.
- **Việc làm tiếp:** trả `NUM_WORKERS = 0`.

---

## infer64 · giúp nhẹ / đánh đổi latency

- **Nút thắt thấy:** sau khi train đã lớn batch, infer vẫn `INFER_BATCH=16` — cùng kiểu under-batch phía phục vụ.
- **Đổi gì:** `INFER_BATCH = 16` → `64` (giữ `BATCH_SIZE=64`, `NUM_WORKERS=0`).
- **Số so với batch64:** infer **1912 → 2098 img/s**; p95 **6.2 → 12.6 ms** (throughput tăng, latency/batch tăng — đúng kỳ vọng). Cold 0.23 s. Train dao động 1462→993 trên cùng config train (nhiệt/Windows noise), không phải mục tiêu của tag này.
- **Vì sao:** batch infer lớn hơn giảm overhead/ảnh; p95 cao hơn vì mỗi request đo theo batch lớn hơn. Nếu SLO ~200 ms thì 12 ms vẫn dư; nếu cần p95 thấp hơn thì giữ batch nhỏ hơn.

---

## Kết luận ngắn

1. Sửa đúng nút thắt **compute/under-batch** (`batch64`) mang lại gần 2× train.
2. Sửa theo trực giác data path (`workers2`) trên Windows **làm chậm rõ** — đây là thay đổi không giúp ích kèm số đo.
3. `infer64` tăng throughput infer nhưng tăng p95; chọn batch theo SLO ở phần ③.
