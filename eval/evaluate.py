"""비교 실험 (담당: B)

같은 테스트셋으로 아래 5가지 방식을 비교합니다.
1. 욕설 사전 단독  2. 정규화 + 사전  3. TF-IDF/FastText(선택)  4. LLM 단독  5. 하이브리드

지표: 정확도, 악성 Precision·Recall·F1, 정상 오탐률, 유형별 감지율,
      평균 처리 시간, LLM 호출 비율, 비용

실행: python -m eval.evaluate --data data/dev.csv
주의: 프롬프트·사전 수정은 dev.csv로만 확인하고, test.csv는 최종 실험에서 한 번만 씁니다.

TODO(B): 구현
"""
import argparse


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="data/dev.csv")
    args = parser.parse_args()
    print(f"[TODO] {args.data} 로 비교 실험 실행")


if __name__ == "__main__":
    main()
