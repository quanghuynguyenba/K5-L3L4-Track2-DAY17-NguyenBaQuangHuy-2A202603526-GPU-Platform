# STACK · máy đo S1

Nguồn: `python run.py check env` → [`results/env.json`](../../results/env.json), đối chiếu `nvidia-smi` trên host.

## Chuỗi stack (host → framework)

```text
[Framework]     PyTorch 2.6.0+cu124
                torch.cuda.is_available() = True
                    ↑
[Thư viện]      cuDNN 9.1.0 (90100) · cuBLAS (đi kèm wheel)
                    ↑
[CUDA runtime]  12.4  ← torch.version.cuda (đi kèm wheel +cu124)
                    ↑
[User-mode drv] CUDA UMD 13.4  ← nvidia-smi "CUDA UMD Version"
                    ↑
[Kernel driver] NVIDIA 617.42 (WDDM)  ← nvidia-smi / KMD
                mức CUDA tối đa driver hỗ trợ ≈ 13.4
                    ↑
[GPU]           NVIDIA GeForce RTX 3050 Laptop GPU · 4096 MiB
                Ampere · compute capability (8, 6) = sm_86
```

| Tầng | Giá trị trên máy này | Cách xem |
|---|---|---|
| GPU | RTX 3050 Laptop, 4 GiB, `sm_86` | `torch.cuda.get_device_name` / `get_device_capability` |
| Kernel driver | 617.42 | `nvidia-smi` |
| User-mode driver | CUDA UMD 13.4 | `nvidia-smi` (cột CUDA UMD) |
| CUDA runtime | 12.4 (trong wheel) | `torch.version.cuda` |
| Thư viện | cuDNN 90100 | `torch.backends.cudnn.version()` |
| Framework | `2.6.0+cu124` | `torch.__version__` |

OS: Windows 11 · Python 3.12.10 · 12 CPU. Runtime 12.4 ≤ mức driver hỗ trợ (~13.4) nên stack khớp: PyTorch thấy GPU.

## Hai câu bắt buộc

### 1. Wheel PyTorch build cho CUDA mới hơn mức driver hỗ trợ

**Lỗi điển hình:** `CUDA driver version is insufficient for CUDA runtime version` (hoặc tương đương khi init CUDA context).

**Tầng:** ranh giới **CUDA runtime** (đi kèm wheel) ↔ **kernel / user-mode driver** trên host. Runtime trong wheel đòi driver đủ mới; GPU vẫn đúng, nhưng tầng driver quá cũ nên runtime không khởi tạo được. `nvidia-smi` vẫn chạy được vì nó chỉ cần driver, không cần runtime của wheel.

### 2. Image chỉ build cho `sm_90` chạy trên GPU này

GPU này là **`sm_86`** (Ampere), không phải `sm_90` (Hopper). Binary/kernel chỉ compile cho `sm_90` **không có SASS tương thích** trên 3050 → thường lỗi kiểu **`no kernel image is available for execution on the device`** ở tầng **GPU / ISA**. Driver và CUDA runtime có thể ổn; thiếu đúng là mã máy cho architecture của card này.
