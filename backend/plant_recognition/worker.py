"""No Django, database, broker or delivery providers run in this short-lived worker."""
import argparse
import ctypes
from io import BytesIO
import json
import os
import signal
import sys
import traceback
import warnings

from .limits import (CPU_SECONDS, DECODE_MEMORY_BYTES, INFERENCE_MEMORY_HEADROOM,
                     MAX_DIMENSION, MAX_PIXELS, MAX_UPLOAD_BYTES)


class InvalidImage(ValueError):
    def __init__(self, code):
        self.code = code


def _linux_limits(parent):
    if not sys.platform.startswith("linux"):
        return None
    import resource
    # If a web worker is killed, do not leave its image process behind.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
        raise RuntimeError("Cannot bind recognition worker to its parent")
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    previous = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (min(DECODE_MEMORY_BYTES, previous[0]) if previous[0] != resource.RLIM_INFINITY else DECODE_MEMORY_BYTES, previous[1]))
    return previous


def decode_image(data, max_bytes=MAX_UPLOAD_BYTES, max_pixels=MAX_PIXELS):
    from PIL import Image, ImageOps
    if not data or len(data) > max_bytes:
        raise InvalidImage("invalid_image")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as probe:
            if probe.width * probe.height > max_pixels or max(probe.size) > MAX_DIMENSION:
                raise InvalidImage("image_dimensions")
            if getattr(probe, "n_frames", 1) != 1:
                raise InvalidImage("image_format")
            probe.verify()
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as incoming:
            incoming.load()
            image = ImageOps.exif_transpose(incoming)
            image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
            result = image.convert("RGB")
            if image is not incoming:
                image.close()
    return result


def _limit_inference_memory(previous):
    if previous is None:
        return
    import resource
    # The decoder was capped before touching input. Fixed, trusted Torch/model
    # imports need larger mmap reservations; bound subsequent allocations relative
    # to that loaded model, rather than imposing a misleading fixed RSS cap.
    with open("/proc/self/statm", encoding="ascii") as state:
        pages = int(state.read().split()[0])
    ceiling = pages * os.sysconf("SC_PAGE_SIZE") + INFERENCE_MEMORY_HEADROOM
    if previous[0] != resource.RLIM_INFINITY:
        ceiling = min(ceiling, previous[0])
    resource.setrlimit(resource.RLIMIT_AS, (ceiling, previous[1]))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--topk", type=int, default=3)
    parser.add_argument("--max-bytes", type=int, default=MAX_UPLOAD_BYTES)
    parser.add_argument("--max-pixels", type=int, default=MAX_PIXELS)
    parser.add_argument("--parent", type=int, default=os.getppid())
    args = parser.parse_args(argv)
    from PIL import Image, UnidentifiedImageError
    try:
        previous = _linux_limits(args.parent)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        print(json.dumps({"error": "recognition_unavailable"}))
        return 1
    try:
        if not (1 <= args.topk <= 10 and 1 <= args.max_bytes <= MAX_UPLOAD_BYTES and 1 <= args.max_pixels <= MAX_PIXELS):
            raise InvalidImage("invalid_image")
        data = sys.stdin.buffer.read(args.max_bytes + 1)
        image = decode_image(data, args.max_bytes, args.max_pixels)
    except InvalidImage as exc:
        print(json.dumps({"error": exc.code}))
        return 1
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        print(json.dumps({"error": "image_dimensions"}))
        return 1
    except (ValueError, UnidentifiedImageError, OSError, SyntaxError, EOFError):
        print(json.dumps({"error": "invalid_image"}))
        return 1
    except Exception:
        print(json.dumps({"error": "recognition_unavailable"}))
        return 1
    try:
        with image:
            if previous is not None:
                import resource
                resource.setrlimit(resource.RLIMIT_AS, previous)
            import torch
            torch.set_num_threads(1)
            torch.set_num_interop_threads(1)
            from .inference import predict_topk
            _limit_inference_memory(previous)
            predictions = predict_topk(image, topk=args.topk)
        print(json.dumps({"predictions": predictions}, allow_nan=False))
        return 0
    except (ImportError, OSError, MemoryError):
        traceback.print_exc(file=sys.stderr)
        print(json.dumps({"error": "recognition_unavailable"}))
    except Exception:
        # Neither image metadata nor model/host filesystem details leave the worker.
        traceback.print_exc(file=sys.stderr)
        print(json.dumps({"error": "recognition_failed"}))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
