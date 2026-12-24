from temporalio import activity

from data.storage.s3 import download_s3_file
from shared.config import get_setting
from shared.schemas.download_md import DownloadMdInput, DownloadMdOutput


@activity.defn
async def download_md(payload: DownloadMdInput) -> DownloadMdOutput:
    """Downloads Markdown from the parsed bucket into the local Markdown folder."""
    settings = get_setting()

    activity.logger.info("[task %s] downloading markdown %s/%s", payload.task_id, settings.s3_parsed_mds, payload.key)

    try:
        local_path = download_s3_file(settings.s3_parsed_mds, payload.key, settings.temp_md_path)
    except Exception:
        activity.logger.exception("[task %s] failed to download markdown %s", payload.task_id, payload.key)
        raise

    activity.logger.info("[task %s] downloaded markdown to %s", payload.task_id, local_path)

    return DownloadMdOutput(bucket=settings.s3_parsed_mds, local_path=str(local_path))
