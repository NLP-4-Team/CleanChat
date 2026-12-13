"""모델 학습/저장 계약 검증. 실제 성능 평가는 별도로 수행한다."""
import csv

import pytest

pytest.importorskip("sklearn")
import joblib

from app.normalize import normalize
from app import tfidf_filter as tf
from scripts.train_tfidf import build_model, load_training_rows, train


def write_data(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "text", "label"])
        writer.writerows(rows)
    return path


@pytest.fixture
def trained(tmp_path, monkeypatch):
    data = write_data(tmp_path / "train.csv", [
        ("N1", "용 먹자", "정상"), ("N2", "수고했어", "정상"),
        ("B1", "씨발", "악성"), ("B2", "병신", "악성"),
    ])
    path = tmp_path / "model.joblib"
    train(data, path)
    monkeypatch.setenv("TFIDF_MODEL_PATH", str(path))
    tf.clear_model_cache()
    yield path
    tf.clear_model_cache()


def test_saved_model_matches_in_memory(trained):
    bundle = joblib.load(trained)
    norm = normalize("씨1발")
    expected = bundle["model"].predict_proba([norm.normalized_message])[0]
    index = list(bundle["model"].classes_).index("악성")
    result = tf.tfidf_filter(norm)
    assert result.score == pytest.approx(expected[index])
    tf.clear_model_cache()
    assert tf.predict("씨1발") == result
    assert result.matched == []
    assert result.decision == ("BLOCK" if result.score >= 0.5 else "PASS")


def test_empty_input_is_pass(trained):
    assert tf.predict("  ").decision == "PASS"
    assert tf.predict("").score == 0.0


def test_model_missing_is_not_silent_pass(tmp_path):
    with pytest.raises(FileNotFoundError, match="학습|train_tfidf"):
        tf.tfidf_filter(normalize("안녕"), model_path=tmp_path / "missing.joblib")


def test_metadata_is_saved(trained):
    import json
    meta = json.loads(trained.with_suffix(".metadata.json").read_text(encoding="utf-8"))
    assert meta["rows"] == 4
    assert meta["labels"] == {"정상": 2, "악성": 2}
    assert len(meta["training_sha256"]) == 64
    assert meta["preprocessing_sha256"] == tf.preprocessing_fingerprint()


@pytest.mark.parametrize("key,value", [
    ("sklearn_version", "0.0"), ("preprocessing_sha256", "outdated"),
])
def test_incompatible_model_rejected(trained, key, value):
    bundle = joblib.load(trained)
    bundle["metadata"][key] = value
    joblib.dump(bundle, trained)
    with pytest.raises(ValueError, match="다시 학습"):
        tf.load_model(trained)


@pytest.mark.parametrize("rows", [
    [], [("A", "안녕", "정상")],
    [("A", "안녕", "정상"), ("A", "욕설", "악성")],
    [("A", " ", "정상"), ("B", "욕설", "악성")],
    [("A", "안녕", "오류"), ("B", "욕설", "악성")],
])
def test_invalid_training_data_rejected(tmp_path, rows):
    with pytest.raises(ValueError):
        load_training_rows(write_data(tmp_path / "train.csv", rows))


def test_final_data_rejected_before_read(tmp_path):
    # 파일이 없어도 FileNotFoundError보다 평가 데이터 사용 거부가 먼저여야 한다.
    with pytest.raises(ValueError, match="평가 전용"):
        load_training_rows(tmp_path / "test.csv")


def test_same_text_different_context_labels_preserved(tmp_path):
    rows = load_training_rows(write_data(tmp_path / "train.csv", [
        ("N", "잘한다", "정상"), ("B", "잘한다", "악성")]))
    assert len(rows) == 2
    assert rows[0]["normalized"] == rows[1]["normalized"]


def test_vectorizer_is_character_based():
    params = build_model().named_steps["tfidf"].get_params()
    assert params["analyzer"] == "char"
    assert params["ngram_range"] == (1, 5)


def test_evaluator_adapter_works(trained):
    from eval.evaluate import Row, _load_tfidf, make_tfidf_predictor
    row = Row(id="X", user_id="탑", team="아군", text="씨1발", context=[], label="악성", type="우회표현")
    result = make_tfidf_predictor(_load_tfidf())(row)
    expected = tf.predict(row.text)
    assert result.decision == expected.decision
    assert result.pred == ("악성" if expected.decision == "BLOCK" else "정상")
    assert result.llm_called is False
