"""Transport and preview budgets are separate from original-file storage."""

# Streamlit requires a finite, positive transport limit (MiB). This is not a
# folder/batch quota; originals and direct downloads have no 8 MiB app limit.
UPLOAD_LIMIT_MB = 2048
MAX_PREVIEW_INPUT = 32 * 1024 * 1024
MAX_PREVIEW_DATA = 2 * 1024 * 1024
MAX_PREVIEW_TEXT = 500_000
CACHEABLE_ORIGINAL = 8 * 1024 * 1024
DIRECT_DOWNLOAD_MIN = 16 * 1024 * 1024
