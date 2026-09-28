import sys
import torch


def main():
    print("=" * 60)
    print("GPU Environment Check")
    print("=" * 60)

    print(f"Python Version       : {sys.version.split()[0]}")
    print(f"PyTorch Version      : {torch.__version__}")
    print(f"CUDA Available       : {torch.cuda.is_available()}")
    print(f"PyTorch CUDA Version : {torch.version.cuda}")
    print(f"cuDNN Version        : {torch.backends.cudnn.version()}")

    gpu_count = torch.cuda.device_count()
    print(f"GPU Count            : {gpu_count}")

    if not torch.cuda.is_available():
        print("\n[ERROR] CUDA GPU is not available.")
        print("CodeBERT formal training should not continue on CPU.")
        return

    current_device = torch.cuda.current_device()
    print(f"Current Device       : {current_device}")

    for i in range(gpu_count):
        props = torch.cuda.get_device_properties(i)

        total_memory_gb = props.total_memory / 1024 ** 3

        print("\n" + "-" * 60)
        print(f"GPU #{i}")
        print("-" * 60)
        print(f"GPU Name             : {props.name}")
        print(f"Compute Capability   : {props.major}.{props.minor}")
        print(f"Total Memory         : {total_memory_gb:.2f} GB")
        print(f"Multiprocessors       : {props.multi_processor_count}")

    device = torch.device("cuda")
    x = torch.randn(1000, 1000, device=device)
    y = torch.randn(1000, 1000, device=device)
    z = torch.matmul(x, y)

    print("\nGPU Tensor Test       : SUCCESS")
    print(f"Tensor Device         : {z.device}")

    allocated = torch.cuda.memory_allocated() / 1024 ** 2
    reserved = torch.cuda.memory_reserved() / 1024 ** 2

    print(f"Memory Allocated      : {allocated:.2f} MB")
    print(f"Memory Reserved       : {reserved:.2f} MB")

    print("\n[OK] CUDA environment is ready for CodeBERT training.")


if __name__ == "__main__":
    main()