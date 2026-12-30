from app.core.config import settings
from app.core.errors import AppError
from app.storage.base import StorageBackend


class S3Storage(StorageBackend):
    """S3-compatible private storage. Activated only in the approved AWS phase."""

    def __init__(self):
        if not settings.aws_s3_bucket:
            raise AppError(
                503,
                "S3_NOT_CONFIGURED",
                "STORAGE_BACKEND=s3 requires AWS_S3_BUCKET and AWS credentials. "
                "Use STORAGE_BACKEND=local until the AWS integration phase is approved.",
            )
        try:
            import boto3  # lazy import: no AWS dependency required for local development
        except ImportError as exc:
            raise AppError(503, "S3_DEPENDENCY_MISSING", "Install boto3 to use S3 storage.") from exc
        self.bucket = settings.aws_s3_bucket
        self.client = boto3.client("s3", region_name=settings.aws_region)

    def put(self, key: str, data: bytes) -> str:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ServerSideEncryption="AES256")
        return key

    def get(self, key: str) -> bytes:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except Exception as exc:
            raise AppError(404, "FILE_MISSING", "Stored file could not be found.") from exc

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False
