from io import BytesIO
import struct
import subprocess
import sys
from unittest.mock import patch
import zlib

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image, UnidentifiedImageError
from rest_framework.test import APIClient, APIRequestFactory

from plant_recognition.errors import RecognitionError
from plant_recognition.limits import MAX_DIMENSION, MAX_UPLOAD_BYTES
from plant_recognition.runner import _environment, predict_topk, recognition_slot
from plant_recognition.uploads import RecognitionUploadHandler
from plant_recognition.worker import decode_image, InvalidImage

pytestmark = pytest.mark.django_db
ROW = {"name": "Monstera", "latin": "Monstera deliciosa", "score": .9, "rank": 1}


def photo(fmt="JPEG", size=(32, 24)):
    output = BytesIO()
    Image.new("RGB", size, "green").save(output, format=fmt)
    return output.getvalue()


def upload(data=None, name="plant.jpg"):
    return SimpleUploadedFile(name, photo() if data is None else data, content_type="image/jpeg")


@pytest.fixture
def client():
    user = get_user_model().objects.create_user(email="recognition@example.test", password="synthetic", is_active=True)
    result = APIClient()
    result.force_authenticate(user)
    return result


@pytest.mark.parametrize("mode", ["body-header", "file-size", "multiple-files", "wrong-field"])
def test_invalid_upload_is_rejected_before_starting_inference(client, mode):
    data = {"image": upload()}
    expected = 413
    if mode == "body-header":
        data["image"] = upload(b"x" * (MAX_UPLOAD_BYTES + 64 * 1024))
    elif mode == "file-size":
        data["image"] = upload(photo() + b"x" * (MAX_UPLOAD_BYTES + 1))
    elif mode == "multiple-files":
        data["image"] = [upload(), upload()]
        expected = 400
    else:
        data = {"unexpected": upload()}
        expected = 400
    with patch("plant_recognition.views.predict_topk") as inference:
        response = client.post(reverse("plant-recognition-scan"), data, format="multipart")
    assert response.status_code == expected
    inference.assert_not_called()


def test_chunk_guard_rejects_an_oversized_stream_and_closes_partial_files():
    request = APIRequestFactory().post("/")
    partial = BytesIO()
    from types import SimpleNamespace
    request.upload_handlers = [SimpleNamespace(file=partial)]
    handler = RecognitionUploadHandler(request)
    with override_settings(RECOGNITION_MAX_UPLOAD_BYTES=10):
        assert handler.receive_data_chunk(b"123456", 0) == b"123456"
        with pytest.raises(RecognitionError) as error:
            handler.receive_data_chunk(b"78901", 6)
    assert error.value.get_codes() == "upload_too_large"
    assert partial.closed


def test_unauthenticated_requests_never_parse_or_process_image_bytes():
    with patch("plant_recognition.uploads.RecognitionUploadHandler.receive_data_chunk") as parser, \
            patch("plant_recognition.views.predict_topk") as inference:
        response = APIClient().post(reverse("plant-recognition-scan"), {"image": upload()}, format="multipart")
    assert response.status_code == 401
    parser.assert_not_called()
    inference.assert_not_called()


def test_user_throttle_survives_cache_clears_and_ip_changes(client):
    with patch("plant_recognition.views.predict_topk", return_value=[ROW]) as inference:
        for index in range(5):
            cache.clear()
            response = client.post(reverse("plant-recognition-scan"), {"image": upload()}, format="multipart", REMOTE_ADDR=f"127.1.0.{index + 1}")
            assert response.status_code == 200
        response = client.post(reverse("plant-recognition-scan"), {"image": upload()}, format="multipart", REMOTE_ADDR="127.1.0.20")
    assert response.status_code == 429
    assert response["Retry-After"] == "60"
    assert inference.call_count == 5


@override_settings(RECOGNITION_USER_MINUTE_LIMIT=10, RECOGNITION_USER_HOUR_LIMIT=2)
def test_hourly_budget_is_separate_from_minute_budget(client):
    with patch("plant_recognition.views.predict_topk", return_value=[ROW]) as inference:
        assert client.post(reverse("plant-recognition-scan"), {"image": upload()}, format="multipart").status_code == 200
        assert client.post(reverse("plant-recognition-scan"), {"image": upload()}, format="multipart").status_code == 200
        assert client.post(reverse("plant-recognition-scan"), {"image": upload()}, format="multipart").status_code == 429
    assert inference.call_count == 2


@override_settings(RECOGNITION_IP_MINUTE_LIMIT=2)
def test_ip_budget_cannot_be_bypassed_by_switching_accounts():
    clients = []
    for index in range(3):
        user = get_user_model().objects.create_user(email=f"person{index}@example.test", password="synthetic", is_active=True)
        client = APIClient()
        client.force_authenticate(user)
        clients.append(client)
    with patch("plant_recognition.views.predict_topk", return_value=[ROW]) as inference:
        responses = [client.post(reverse("plant-recognition-scan"), {"image": upload()}, format="multipart") for client in clients]
    assert [response.status_code for response in responses] == [200, 200, 429]
    assert inference.call_count == 2


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_allowed_images_are_decoded_and_reduced_before_model_loading(fmt):
    with decode_image(photo(fmt, (1400, 1000))) as image:
        assert image.mode == "RGB"
        assert max(image.size) <= 1280


def test_dimensions_are_rejected_before_pixel_decode_without_allocating_large_images():
    data = bytearray(photo("PNG"))
    data[16:24] = struct.pack(">II", 20000, 20000)
    data[29:33] = struct.pack(">I", zlib.crc32(data[12:29]) & 0xFFFFFFFF)
    with pytest.raises((InvalidImage, Image.DecompressionBombError, Image.DecompressionBombWarning)):
        decode_image(bytes(data))
    with pytest.raises(InvalidImage) as error:
        decode_image(photo("PNG", (MAX_DIMENSION + 1, 1)))
    assert error.value.code == "image_dimensions"


def test_configured_pixel_budget_is_enforced_independently_of_default_pillow_warning():
    with pytest.raises(InvalidImage) as error:
        decode_image(photo("PNG", (20, 20)), max_pixels=399)
    assert error.value.code == "image_dimensions"


def test_oversized_dimensions_are_rejected_through_the_real_http_worker(client):
    # A valid PNG header declaring 25 MP: no large pixel allocation is needed.
    data = bytearray(photo("PNG"))
    data[16:24] = struct.pack(">II", 5000, 5000)
    data[29:33] = struct.pack(">I", zlib.crc32(data[12:29]) & 0xFFFFFFFF)
    response = client.post(reverse("plant-recognition-scan"), {"image": upload(bytes(data))}, format="multipart")
    assert response.status_code == 400
    assert response.json() == {"detail": "Image dimensions exceed the recognition limit."}


@pytest.mark.parametrize("data", [b"", b"not an image", b'<svg xmlns="http://www.w3.org/2000/svg"/>'])
def test_malformed_and_non_raster_images_are_rejected(data):
    with pytest.raises((InvalidImage, UnidentifiedImageError)):
        decode_image(data)


def test_animated_images_are_rejected():
    output = BytesIO()
    first = Image.new("RGB", (8, 8), "green")
    first.save(output, format="PNG", save_all=True, append_images=[Image.new("RGB", (8, 8), "red")], duration=100)
    with pytest.raises(InvalidImage) as error:
        decode_image(output.getvalue())
    assert error.value.code == "image_format"


def test_model_exceptions_do_not_expose_internal_information(client):
    secret = "synthetic-internal-path-and-token"
    with patch("plant_recognition.views.predict_topk", side_effect=RuntimeError(secret)):
        response = client.post(reverse("plant-recognition-scan"), {"image": upload()}, format="multipart")
    assert response.status_code == 500
    assert response.json() == {"detail": "Plant recognition failed. Please try again."}
    assert secret not in response.content.decode()


def test_child_environment_does_not_inherit_application_credentials(monkeypatch):
    for name in ["DATABASE_URL", "SECRET_KEY", "JWT_SIGNING_KEY", "EMAIL_HOST_PASSWORD", "GOOGLE_APPLICATION_CREDENTIALS", "FCM_SERVICE_ACCOUNT_PATH", "PYTHONPATH"]:
        monkeypatch.setenv(name, "synthetic-secret")
    environment = _environment()
    assert "synthetic-secret" not in environment.values()
    assert environment["OMP_NUM_THREADS"] == environment["MKL_NUM_THREADS"] == "1"


def test_worker_deadline_kills_and_reaps_the_process_then_releases_admission():
    actual_popen = subprocess.Popen
    children = []
    def stalled_child(*args, **kwargs):
        child = actual_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
        children.append(child)
        return child
    with override_settings(RECOGNITION_TIMEOUT_SECONDS=.1), \
            patch("plant_recognition.runner.subprocess.Popen", side_effect=stalled_child):
        with pytest.raises(RecognitionError) as error:
            predict_topk(BytesIO(photo()))
    assert error.value.get_codes() == "recognition_timeout"
    assert len(children) == 1 and children[0].poll() is not None
    with recognition_slot():
        pass


@pytest.mark.parametrize("code,status", [("recognition_timeout", 503), ("recognition_busy", 503), ("image_dimensions", 400)])
def test_resource_failures_have_safe_http_responses_and_busy_retry_headers(client, code, status):
    with patch("plant_recognition.views.predict_topk", side_effect=RecognitionError(code)):
        response = client.post(reverse("plant-recognition-scan"), {"image": upload()}, format="multipart")
    assert response.status_code == status
    if status == 503:
        assert response["Retry-After"] == "5"


@pytest.mark.parametrize("stdout", [b"not json", b'{}', b'{"predictions":[]}', b'{"predictions":[{"score":Infinity}]}'])
def test_invalid_worker_output_is_never_forwarded_to_clients(stdout):
    result = subprocess.CompletedProcess([], 0, stdout=stdout, stderr=b"private synthetic model details")
    with patch("plant_recognition.runner.subprocess.run", return_value=result):
        with pytest.raises(RecognitionError) as error:
            predict_topk(BytesIO(photo()))
    assert error.value.status_code == 503
    assert "private" not in str(error.value.detail)


def test_real_worker_accepts_valid_photo_and_returns_bounded_results():
    rows = predict_topk(BytesIO(photo()), topk=3)
    assert len(rows) == 3
    assert all(0 <= row["score"] <= 1 for row in rows)
    assert all(len(row["latin"]) <= 256 for row in rows)
    assert [row["score"] for row in rows] == sorted((row["score"] for row in rows), reverse=True)
