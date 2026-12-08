"""Print the two sides of a case (pre-decision input only).  Run:  python -m engine.read_case C02"""
import sys

from .decision import load_case

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    case = load_case(sys.argv[1] if len(sys.argv) > 1 else "C02")
    print(f"{case.case_id}  {case.device}\nQuestion: {case.request}")
    for name, text in case.positions.items():
        print(f"{name}: {text}")
    print("Missing:", "; ".join(m.description for m in case.missing_information) or "none listed")
