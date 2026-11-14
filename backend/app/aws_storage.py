import os
from pathlib import Path
from typing import Dict
import boto3
from botocore.exceptions import BotoCoreError, ClientError

LOCAL_ARCHIVE_DIR = Path(__file__).resolve().parents[1] / "data" / "s3_archive"


def archive_filing_to_s3(ticker: str, filename: str, content: str) -> Dict[str, str]:
    """Archive ingested SEC filing text to AWS S3 (via boto3) with local fallback."""
    bucket = os.getenv("AWS_S3_BUCKET", "").strip()
    region = os.getenv("AWS_REGION", "us-east-1").strip()
    s3_key = f"sec-filings/{ticker.upper()}/{filename}"

    if bucket and os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"):
        try:
            s3_client = boto3.client("s3", region_name=region)
            s3_client.put_object(
                Bucket=bucket,
                Key=s3_key,
                Body=content.encode("utf-8"),
                ContentType="text/plain; charset=utf-8",
            )
            return {"storage": "aws_s3", "uri": f"s3://{bucket}/{s3_key}"}
        except (BotoCoreError, ClientError) as exc:
            print(f"AWS S3 upload warning (falling back to local archive): {exc}")

    # Zero-cost local fallback when AWS credentials are not configured
    LOCAL_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    local_path = LOCAL_ARCHIVE_DIR / filename
    local_path.write_text(content, encoding="utf-8")
    return {"storage": "local_s3_fallback", "uri": str(local_path.name)}
