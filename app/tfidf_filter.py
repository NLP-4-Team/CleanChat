"""선택 비교 모델: 정규화 문자열의 글자 TF-IDF + 로지스틱 회귀.

실시간 pipeline에는 자동 연결하지 않는다. 모델은 로컬 학습 스크립트로 생성한다.
joblib은 신뢰하는 로컬 모델 파일만 로드해야 한다.
"""
from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path

from app.normalize import normalize
from app.schemas import FilterResult, NormResult

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = ROOT / "models" / "tfidf.joblib"
FORMAT_VERSION = 1


def preprocessing_fingerprint() -> str:
    """정규화 코드/사전 변경 후 이전 모델을 잘못 사용하는 것을 막는다."""
    digest = hashlib.sha256()
    for path in (ROOT / "app/normalize.py", ROOT / "data/badwords.txt"):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _dependencies():
    try:
        import joblib
        import sklearn
    except ImportError as exc:
        raise RuntimeError(
            "TF-IDF 의존성 없음: python -m pip install -r requirements-tfidf.txt"
        ) from exc
    return joblib, sklearn


@lru_cache(maxsize=2)
def _load_cached(path: str, mtime_ns: int, size: int, fingerprint: str):
    joblib, sklearn = _dependencies()
    bundle = joblib.load(path)
    if not isinstance(bundle, dict) or bundle.get("format_version") != FORMAT_VERSION:
        raise ValueError("지원하지 않는 TF-IDF 모델 형식입니다. 다시 학습하세요.")
    meta = bundle.get("metadata", {})
    if meta.get("sklearn_version") != sklearn.__version__:
        raise ValueError("학습/실행 scikit-learn 버전이 다릅니다. 같은 환경에서 다시 학습하세요.")
    if meta.get("preprocessing_sha256") != fingerprint:
        raise ValueError("정규화 코드 또는 욕설 사전이 바뀌었습니다. TF-IDF를 다시 학습하세요.")
    model = bundle.get("model")
    if set(getattr(model, "classes_", [])) != {"정상", "악성"}:
        raise ValueError("TF-IDF 모델에 정상/악성 클래스가 없습니다.")
    return model


def load_model(model_path: str | Path | None = None):
    path = Path(model_path or os.environ.get("TFIDF_MODEL_PATH") or DEFAULT_MODEL).resolve()
    if not path.is_file():
        raise FileNotFoundError(
            f"TF-IDF 모델 없음: {path}. python -m scripts.train_tfidf 를 먼저 실행하세요."
        )
    stat = path.stat()
    return _load_cached(str(path), stat.st_mtime_ns, stat.st_size, preprocessing_fingerprint())


def clear_model_cache() -> None:
    _load_cached.cache_clear()


def tfidf_filter(norm: NormResult, *, model_path: str | Path | None = None) -> FilterResult:
    """score는 모델의 악성 예측 확률이며 보정된 위험도는 아니다. HOLD는 없다."""
    model = load_model(model_path)
    if not norm.normalized_message.strip():
        return FilterResult(decision="PASS", score=0.0, matched=[])
    probabilities = model.predict_proba([norm.normalized_message])[0]
    score = float(probabilities[list(model.classes_).index("악성")])
    return FilterResult(decision="BLOCK" if score >= 0.5 else "PASS", score=score, matched=[])


def predict(text: str) -> FilterResult:
    """B의 eval.evaluate용 어댑터. 학습과 동일하게 정규화한 뒤 예측한다."""
    return tfidf_filter(normalize(text))
