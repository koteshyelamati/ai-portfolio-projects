from app.cli import main
from app.config import Settings
from tests.pdf_utils import make_pdf


def test_ingest_ask_and_list(tmp_path, capsys):
    settings = Settings(store_path=str(tmp_path / "store.json"))
    pdf = tmp_path / "guide.pdf"
    pdf.write_bytes(make_pdf(["AWS Lambda functions time out after 15 minutes."]))

    assert main(["ingest", str(pdf)], settings) == 0
    assert "indexed guide.pdf: 1 pages, 1 chunks" in capsys.readouterr().out

    assert main(["list"], settings) == 0
    assert "guide.pdf\t1 chunks" in capsys.readouterr().out

    assert main(["ask", "When do Lambda functions time out?"], settings) == 0
    out = capsys.readouterr().out
    assert "15 minutes" in out
    assert "[1] guide.pdf p.1" in out


def test_ingest_reports_bad_files(tmp_path, capsys):
    settings = Settings(store_path=str(tmp_path / "store.json"))
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"nope")
    assert main(["ingest", str(bad), str(tmp_path / "missing.pdf")], settings) == 1
    err = capsys.readouterr().err
    assert "skip" in err and "bad.pdf" in err and "missing.pdf" in err


def test_list_empty(tmp_path, capsys):
    assert main(["list"], Settings(store_path=None)) == 0
    assert "no documents indexed" in capsys.readouterr().out
