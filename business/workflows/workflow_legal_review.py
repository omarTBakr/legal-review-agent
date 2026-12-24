import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError, is_cancelled_exception

# The workflow sandbox re-imports this module; anything doing real I/O at import
# time has to be passed through rather than re-executed inside the sandbox.
with workflow.unsafe.imports_passed_through():
    from business.activities.analyze_batch import analyze_batch
    from business.activities.cleanup_scratch import cleanup_scratch
    from business.activities.download_pdf import download_pdf
    from business.activities.human_followup import human_followup
    from business.activities.index_document import index_document
    from business.activities.merge_advice import merge_advice
    from business.activities.second_look import second_look
    from business.activities.send_report import send_report
    from business.activities.split_pages import split_pages
    from business.activities.upload_advice import upload_advice
    from shared.enums.RetryPolicy.LLMRetryPolicy import LLMRetryPolicy
    from shared.enums.RetryPolicy.ParsingRetryPolicy import ParsingRetryPolicy
    from shared.enums.RetryPolicy.StorageRetryPolicy import StorageRetryPolicy
    from shared.enums.RetryPolicy.StrictRetryPolicy import StrictRetryPolicy
    from shared.enums.ReviewDecision import ReviewDecision
    from shared.enums.TaskStatus import TaskStatus
    from shared.schemas.analyze_batch import AnalyzeBatchInput
    from shared.schemas.cleanup_scratch import CleanupScratchInput
    from shared.schemas.download_pdf import DownloadPdfInput
    from shared.schemas.human_followup import HumanFollowupInput
    from shared.schemas.index_document import IndexDocumentInput
    from shared.schemas.legal_advice import LegalAdvice
    from shared.schemas.legal_review import DocumentAdvice, LegalReviewInput, LegalReviewResult
    from shared.schemas.merge_advice import MergeAdviceInput
    from shared.schemas.second_look import SecondLookInput
    from shared.schemas.send_report import SendReportInput
    from shared.schemas.split_pages import SplitPagesInput, SplitPagesOutput
    from shared.schemas.upload_advice import UploadAdviceInput

STORAGE_TIMEOUT = timedelta(minutes=1)
# embedding a contract of several hundred clauses on a busy GPU takes minutes
INDEX_TIMEOUT = timedelta(minutes=10)
SPLIT_TIMEOUT = timedelta(minutes=10)
# reading a part and then correcting its citations: several calls, one after the other
READ_TIMEOUT = timedelta(minutes=60)
# longer than OLLAMA_TIMEOUT_SECONDS, so a slow local model fails with its own error
LLM_TIMEOUT = timedelta(minutes=20)
# several model calls, four at a time
SECOND_LOOK_TIMEOUT = timedelta(minutes=90)
EMAIL_TIMEOUT = timedelta(minutes=2)
# batches of one document sent to the model together
PARALLEL_BATCHES = 4


@workflow.defn
class LegalReviewWorkflow:
    """
    Reviews several PDFs for legal risk, pausing for a human when the model
    asks a question it cannot answer from the document.

    At most `max_concurrent_pdfs` documents are in flight at once. The limit
    lives here rather than in worker configuration, so it holds however many
    worker processes are running. A document waiting on a human is not in
    flight: it gives its slot back for the wait.
    """

    def __init__(self) -> None:
        # pdf_key -> the question the model raised
        self._pending: dict[str, str] = {}
        # pdf_key -> the human's answer
        self._answers: dict[str, str] = {}
        # pdf_key -> where each document has got to
        self._progress: dict[str, str] = {}
        # pdf_key -> finished advice, in the order documents finished
        self._finished: dict[str, DocumentAdvice] = {}
        # pdf_key -> why a document could not be reviewed
        self._failures: dict[str, ActivityError] = {}
        # model calls in flight across all documents; sized when the run starts
        self._calls = asyncio.Semaphore(1)

    @workflow.run
    async def run(self, payload: LegalReviewInput) -> LegalReviewResult:
        workflow.logger.info("[task %s] reviewing %d document(s)", payload.task_id, len(payload.pdf_keys))

        limit = max(1, payload.max_concurrent_pdfs)
        # asyncio primitives are deterministic under Temporal's event loop
        gate = asyncio.Semaphore(limit)
        self._calls = asyncio.Semaphore(limit)

        for pdf_key in payload.pdf_keys:
            self._progress[pdf_key] = TaskStatus.PROCESSING.value

        documents = await asyncio.gather(*(self._review_one(payload, key, gate) for key in payload.pdf_keys))

        if self._failures and len(self._failures) == len(documents):
            # nothing was reviewed, which is a failed review and not a finished one
            raise next(iter(self._failures.values()))

        workflow.logger.info("[task %s] finished %d document(s)", payload.task_id, len(documents))

        await self._email_report(payload, list(documents))

        return LegalReviewResult(task_id=payload.task_id, documents=list(documents))

    async def _email_report(self, payload: LegalReviewInput, documents: list[DocumentAdvice]) -> None:
        """
        Emails the finished review, when an address was given.

        A review that was completed but could not be emailed is still a
        completed review: the advice is in the bucket and the API serves it.
        Failing the workflow here would throw that away over a mail server, so
        the failure is logged and swallowed once Temporal's retries are spent.
        """
        if not payload.report_email:
            return

        try:
            result = await workflow.execute_activity(
                send_report,
                SendReportInput(
                    task_id=payload.task_id,
                    recipient=payload.report_email,
                    documents=documents,
                    project_name=payload.project_name,
                ),
                start_to_close_timeout=EMAIL_TIMEOUT,
                retry_policy=StorageRetryPolicy(),
            )
        except ActivityError:
            workflow.logger.exception("[task %s] the report could not be emailed", payload.task_id)
            return

        if not result.sent:
            workflow.logger.warning("[task %s] report not emailed: %s", payload.task_id, result.reason)

    async def _review_one(self, payload: LegalReviewInput, pdf_key: str, gate: asyncio.Semaphore) -> DocumentAdvice:
        local_files: list[str] = []

        try:
            return await self._review(payload, pdf_key, gate, local_files)
        except ActivityError as exc:
            # one unreadable PDF must not cost the others their review; behind a
            # patch because the run used to end here
            if is_cancelled_exception(exc) or not workflow.patched("keep-going-v1"):
                raise
            return self._failed(payload, pdf_key, exc)
        finally:
            # whether it succeeded, failed or timed out, the scratch copies go:
            # the bucket has the document, the worker's disk only had it to parse
            await self._cleanup(payload, pdf_key, local_files)

    def _failed(self, payload: LegalReviewInput, pdf_key: str, exc: ActivityError) -> DocumentAdvice:
        """Records a document that could not be reviewed, and why, in place of its advice."""
        reason = str(exc.cause or exc)
        workflow.logger.error("[task %s] %s could not be reviewed: %s", payload.task_id, pdf_key, reason)

        document = DocumentAdvice(pdf_key=pdf_key, advice=LegalAdvice(summary="", error=reason))
        self._failures[pdf_key] = exc
        self._finished[pdf_key] = document
        self._progress[pdf_key] = TaskStatus.FAILED.value

        return document

    async def _cleanup(self, payload: LegalReviewInput, pdf_key: str, paths: list[str]) -> None:
        """
        Removes the local copies once a document is done with them.

        Behind a patch because it adds an activity to the run: a review that
        started before this change has no such step in its history, and
        replaying it against unpatched code would diverge and kill a workflow
        that may have been waiting on a human for an hour.
        """
        if not paths or not workflow.patched("cleanup-scratch-v1"):
            return

        try:
            await workflow.execute_activity(
                cleanup_scratch,
                CleanupScratchInput(task_id=payload.task_id, pdf_key=pdf_key, paths=paths),
                start_to_close_timeout=STORAGE_TIMEOUT,
                retry_policy=StrictRetryPolicy(),
            )
        except ActivityError:
            # a review that produced its advice must not fail over a file
            workflow.logger.warning("[task %s] could not clean up after %s", payload.task_id, pdf_key)

    async def _review(
        self, payload: LegalReviewInput, pdf_key: str, gate: asyncio.Semaphore, local_files: list[str]
    ) -> DocumentAdvice:
        async with gate:
            fetched = await workflow.execute_activity(
                download_pdf,
                DownloadPdfInput(task_id=payload.task_id, key=pdf_key, bucket=payload.bucket),
                start_to_close_timeout=STORAGE_TIMEOUT,
                retry_policy=StorageRetryPolicy(),
            )

            local_files.append(fetched.local_path)

            split = await workflow.execute_activity(
                split_pages,
                SplitPagesInput(
                    task_id=payload.task_id,
                    pdf_key=pdf_key,
                    local_pdf=fetched.local_path,
                    pages_per_batch=payload.pages_per_batch,
                    md_bucket=payload.bucket,
                    text_in_bucket=workflow.patched("text-in-bucket-v1"),
                ),
                start_to_close_timeout=SPLIT_TIMEOUT,
                retry_policy=ParsingRetryPolicy(),
            )

            # beside the review, not after it: by the time there is advice to ask
            # about, the document can be searched
            indexing = asyncio.create_task(self._index(payload, pdf_key))

            advice = await self._advise(payload, pdf_key, split)
            advice = await self._look_again(payload, pdf_key, split.md_key, advice)

        if advice.needs_human:
            # waiting on a person is not work, so the slot is given back for the
            # wait; otherwise two open questions would stall every other document
            answer = await self._wait_for_answer(payload, pdf_key, advice.question)

            if answer is None:
                # a timeout must not lose the work already done, so the draft
                # is kept, flagged, rather than discarded
                advice.review_decision = ReviewDecision.UNREVIEWED_TIMEOUT
            else:
                async with gate:
                    advice = await self._revise(payload, pdf_key, advice, answer)

        stored = await workflow.execute_activity(
            upload_advice,
            UploadAdviceInput(task_id=payload.task_id, pdf_key=pdf_key, advice=advice, bucket=payload.bucket),
            start_to_close_timeout=STORAGE_TIMEOUT,
            retry_policy=StorageRetryPolicy(),
        )
        advice.s3_path = stored.s3_path

        document = DocumentAdvice(pdf_key=pdf_key, advice=advice)
        # published the moment it exists, so nobody waits for the slowest document
        self._finished[pdf_key] = document
        self._progress[pdf_key] = TaskStatus.COMPLETED.value

        await indexing

        return document

    async def _index(self, payload: LegalReviewInput, pdf_key: str) -> None:
        """
        Makes a project's document searchable for the chat.

        Only a project has a chat, and only its keys carry a folder. Behind a
        patch because it adds an activity to the run.
        """
        if "/" not in pdf_key or not payload.bucket or not workflow.patched("index-document-v1"):
            return

        try:
            await workflow.execute_activity(
                index_document,
                IndexDocumentInput(task_id=payload.task_id, pdf_key=pdf_key),
                start_to_close_timeout=INDEX_TIMEOUT,
                retry_policy=StrictRetryPolicy(),
            )
        except ActivityError:
            # the first question about it will index it instead
            workflow.logger.warning("[task %s] could not index %s", payload.task_id, pdf_key)

    async def _look_again(self, payload: LegalReviewInput, pdf_key: str, md_key: str, advice: LegalAdvice) -> LegalAdvice:
        """
        Asks once more about the clauses no risk was quoted from.

        Needs the stored text. A failure leaves the first reading as it is: it
        is a complete review, and this only adds to it.
        """
        if not md_key or not workflow.patched("second-look-v1"):
            return advice

        try:
            async with self._calls:
                looked = await workflow.execute_activity(
                    second_look,
                    SecondLookInput(
                        task_id=payload.task_id, pdf_key=pdf_key, advice=advice, md_key=md_key, md_bucket=payload.bucket
                    ),
                    start_to_close_timeout=SECOND_LOOK_TIMEOUT,
                    retry_policy=LLMRetryPolicy(),
                )
        except ActivityError as exc:
            if is_cancelled_exception(exc):
                raise
            workflow.logger.warning("[task %s] no second look at %s: %s", payload.task_id, pdf_key, exc.cause)
            return advice

        return looked.advice

    async def _advise(self, payload: LegalReviewInput, pdf_key: str, split: SplitPagesOutput) -> LegalAdvice:
        """
        One LLM call per batch, a few at a time, then a merge.

        Behind a patch because it changes the order of the run: a review that
        started when batches ran one by one is replayed one by one.

        `max_concurrent_pdfs` also caps the model calls of the whole run, so ten
        long documents do not become forty calls at the same moment.

        A batch that keeps failing is left out and its pages are named in the
        advice, unless every batch failed.
        """
        batches = split.batches
        failures: list[ActivityError] = []
        at_once = PARALLEL_BATCHES if workflow.patched("parallel-batches-v1") else 1
        gate = asyncio.Semaphore(at_once)

        async def analyse(batch) -> LegalAdvice | None:
            try:
                async with gate, self._calls:
                    analysed = await workflow.execute_activity(
                        analyze_batch,
                        AnalyzeBatchInput(
                            task_id=payload.task_id,
                            pdf_key=pdf_key,
                            batch=batch,
                            batch_count=len(batches),
                            # a batch that carries its own text needs no other
                            md_key="" if batch.markdown else split.md_key,
                            md_bucket=payload.bucket,
                        ),
                        start_to_close_timeout=READ_TIMEOUT,
                        retry_policy=LLMRetryPolicy(),
                    )
            except ActivityError as exc:
                if is_cancelled_exception(exc) or not workflow.patched("keep-going-v1"):
                    raise
                failures.append(exc)
                return None
            return analysed.advice

        # gather keeps the document's order, whichever batch finishes first
        answers = await asyncio.gather(*(analyse(batch) for batch in batches))
        parts = [answer for answer in answers if answer is not None]
        unread = [batch.label for batch, answer in zip(batches, answers, strict=True) if answer is None]
        if failures and not parts:
            raise failures[0]

        merged = await workflow.execute_activity(
            merge_advice,
            MergeAdviceInput(task_id=payload.task_id, pdf_key=pdf_key, parts=parts),
            start_to_close_timeout=LLM_TIMEOUT,
            retry_policy=LLMRetryPolicy(),
        )

        merged.advice.unread_pages = unread

        return merged.advice

    async def _wait_for_answer(self, payload: LegalReviewInput, pdf_key: str, question: str) -> str | None:
        """
        Blocks this document until somebody answers, or the wait runs out.

        Returns the answer, or None when nobody replied in time. Called without
        a concurrency slot, so the other documents keep moving meanwhile.
        """
        self._pending[pdf_key] = question
        self._progress[pdf_key] = TaskStatus.AWAITING_HUMAN.value

        workflow.logger.info("[task %s] %s is waiting on a human: %s", payload.task_id, pdf_key, question)

        try:
            await workflow.wait_condition(
                lambda: pdf_key in self._answers,
                timeout=timedelta(seconds=payload.human_input_timeout_seconds),
            )
        except TimeoutError:
            workflow.logger.warning("[task %s] nobody answered for %s; continuing unreviewed", payload.task_id, pdf_key)
            return None
        finally:
            self._pending.pop(pdf_key, None)
            self._progress[pdf_key] = TaskStatus.PROCESSING.value

        return self._answers[pdf_key]

    async def _revise(self, payload: LegalReviewInput, pdf_key: str, advice: LegalAdvice, answer: str) -> LegalAdvice:
        """Asks the model to revise its draft in light of the human's answer."""
        revised = await workflow.execute_activity(
            human_followup,
            HumanFollowupInput(
                task_id=payload.task_id,
                pdf_key=pdf_key,
                advice=advice,
                question=advice.question,
                answer=answer,
            ),
            start_to_close_timeout=LLM_TIMEOUT,
            retry_policy=LLMRetryPolicy(),
        )

        # the model rewrites the draft; what the draft does not cover is not its to change
        revised.advice.malformed_risks = advice.malformed_risks
        revised.advice.unread_pages = advice.unread_pages
        revised.advice.missing_attachments = advice.missing_attachments

        return revised.advice

    @workflow.signal
    def human_response(self, pdf_key: str, answer: str) -> None:
        """Delivers a human's answer. Unknown keys are ignored, not an error."""
        workflow.logger.info("received an answer for %s", pdf_key)
        self._answers[pdf_key] = answer

    @workflow.query
    def pending_questions(self) -> list[dict]:
        """What the workflow is currently waiting to be told."""
        return [{"pdf_key": key, "question": question} for key, question in self._pending.items()]

    @workflow.query
    def progress(self) -> dict:
        """Where each document has got to."""
        return dict(self._progress)

    @workflow.query
    def finished_documents(self) -> list[DocumentAdvice]:
        """
        Advice for every document done so far, in the order they finished.

        The run's result only exists once every document is done; this is how
        a caller reads the first ones while the rest are still in flight.
        """
        return list(self._finished.values())
