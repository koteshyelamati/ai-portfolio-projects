"""Command-line helpers: index PDFs and ask questions without running the server.

Usage:
    python -m app.cli ingest docs/*.pdf
    python -m app.cli ask "What is the refund policy?"
    python -m app.cli list
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.chain import RAGChain, build_llm
from app.config import Settings
from app.embeddings import build_embeddings
from app.ingest import IngestionError, load_pdf, split_documents
from app.store import DocumentStore


def _store(settings: Settings) -> DocumentStore:
    return DocumentStore(build_embeddings(settings), settings.store_path)


def cmd_ingest(args: argparse.Namespace, settings: Settings) -> int:
    store = _store(settings)
    failures = 0
    for path in map(Path, args.paths):
        try:
            pages = load_pdf(path.read_bytes(), path.name)
        except (OSError, IngestionError) as exc:
            print(f"skip {path}: {exc}", file=sys.stderr)
            failures += 1
            continue
        chunks = split_documents(pages, settings.chunk_size, settings.chunk_overlap)
        store.add(chunks)
        print(f"indexed {path.name}: {len(pages)} pages, {len(chunks)} chunks")
    return 1 if failures else 0


def cmd_ask(args: argparse.Namespace, settings: Settings) -> int:
    chain = RAGChain(_store(settings), llm=build_llm(settings), top_k=settings.top_k, min_score=settings.min_score)
    result = chain.ask(args.question)
    print(result.answer)
    for c in result.citations:
        print(f"  [{c.id}] {c.source} p.{c.page} (score {c.score:.2f})")
    return 0


def cmd_list(args: argparse.Namespace, settings: Settings) -> int:
    sources = _store(settings).sources()
    if not sources:
        print("no documents indexed")
    for name, chunks in sources.items():
        print(f"{name}\t{chunks} chunks")
    return 0


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rag-chatbot")
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest", help="index one or more PDF files")
    ingest.add_argument("paths", nargs="+")
    ingest.set_defaults(func=cmd_ingest)
    ask = sub.add_parser("ask", help="ask a question about indexed PDFs")
    ask.add_argument("question")
    ask.set_defaults(func=cmd_ask)
    sub.add_parser("list", help="list indexed documents").set_defaults(func=cmd_list)

    args = parser.parse_args(argv)
    return args.func(args, settings or Settings.from_env())


if __name__ == "__main__":
    raise SystemExit(main())
