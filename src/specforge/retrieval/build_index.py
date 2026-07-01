"""Build the prebuilt FAISS index over company standards (build spec §6, §11).

Run once; commit the artifacts. Rebuild only when the source corpus changes.

    python -m specforge.retrieval.build_index            # defaults from config
    python -m specforge.retrieval.build_index --docs company_docs/ --out index/

🔴 Corpus scope: index ONLY the four standards subdirs. The top-level
`_`-prefixed meta files (`_DEMO-CLAIMS.md` = eval answer key, `_SOURCES.md`)
must never be embedded — retrieving the answer key into `context_docs` would
silently corrupt both grounding and the eval. We glob each subdir explicitly,
so `_`-prefixed top-level files are excluded by construction; we also drop any
`_`-prefixed filename defensively.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from langchain_community.vectorstores import FAISS
from langchain_community.vectorstores.utils import DistanceStrategy
from langchain_core.documents import Document

from .. import config
from ..llm import embeddings


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split a leading `--- ... ---` YAML-ish block into a flat dict + body.

    Only simple `key: value` lines are read (enough for `id` / `title`), so we
    avoid a hard PyYAML dependency. Returns ({}, text) when no frontmatter.
    """
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    block = text[3:end].strip("\n")
    body = text[end + 4 :].lstrip("\n")
    meta: dict = {}
    for line in block.splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip().strip("'\"")
    return meta, body


def _first_heading(body: str) -> str:
    for line in body.splitlines():
        if line.startswith("#"):
            return line.lstrip("#").strip()
    return ""


def load_corpus(docs_dir: Path) -> tuple[list[Document], list[Path]]:
    """Load every `.md` under the four standards subdirs as one Document per file.

    Returns (documents, file_paths) — file_paths (sorted) feed the corpus hash.
    """
    files: list[Path] = []
    for subdir in config.CORPUS_SUBDIRS:
        root = docs_dir / subdir
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.md")):
            if path.name.startswith("_"):  # defensive: never index meta files
                continue
            files.append(path)
    files = sorted(files)

    documents: list[Document] = []
    for path in files:
        raw = path.read_text(encoding="utf-8")
        meta, body = _parse_frontmatter(raw)
        std_id = meta.get("id") or path.stem
        title = meta.get("title") or _first_heading(body)
        documents.append(
            Document(
                page_content=raw,  # embed the full file so the standard's *value* stays intact
                metadata={
                    "source": str(path.relative_to(docs_dir)),
                    "id": std_id,
                    "title": title,
                },
            )
        )
    return documents, files


def corpus_sha256(files: list[Path], docs_dir: Path) -> str:
    """Deterministic hash over (relative path, bytes) of every corpus file.

    Covers ONLY the four subdirs — the excluded `_`-prefixed meta files must not
    affect the hash (else editing the answer key would spuriously force a rebuild).
    """
    h = hashlib.sha256()
    for path in sorted(files):
        rel = str(path.relative_to(docs_dir)).encode("utf-8")
        h.update(rel)
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def _pkg_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:  # pragma: no cover - environment dependent
        return "unknown"


def build(docs_dir: Path, out_dir: Path) -> dict:
    """Build + persist the index and its manifest; return the manifest dict."""
    documents, files = load_corpus(docs_dir)
    if not documents:
        raise SystemExit(f"No corpus documents found under {docs_dir} / {config.CORPUS_SUBDIRS}")

    vs = FAISS.from_documents(
        documents,
        embeddings(),
        distance_strategy=DistanceStrategy.EUCLIDEAN_DISTANCE,  # stays on IndexFlatL2
        normalize_L2=config.NORMALIZE_EMBEDDINGS,  # unit-norm ⇒ L2 == cosine-equivalent
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    vs.save_local(str(out_dir), index_name=config.INDEX_NAME)  # writes index.faiss + index.pkl

    manifest = {
        "index_version": config.INDEX_VERSION,
        "build_timestamp": datetime.now(timezone.utc).isoformat(),
        "embedding_model": config.EMBEDDING_MODEL,
        "normalize_embeddings": config.NORMALIZE_EMBEDDINGS,
        "distance_strategy": config.DISTANCE_STRATEGY,
        "normalize_L2": config.NORMALIZE_EMBEDDINGS,
        "source_corpus_sha256": corpus_sha256(files, docs_dir),
        "num_documents": len(documents),
        "langchain_community_version": _pkg_version("langchain-community"),
        "faiss_cpu_version": _pkg_version("faiss-cpu"),
    }
    manifest_path = out_dir / config.INDEX_MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the SpecForge FAISS index.")
    parser.add_argument("--docs", type=Path, default=config.COMPANY_DOCS_DIR,
                        help="Company docs root (defaults to config.COMPANY_DOCS_DIR).")
    parser.add_argument("--out", type=Path, default=config.INDEX_DIR,
                        help="Output index dir (defaults to config.INDEX_DIR).")
    args = parser.parse_args()

    manifest = build(args.docs, args.out)
    print(f"Built index → {args.out}")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
