from datetime import timedelta

from temporalio import workflow

# The workflow sandbox re-imports this module; anything doing real I/O at import
# time has to be passed through rather than re-executed inside the sandbox.
with workflow.unsafe.imports_passed_through():
    from business.activities.download_md import download_md
    from business.activities.download_pdf import download_pdf
    from business.activities.parse_pdf import parse_pdf
    from business.activities.upload_md import upload_md
    from shared.enums.RetryPolicy.ParsingRetryPolicy import ParsingRetryPolicy
    from shared.enums.RetryPolicy.StorageRetryPolicy import StorageRetryPolicy
    from shared.schemas.download_md import DownloadMdInput
    from shared.schemas.download_pdf import DownloadPdfInput
    from shared.schemas.parse_pdf import ParsePdfInput
    from shared.schemas.process_pdf import ProcessPdfInput
    from shared.schemas.process_pdf_result import ProcessPdfResult
    from shared.schemas.upload_md import UploadMdInput

# S3 round trips are quick; a parse of a large PDF is not.
STORAGE_TIMEOUT = timedelta(minutes=1)
PARSE_TIMEOUT = timedelta(minutes=10)


@workflow.defn
class ProcessPdfWorkflow:
    """
    Turns a PDF that is already in the PDF bucket into Markdown.

    The caller uploads the PDF first and passes only the keys, so the document
    itself never travels through the workflow history.

      1. download the PDF onto the worker
      2. parse it into Markdown
      3. upload the Markdown to the parsed bucket
      4. download the Markdown back into the local Markdown folder
    """

    @workflow.run
    async def run(self, payload: ProcessPdfInput) -> ProcessPdfResult:
        workflow.logger.info("[task %s] processing %s -> %s", payload.task_id, payload.pdf_key, payload.md_key)

        fetched = await workflow.execute_activity(
            download_pdf,
            DownloadPdfInput(task_id=payload.task_id, key=payload.pdf_key),
            start_to_close_timeout=STORAGE_TIMEOUT,
            retry_policy=StorageRetryPolicy(),
        )

        parsed = await workflow.execute_activity(
            parse_pdf,
            ParsePdfInput(task_id=payload.task_id, local_path=fetched.local_path),
            start_to_close_timeout=PARSE_TIMEOUT,
            retry_policy=ParsingRetryPolicy(),
        )

        stored_md = await workflow.execute_activity(
            upload_md,
            UploadMdInput(task_id=payload.task_id, markdown=parsed.markdown, key=payload.md_key),
            start_to_close_timeout=STORAGE_TIMEOUT,
            retry_policy=StorageRetryPolicy(),
        )

        final = await workflow.execute_activity(
            download_md,
            DownloadMdInput(task_id=payload.task_id, key=payload.md_key),
            start_to_close_timeout=STORAGE_TIMEOUT,
            retry_policy=StorageRetryPolicy(),
        )

        workflow.logger.info("[task %s] finished %s", payload.task_id, payload.md_key)

        return ProcessPdfResult(
            task_id=payload.task_id,
            pdf_bucket=fetched.bucket,
            pdf_key=payload.pdf_key,
            md_bucket=stored_md.bucket,
            md_key=stored_md.key,
            local_pdf=fetched.local_path,
            local_md=final.local_path,
            markdown_characters=len(parsed.markdown),
            workflow_id=workflow.info().workflow_id,
        )
