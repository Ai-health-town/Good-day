"""Private, branch-scoped Neon Object Storage. Credentials never enter records."""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import re
from functools import lru_cache
from urllib.parse import urlsplit
from urllib.parse import quote

from workspace import WorkspaceError
from file_policy import CACHEABLE_ORIGINAL, DIRECT_DOWNLOAD_MIN


def neon_host(value):
    value = str(value or "").strip().rstrip("/")
    url = urlsplit(value)
    try:
        port = url.port
    except ValueError:
        raise WorkspaceError("عنوان Neon غير صالح.") from None
    if (url.scheme != "https" or not url.hostname or not url.hostname.endswith(".neon.tech")
            or url.username or url.password or port not in (None, 443)
            or url.path or url.query or url.fragment):
        raise WorkspaceError("انسخ عنوان الخدمة الأساسي HTTPS من Neon Connect دون أي مسار أو مفاتيح.")
    return value


def validate_object(ref):
    if not isinstance(ref, dict) or set(ref) != {"version", "endpoint", "bucket", "key", "sha256", "size"}:
        raise WorkspaceError("مرجع الملف السحابي غير صالح.")
    neon_host(ref["endpoint"])
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", str(ref["bucket"])):
        raise WorkspaceError("اسم مخزن الملفات غير صالح.")
    digest = ref["sha256"]
    if (ref["version"] != 1 or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or ref["key"] != "gday/v1/" + digest
            or type(ref["size"]) is not int or ref["size"] < 0):
        raise WorkspaceError("بصمة الملف السحابي أو حجمه غير صالح.")
    return ref


class NeonStorage:
    def __init__(self, endpoint, bucket, access_key, secret_key, region, client=None):
        self.endpoint = neon_host(endpoint)
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", str(bucket)):
            raise WorkspaceError("اسم مخزن الملفات غير صالح.")
        self.bucket = bucket
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("s3", endpoint_url=self.endpoint, region_name=region,
                aws_access_key_id=access_key, aws_secret_access_key=secret_key,
                config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                    retries={"total_max_attempts": 1}, connect_timeout=10, read_timeout=30))
        self.client = client
        # Cache only small immutable originals. A large download must never
        # pin several full-size files in the process-wide cache.
        self._download_cached = lru_cache(maxsize=4)(self._download)

    def check(self):
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except Exception:
            raise WorkspaceError("تعذر الوصول إلى مخزن الملفات. تحقق من المنطقة واسم المخزن وصلاحية storage:read/write.") from None

    def externalize(self, record, *, raw=None):
        result = copy.deepcopy(record)
        if raw is None:
            if not result.get("blob"):
                return result
            try:
                raw = base64.b64decode(result["blob"], validate=True)
            except (ValueError, TypeError):
                raise WorkspaceError("الملف الأصلي غير صالح.") from None
        digest = hashlib.sha256(raw).hexdigest()
        key = "gday/v1/" + digest
        try:
            extra = {"ContentType": "application/octet-stream", "Metadata": {"sha256": digest}}
            if len(raw) >= DIRECT_DOWNLOAD_MIN:
                from boto3.s3.transfer import TransferConfig
                # Managed multipart transfers retry parts independently, with
                # bounded concurrency instead of one enormous request.
                self.client.upload_fileobj(io.BytesIO(raw), self.bucket, key, ExtraArgs=extra,
                    Config=TransferConfig(multipart_threshold=DIRECT_DOWNLOAD_MIN,
                                          multipart_chunksize=8 * 1024 * 1024, max_concurrency=2))
            else:
                self.client.put_object(Bucket=self.bucket, Key=key, Body=raw, **extra)
        except Exception:
            raise WorkspaceError("لم ينجح رفع الملف إلى Neon؛ لم يُحفظ رابط بديل لملف ناقص. أعد المحاولة بعد فحص الاتصال.") from None
        result["object"] = {"version": 1, "endpoint": self.endpoint, "bucket": self.bucket,
                            "key": key, "sha256": digest, "size": len(raw)}
        result.pop("blob", None)
        return result

    def _check_reference(self, ref):
        validate_object(ref)
        if ref["endpoint"] != self.endpoint or ref["bucket"] != self.bucket:
            raise WorkspaceError("هذا الأصل مرتبط بمخزن مختلف. أعد إعداد مخزنه الأصلي أو استورد نسخة تشمل الأصول.")

    def download_url(self, ref, filename):
        """Five-minute private GET; originals bypass Streamlit's RAM on download."""
        self._check_reference(ref)
        filename = str(filename).replace("\\", "/").split("/")[-1]
        try:
            return self.client.generate_presigned_url("get_object", Params={
                "Bucket": self.bucket, "Key": ref["key"],
                "ResponseContentType": "application/octet-stream",
                "ResponseContentDisposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
            }, ExpiresIn=300)
        except Exception:
            raise WorkspaceError("تعذر تجهيز رابط التنزيل. أعد فتح الملف للمحاولة مجددًا.") from None

    def download(self, ref):
        self._check_reference(ref)
        if ref["size"] > CACHEABLE_ORIGINAL:
            return self._download(ref["sha256"], ref["size"])
        return self._download_cached(ref["sha256"], ref["size"])

    def _download(self, digest, size):
        try:
            response = self.client.get_object(Bucket=self.bucket, Key="gday/v1/" + digest)
            stream = response["Body"]
            try:
                # Read the declared length, then one byte to detect trailing
                # data. Never silently truncate a file at the old 8 MiB cap.
                raw = stream.read(size + 1)
            finally:
                stream.close()
        except Exception:
            raise WorkspaceError("تعذر تنزيل الملف من Neon. تحقق من الاتصال وبقاء الأصل في المخزن.") from None
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
            raise WorkspaceError("فشل التحقق من سلامة الملف الأصلي.")
        return raw


STORAGE_KEYS = ("AWS_ENDPOINT_URL_S3", "NEON_STORAGE_BUCKET", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_REGION")


def storage_from_settings(setting):
    values = [str(setting(k, "")).strip() for k in STORAGE_KEYS]
    if not any(values):
        return None, "لم يُفعّل التخزين المنفصل؛ تبقى الملفات الصغيرة محفوظة في قاعدة البيانات."
    if not all(values) or any(v.startswith(("REPLACE", "YOUR_", "https://YOUR_")) for v in values):
        return None, "إعدادات تخزين الملفات غير مكتملة في Secrets."
    try:
        return NeonStorage(*values), ""
    except WorkspaceError as exc:
        return None, str(exc)

