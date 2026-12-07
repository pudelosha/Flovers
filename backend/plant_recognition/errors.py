from rest_framework.exceptions import APIException

from .limits import MESSAGES


class RecognitionError(APIException):
    def __init__(self, code):
        self.status_code, detail = MESSAGES[code]
        if code == "recognition_rate_limited":
            self.wait = 60
        elif code in {"recognition_busy", "recognition_timeout"}:
            self.wait = 5
        super().__init__(detail=detail, code=code)
