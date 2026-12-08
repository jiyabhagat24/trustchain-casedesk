"""Save the full wording of each downloaded rule, page by page, so the rules can be searched and quoted.

    python -m engine.ruletext        reads data/rules/<policy file name>.pdf, writes the .json beside it

Pages with no text inside the PDF are read by OCR, which can misread letters and figures: the saved method says so,
and the page image is what counts.
"""
import json

from . import ROOT, local

PAGES = {"GFR-2017-RULE-149": range(41, 44)}  # a 195-page book; only the saved rule's pages
folder = ROOT / "data" / "rules"


def main():
    for path in sorted((ROOT / "data" / "policies").glob("*.json")):
        pdf, out = folder / f"{path.stem}.pdf", folder / f"{path.stem}.json"
        if not pdf.exists() or out.exists():
            continue
        policy = json.loads(path.read_text(encoding="utf-8"))
        wanted = PAGES.get(policy["id"]) or range(1, local.page_count(pdf) + 1)
        pages = []
        for number in wanted:
            read = local.read_page(pdf, number)
            pages.append({"page": number, "method": read["method"], "lines": [b["text"] for b in read["blocks"]]})
            print(policy["id"], number, read["method"], sum(map(len, pages[-1]["lines"])), flush=True)
        out.write_text(json.dumps({"id": policy["id"], "pages": pages}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
