from __future__ import annotations

from typing import Any
import logging

from django.conf import settings
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from .utils import normalize_plant_key
from plant_definitions.utils import map_plant_definitions_by_keys

from .runner import predict_topk
from .serializers import PlantRecognitionResultSerializer
from .errors import RecognitionError
from .throttles import RecognitionThrottle
from .uploads import RecognitionUploadHandler, check_body_length

logger = logging.getLogger(__name__)


def _abs_media_url(request, value) -> str | None:
    """
    Build an absolute URL that works for real devices.

    Supports:
    - ImageField/FileField (has .url)
    - raw strings:
        - full URL: https://...
        - relative media path: plants/thumb/x.jpg
        - bare filename: x.jpg (assumes plants/thumb/)
    """
    if not value:
        return None

    rel = getattr(value, "url", None)

    if not rel and isinstance(value, str):
        v = value.strip()
        if not v:
            return None

        if v.startswith("http://") or v.startswith("https://"):
            return v

        v = v.replace("\\", "/").lstrip("/")
        if "/" not in v:
            rel = f"{settings.MEDIA_URL.rstrip('/')}/plants/thumb/{v}"
        else:
            rel = f"{settings.MEDIA_URL.rstrip('/')}/{v}"

    if not rel:
        return None

    base = (getattr(settings, "SITE_URL", "") or "").strip()
    if base:
        return base.rstrip("/") + rel

    return request.build_absolute_uri(rel) if request else rel


class PlantRecognitionView(APIView):
    """
    POST /plant-recognition/scan/

    Body: multipart/form-data with field "image"
    Optional field "topk" (default=3).

    Response:
    {
      "results": [
        {
          "id": null,
          "name": "Nephrolepis exaltata",
          "latin": "Nephrolepis exaltata",
          "external_id": "nephrolepis_exaltata",
          "image_thumb": "https://example.com/media/plants/thumb/nephrolepis.jpg",
          "probability": 0.85,
          "confidence": 0.85
        },
        ...
      ]
    }
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]
    throttle_classes = [RecognitionThrottle]

    def initialize_request(self, request, *args, **kwargs):
        request.upload_handlers.insert(0, RecognitionUploadHandler(request))
        return super().initialize_request(request, *args, **kwargs)

    def post(self, request, *args: Any, **kwargs: Any):
        check_body_length(request)
        file = request.FILES.get("image")
        if file is None:
            return Response(
                {"detail": "No image file provided under 'image' field."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if len(request.FILES) != 1 or len(request.FILES.getlist("image")) != 1:
            raise RecognitionError("invalid_upload")
        if file.size > settings.RECOGNITION_MAX_UPLOAD_BYTES:
            raise RecognitionError("upload_too_large")

        try:
            topk_raw = request.data.get("topk", "3")
            topk = max(1, min(10, int(topk_raw)))
        except (TypeError, ValueError):
            topk = 3

        try:
            predictions = predict_topk(file, topk=topk)
        except RecognitionError:
            raise
        except Exception as exc:
            logger.exception("Plant recognition failed")
            raise RecognitionError("recognition_failed") from exc

        predictions = sorted(
            predictions,
            key=lambda p: float(p.get("score", 0.0)),
            reverse=True,
        )[:topk]

        plant_definitions_map = map_plant_definitions_by_keys(
            p.get("latin", "") for p in predictions
        )

        raw_results = []
        for p in predictions:
            external_id = normalize_plant_key(p["latin"])
            plant_definition = plant_definitions_map.get(external_id)

            image_thumb = None
            if plant_definition and plant_definition.image_thumb:
                image_thumb = _abs_media_url(request, plant_definition.image_thumb)

            raw_results.append(
                {
                    "id": None,
                    "name": p["name"],
                    "latin": p["latin"],
                    "external_id": external_id,
                    "image_thumb": image_thumb,
                    "probability": float(p.get("score", 0.0)),
                    "confidence": float(p.get("score", 0.0)),
                }
            )

        serializer = PlantRecognitionResultSerializer(data=raw_results, many=True)
        serializer.is_valid(raise_exception=True)

        return Response(
            {"results": serializer.data},
            status=status.HTTP_200_OK,
        )
