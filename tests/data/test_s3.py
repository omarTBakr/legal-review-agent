import pytest

from data.storage.s3 import download_s3_file, get_s3_client, upload_s3_file


def test_get_s3_client_is_a_singleton(settings):
    assert get_s3_client() is get_s3_client()


def test_upload_bytes(s3):
    key = upload_s3_file(b"hello", "test-pdfs", "greeting.txt")

    assert key == "greeting.txt"
    assert s3.objects[("test-pdfs", "greeting.txt")] == b"hello"


def test_upload_a_file_from_disk(s3, tmp_path):
    source = tmp_path / "note.md"
    source.write_text("# heading")

    upload_s3_file(source, "test-mds", "note.md")

    assert s3.objects[("test-mds", "note.md")] == b"# heading"


def test_upload_a_missing_file_raises(s3, tmp_path):
    with pytest.raises(FileNotFoundError):
        upload_s3_file(tmp_path / "nope.pdf", "test-pdfs", "nope.pdf")


def test_download_to_an_explicit_path(s3, tmp_path):
    s3.objects[("test-mds", "note.md")] = b"# downloaded"
    destination = tmp_path / "out" / "renamed.md"

    result = download_s3_file("test-mds", "note.md", destination)

    assert result == destination
    assert destination.read_text() == "# downloaded"


def test_download_into_a_directory_keeps_the_key_name(s3, tmp_path):
    s3.objects[("test-mds", "note.md")] = b"# downloaded"

    result = download_s3_file("test-mds", "note.md", tmp_path)

    assert result == tmp_path / "note.md"
    assert result.read_text() == "# downloaded"


def test_download_creates_missing_parent_directories(s3, tmp_path):
    s3.objects[("test-mds", "note.md")] = b"x"
    destination = tmp_path / "deeply" / "nested" / "note.md"

    download_s3_file("test-mds", "note.md", destination)

    assert destination.is_file()
