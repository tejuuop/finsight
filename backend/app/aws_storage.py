import os
from pathlib import Path
from typing import Dict, Optional
import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

LOCAL_ARCHIVE_DIR = Path(__file__).resolve().parents[1] / "data" / "s3_archive"


def get_s3_client():
    """Create a configured boto3 S3 client (supports AWS S3 and S3-compatible endpoints)."""
    region = os.getenv("AWS_REGION", "us-east-1").strip()
    endpoint_url = os.getenv("AWS_S3_ENDPOINT_URL", "").strip() or None
    return boto3.client(
        "s3",
        region_name=region,
        endpoint_url=endpoint_url,
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "").strip(),
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "").strip(),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def archive_filing_to_s3(ticker: str, filename: str, content: str) -> Dict[str, Optional[str]]:
    """Upload raw SEC filing to a private S3 bucket and return a 15-minute pre-signed URL."""
    bucket = os.getenv("AWS_S3_BUCKET", "").strip()
    s3_key = f"sec-filings/{ticker.upper()}/{filename}"

    if bucket and os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"):
        try:
            s3_client = get_s3_client()
            s3_client.put_object(
                Bucket=bucket,
                Key=s3_key,
                Body=content.encode("utf-8"),
                ContentType="text/plain; charset=utf-8",
            )
            presigned_url = s3_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": bucket, "Key": s3_key},
                ExpiresIn=900,
            )
            return {
                "storage": "s3_cloud",
                "uri": f"s3://{bucket}/{s3_key}",
                "presigned_url": presigned_url,
            }
        except (BotoCoreError, ClientError) as exc:
            print(f"S3 upload warning (falling back to local archive): {exc}")

    LOCAL_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    local_path = LOCAL_ARCHIVE_DIR / filename
    local_path.write_text(content, encoding="utf-8")
    return {
        "storage": "local_s3_fallback",
        "uri": str(local_path.name),
        "presigned_url": None,
    }
