"""개발 데이터로 TF-IDF 모델 생성. 최종 평가 데이터는 학습하지 않는다."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
from importlib.metadata import version
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from app.normalize import normalize
from app.tfidf_filter import DEFAULT_MODEL, FORMAT_VERSION, ROOT, _dependencies, preprocessing_fingerprint


def load_training_rows(path: str | Path) -> list[dict]:
    path = Path(path).resolve()
    # test.csv를 읽기 전에 거부한다. 이름을 바꾼 평가셋도 사용하면 안 된다.
    if path.name.lower() == "test.csv":
        raise ValueError("test.csv는 최종 평가 전용이며 학습에 사용할 수 없습니다.")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"id", "text", "label"} <= set(reader.fieldnames or []):
            raise ValueError("학습 CSV에는 id, text, label 열이 필요합니다.")
        rows = list(reader)
    ids = set()
    for row in rows:
        ident = (row.get("id") or "").strip()
        if not ident or ident in ids:
            raise ValueError(f"빈 ID 또는 중복 ID: {ident!r}")
        ids.add(ident)
        if row.get("label") not in {"정상", "악성"}:
            raise ValueError(f"{ident}: label은 정상 또는 악성이어야 합니다.")
        text = row.get("text") or ""
        if not text.strip():
            raise ValueError(f"{ident}: 빈 text")
        row["normalized"] = normalize(text).normalized_message
        if not row["normalized"].strip():
            raise ValueError(f"{ident}: 정규화 결과가 비어 있습니다.")
    if {row["label"] for row in rows} != {"정상", "악성"}:
        raise ValueError("학습 데이터에 정상/악성 두 클래스가 모두 필요합니다.")
    return rows


def build_model():
    _dependencies()
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    return Pipeline([
        ("tfidf", TfidfVectorizer(analyzer="char", ngram_range=(1, 5),
                                  lowercase=False, sublinear_tf=True)),
        ("classifier", LogisticRegression(class_weight="balanced", max_iter=1000,
                                           random_state=42)),
    ])


def train(data: str | Path, output: str | Path = DEFAULT_MODEL) -> dict:
    output = Path(output).resolve()
    if Path(data).resolve() in {output, output.with_suffix(".metadata.json")}:
        raise ValueError("모델 출력 경로는 학습 CSV와 달라야 합니다.")
    rows = load_training_rows(data)
    joblib, sklearn = _dependencies()
    model = build_model()
    model.fit([row["normalized"] for row in rows], [row["label"] for row in rows])
    metadata = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "training_file": Path(data).name,
        "training_sha256": hashlib.sha256(Path(data).read_bytes()).hexdigest(),
        "training_ids": [row["id"] for row in rows],
        "rows": len(rows),
        "labels": dict(Counter(row["label"] for row in rows)),
        "sklearn_version": sklearn.__version__,
        "python_version": platform.python_version(),
        "dependencies": {name: version(name) for name in ("scikit-learn", "numpy", "scipy", "joblib")},
        "preprocessing_sha256": preprocessing_fingerprint(),
        "features": {"analyzer": "char", "ngram_range": [1, 5], "sublinear_tf": True},
        "threshold": 0.5,
        "evaluation": "학습만 수행. 이 데이터로 측정한 값은 독립 평가 성능이 아님.",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"format_version": FORMAT_VERSION, "metadata": metadata, "model": model}, output)
    output.with_suffix(".metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return metadata


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data/dev.csv")
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args(argv)
    try:
        meta = train(args.data, args.output)
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"학습 완료: {meta['rows']}건 → {args.output}")
    print("학습 데이터 점수는 일반화 성능이 아닙니다. 별도 검증이 필요합니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
