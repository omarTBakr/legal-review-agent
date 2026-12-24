"""The script that writes passwords must never replace one that is in use."""

import stat

from scripts.setup_langfuse import main, read


def test_both_files_agree_on_the_keys(tmp_path):
    (tmp_path / "observability").mkdir()
    (tmp_path / ".env").write_text('OPENROUTER_API_KEY="keep me"\nLANGFUSE_PUBLIC_KEY=\n')

    main(tmp_path)

    containers, project = read(tmp_path / "observability" / ".env"), read(tmp_path / ".env")
    assert project["OPENROUTER_API_KEY"] == "keep me"
    assert project["LANGFUSE_ENABLED"] == "true"
    assert project["LANGFUSE_PUBLIC_KEY"] == containers["PROJECT_PUBLIC_KEY"] != ""
    assert project["LANGFUSE_SECRET_KEY"] == containers["PROJECT_SECRET_KEY"] != ""
    assert (tmp_path / ".env").read_text().count("LANGFUSE_PUBLIC_KEY=") == 1


def test_a_second_run_changes_nothing(tmp_path):
    (tmp_path / "observability").mkdir()
    main(tmp_path)
    before = [(tmp_path / name).read_text() for name in (".env", "observability/.env")]

    main(tmp_path)

    assert [(tmp_path / name).read_text() for name in (".env", "observability/.env")] == before


def test_nothing_secret_is_printed_or_readable_by_others(tmp_path, capsys):
    (tmp_path / "observability").mkdir()
    main(tmp_path)

    printed = capsys.readouterr().out
    file = tmp_path / "observability" / ".env"
    assert not any(value in printed for key, value in read(file).items() if "PASSWORD" in key or "KEY" in key)
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
