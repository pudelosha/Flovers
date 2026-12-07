"""Hard ceilings shared by the HTTP adapter and the isolated image worker."""
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 20_000_000
MAX_DIMENSION = 8192
WALL_SECONDS = 20
CPU_SECONDS = 15
DECODE_MEMORY_BYTES = 384 * 1024 * 1024
INFERENCE_MEMORY_HEADROOM = 256 * 1024 * 1024
MAX_OUTPUT_BYTES = 64 * 1024

MESSAGES = {
    "upload_too_large": (413, "Recognition photos must be no larger than 5 MB."),
    "invalid_image": (400, "Uploaded file is not a valid image."),
    "image_dimensions": (400, "Image dimensions exceed the recognition limit."),
    "image_format": (400, "Use a single JPEG, PNG or WebP image."),
    "invalid_upload": (400, "Upload exactly one image file."),
    "recognition_rate_limited": (429, "Too many recognition requests. Please try again later."),
    "recognition_busy": (503, "Plant recognition is busy. Please try again shortly."),
    "recognition_timeout": (503, "Plant recognition took too long. Please try again."),
    "recognition_unavailable": (503, "Plant recognition is temporarily unavailable. Please try again later."),
    "recognition_failed": (500, "Plant recognition failed. Please try again."),
}
