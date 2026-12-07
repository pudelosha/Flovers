from django.conf import settings
from django.core.files.uploadhandler import FileUploadHandler

from .errors import RecognitionError


class RecognitionUploadHandler(FileUploadHandler):
    def __init__(self, request):
        super().__init__(request)
        self.received = 0
        self.files = 0

    def reject(self, code):
        # A partial TemporaryFileUploadHandler upload may not yet be in FILES.
        # Close it explicitly instead of waiting for request garbage collection.
        for handler in self.request.upload_handlers:
            file = getattr(handler, "file", None)
            if file is not None:
                file.close()
        raise RecognitionError(code)

    def new_file(self, field_name, *args, **kwargs):
        self.files += 1
        if field_name != "image" or self.files > 1:
            self.reject("invalid_upload")
        super().new_file(field_name, *args, **kwargs)

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        if self.received > settings.RECOGNITION_MAX_UPLOAD_BYTES:
            self.reject("upload_too_large")
        return raw_data

    def file_complete(self, file_size):
        return None


def check_body_length(request):
    value = request.META.get("CONTENT_LENGTH")
    if value not in (None, ""):
        try:
            length = int(value)
        except (ValueError, TypeError):
            raise RecognitionError("invalid_upload")
        if length < 0:
            raise RecognitionError("invalid_upload")
        if length > settings.RECOGNITION_MAX_UPLOAD_BYTES + 64 * 1024:
            raise RecognitionError("upload_too_large")
