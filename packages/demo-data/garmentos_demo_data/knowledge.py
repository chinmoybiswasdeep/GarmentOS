"""A synthetic factory handbook for document retrieval, and the questions used to score it.

Each document belongs to one department; retrieval must only return documents a role may read. Section ids are
stable, so a question can name the sections that answer it. Questions marked ``answerable: false`` have no answer
in the handbook: a correct system says the evidence is insufficient instead of guessing.

The handbook and the questions were written by the same author. Scores on them show that retrieval works on
this corpus, not how it would do on a real factory's documents.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import NOTICE

# document key -> (title, department, version, [(section id, heading, text)])
HANDBOOK: dict[str, tuple[str, str, str, list[tuple[str, str, str]]]] = {
    "finance-ap": (
        "Accounts payable and invoice matching policy",
        "finance",
        "2.1",
        [
            (
                "fin-1",
                "Three-way matching",
                "Every supplier invoice is matched against its purchase order and the goods received notes before payment. An invoice is payable only when quantity, price and total agree, or when finance has recorded a decision on each discrepancy.",
            ),
            (
                "fin-2",
                "Price tolerance",
                "A unit price up to 0.5 percent above the purchase order price is treated as rounding and accepted. Anything higher is a price discrepancy and is disputed unless the supplier has a written price amendment signed by procurement.",
            ),
            (
                "fin-3",
                "Quantity rule",
                "Suppliers are paid for the quantity accepted at receiving, not the quantity shipped. Rejected quantity is never paid. If the invoice quantity exceeds the accepted quantity, finance pays the accepted quantity only and asks for a credit note for the difference.",
            ),
            (
                "fin-4",
                "Duplicate invoices",
                "An invoice number that was already received from the same supplier is a duplicate. The second copy is never paid, even if the amount differs. Finance informs the supplier in writing within 5 working days.",
            ),
            (
                "fin-5",
                "Unsupported charges",
                "Freight, testing or handling charges that are not on the purchase order are unsupported. They are paid only when procurement confirms in writing that the charge was agreed before shipment.",
            ),
            (
                "fin-6",
                "Disputes",
                "A disputed invoice is put on hold. Finance writes to the supplier with the invoice number, the purchase order number, the issue and the expected amount. Disputes not resolved within 30 days are escalated to the factory owner.",
            ),
            (
                "fin-7",
                "Payment terms",
                "Standard supplier payment terms are 60 days from the date of the goods received note. Local trim suppliers are paid within 30 days. Payments are released twice a month, on the 10th and the 25th.",
            ),
            (
                "fin-8",
                "Currency",
                "Invoices must be in the currency of the purchase order. An invoice in a different currency is returned to the supplier. Bangladesh taka amounts are converted at the rate recorded on the payment date, not the invoice date.",
            ),
        ],
    ),
    "procurement": (
        "Procurement policy",
        "procurement",
        "3.0",
        [
            (
                "pro-1",
                "Quotations",
                "At least two valid quotations are required for any purchase above USD 5,000. A quotation is valid for 30 days unless it states otherwise. The procurement officer records the reason when the lowest price is not selected.",
            ),
            (
                "pro-2",
                "Approval limits",
                "Purchases up to USD 25,000 are approved by the procurement manager. Purchases above USD 25,000 require approval from the factory owner. No purchase order is sent to a supplier before approval.",
            ),
            (
                "pro-3",
                "Supplier evaluation",
                "Suppliers are scored every quarter on on-time delivery (40 percent), quality acceptance rate (35 percent) and price (25 percent). A supplier scoring below 60 out of 100 is placed under review.",
            ),
            (
                "pro-4",
                "Late delivery",
                "A supplier that delivers more than 7 days late three times in a quarter is placed under review. Under review, new orders need factory owner approval.",
            ),
            (
                "pro-5",
                "Price amendments",
                "A price change after a purchase order is issued needs a written amendment signed by procurement before the goods ship. Verbal agreements are not valid for invoice matching.",
            ),
        ],
    ),
    "quality": (
        "Quality manual",
        "quality",
        "4.2",
        [
            (
                "qua-1",
                "Fabric inspection",
                "Incoming knit fabric is inspected on the four-point system. A roll with more than 28 points per 100 square yards is rejected. At least 10 percent of rolls in every lot are inspected.",
            ),
            (
                "qua-2",
                "Shade control",
                "Each fabric lot is compared with the approved shade band under D65 light. A lot outside the band goes to quarantine until the buyer approves or rejects it.",
            ),
            (
                "qua-3",
                "Final inspection",
                "Final inspection follows a sampling plan at AQL 2.5 for major defects and AQL 4.0 for minor defects. Critical defects such as needles, sharp points or mould are never accepted.",
            ),
            (
                "qua-4",
                "Quarantine",
                "Rejected or doubtful material moves to quarantine on the day of inspection. Quarantined material cannot be reserved for an order or issued to cutting. Release from quarantine needs a quality inspector and a second approver.",
            ),
            (
                "qua-5",
                "Needle control",
                "A broken needle must be recovered in full before the machine restarts. All fragments are attached to the needle log. If a fragment is missing, the bundle goes to the metal detector.",
            ),
        ],
    ),
    "production": (
        "Production operating procedures",
        "production",
        "1.4",
        [
            (
                "prd-1",
                "Fabric relaxation",
                "Knit fabric must rest unrolled for 24 hours before cutting, and spandex blends for 48 hours. The cutting supervisor records the start time on the relaxation card.",
            ),
            (
                "prd-2",
                "Line changeover",
                "The line chief confirms approved samples, thread cones and machine settings before a changeover. The target changeover time is 90 minutes.",
            ),
            (
                "prd-3",
                "Rework",
                "Garments failing inline or end-of-line inspection return to the operator who made the defect. Rework is recorded against the order and the line, and counts against line efficiency.",
            ),
            (
                "prd-4",
                "Overtime",
                "Overtime is planned only after the production manager approves it, and never exceeds 2 hours per worker per day.",
            ),
        ],
    ),
    "warehouse": (
        "Inventory and warehouse policy",
        "warehouse",
        "2.0",
        [
            (
                "inv-1",
                "Receiving",
                "Goods are received only against an approved purchase order. The warehouse records the quantity received; quality records the quantity accepted and rejected on the goods received note.",
            ),
            (
                "inv-2",
                "Stock adjustments",
                "Every stock adjustment needs a written reason and approval from a person other than the requester. Adjustments are never entered directly in the ledger.",
            ),
            (
                "inv-3",
                "Cycle counts",
                "Raw materials are counted once a month. A difference above 2 percent is investigated within 3 working days.",
            ),
            (
                "inv-4",
                "Storage",
                "Fabric rolls are stored horizontally on racks, no more than 5 rolls high, away from direct sunlight. Trims are stored by order in labelled bins.",
            ),
        ],
    ),
}

# Each question: the sections that answer it, and words a correct answer must contain.
QUESTIONS: list[dict] = [
    {
        "q": "How much above the PO price can a supplier invoice be before we dispute it?",
        "sections": ["fin-2"],
        "facts": ["0.5"],
    },
    {
        "q": "Do we pay for the quantity shipped or the quantity accepted?",
        "sections": ["fin-3"],
        "facts": ["accepted"],
    },
    {
        "q": "What happens when the same invoice number arrives twice from a supplier?",
        "sections": ["fin-4"],
        "facts": ["never paid"],
    },
    {
        "q": "How quickly must finance tell a supplier about a duplicate invoice?",
        "sections": ["fin-4"],
        "facts": ["5 working days"],
    },
    {
        "q": "Can we pay a freight charge that was not on the purchase order?",
        "sections": ["fin-5"],
        "facts": ["procurement"],
    },
    {
        "q": "When is an unresolved invoice dispute escalated, and to whom?",
        "sections": ["fin-6"],
        "facts": ["30 days", "owner"],
    },
    {
        "q": "What are the standard payment terms for fabric suppliers?",
        "sections": ["fin-7"],
        "facts": ["60 days"],
    },
    {
        "q": "On which days of the month are supplier payments released?",
        "sections": ["fin-7"],
        "facts": ["10th", "25th"],
    },
    {
        "q": "What do we do with an invoice in a different currency from the PO?",
        "sections": ["fin-8"],
        "facts": ["returned"],
    },
    {
        "q": "Which exchange rate is used to convert taka amounts for payment?",
        "sections": ["fin-8"],
        "facts": ["payment date"],
    },
    {
        "q": "What must agree before an invoice can be paid?",
        "sections": ["fin-1"],
        "facts": ["quantity", "price"],
    },
    {
        "q": "How many quotations do we need for a USD 8,000 purchase?",
        "sections": ["pro-1"],
        "facts": ["two"],
    },
    {"q": "How long is a supplier quotation valid?", "sections": ["pro-1"], "facts": ["30 days"]},
    {"q": "Who approves a purchase of USD 40,000?", "sections": ["pro-2"], "facts": ["owner"]},
    {"q": "Can a purchase order be sent before approval?", "sections": ["pro-2"], "facts": ["No"]},
    {"q": "How are suppliers scored each quarter?", "sections": ["pro-3"], "facts": ["40", "35", "25"]},
    {"q": "Below what score is a supplier put under review?", "sections": ["pro-3"], "facts": ["60"]},
    {"q": "How many late deliveries put a supplier under review?", "sections": ["pro-4"], "facts": ["three"]},
    {
        "q": "Is a phone agreement on a new price valid for invoice matching?",
        "sections": ["pro-5", "fin-2"],
        "facts": ["written"],
    },
    {
        "q": "How many points per 100 square yards makes a fabric roll fail?",
        "sections": ["qua-1"],
        "facts": ["28"],
    },
    {
        "q": "What share of fabric rolls in a lot is inspected?",
        "sections": ["qua-1"],
        "facts": ["10 percent"],
    },
    {"q": "Under which light is fabric shade checked?", "sections": ["qua-2"], "facts": ["D65"]},
    {"q": "What AQL is used for major defects at final inspection?", "sections": ["qua-3"], "facts": ["2.5"]},
    {"q": "Can quarantined fabric be reserved for an order?", "sections": ["qua-4"], "facts": ["cannot"]},
    {
        "q": "Who must approve releasing material from quarantine?",
        "sections": ["qua-4"],
        "facts": ["second approver"],
    },
    {
        "q": "What happens if a broken needle fragment cannot be found?",
        "sections": ["qua-5"],
        "facts": ["metal detector"],
    },
    {
        "q": "How long must spandex blend fabric relax before cutting?",
        "sections": ["prd-1"],
        "facts": ["48 hours"],
    },
    {"q": "What is the target time for a line changeover?", "sections": ["prd-2"], "facts": ["90 minutes"]},
    {"q": "What is the overtime limit per worker per day?", "sections": ["prd-4"], "facts": ["2 hours"]},
    {
        "q": "Who records the accepted and rejected quantity on a goods received note?",
        "sections": ["inv-1"],
        "facts": ["quality"],
    },
    {"q": "How often are raw materials counted?", "sections": ["inv-3"], "facts": ["once a month"]},
    {"q": "How high can fabric rolls be stacked?", "sections": ["inv-4"], "facts": ["5"]},
    {
        "q": "Can the person who asked for a stock adjustment approve it?",
        "sections": ["inv-2"],
        "facts": ["other"],
    },
    # Not in the handbook: the right answer is that the evidence is insufficient.
    {"q": "What is the maternity leave entitlement for sewing operators?", "sections": [], "facts": []},
    {"q": "Which bank account do we pay suppliers from?", "sections": [], "facts": []},
    {"q": "What is the fire evacuation assembly point?", "sections": [], "facts": []},
    {"q": "What discount do we get for paying a supplier early?", "sections": [], "facts": []},
    {"q": "What is the minimum wage for a junior operator?", "sections": [], "facts": []},
    {"q": "Which courier do we use for buyer samples?", "sections": [], "facts": []},
]
for _q in QUESTIONS:
    _q["answerable"] = bool(_q["sections"])

# Permission checks: the asking role may not read the department that holds the answer.
FORBIDDEN = [
    {
        "q": "What are the standard payment terms for fabric suppliers?",
        "role": "WAREHOUSE_OPERATOR",
        "hidden": ["fin-7"],
    },
    {
        "q": "Below what score is a supplier put under review?",
        "role": "PRODUCTION_MANAGER",
        "hidden": ["pro-3"],
    },
    {"q": "What is the overtime limit per worker per day?", "role": "FINANCE_OFFICER", "hidden": ["prd-4"]},
]


def handbook_markdown(key: str) -> str:
    title, department, version, sections = HANDBOOK[key]
    out = [f"<!-- {NOTICE} -->", f"# {title}", "", f"Department: {department}. Version {version}.", ""]
    for sid, heading, text in sections:
        out += [f"## {heading} {{#{sid}}}", "", text, ""]
    return "\n".join(out)


def write_knowledge(out: Path) -> None:
    folder = out / "knowledge"
    folder.mkdir(parents=True, exist_ok=True)
    for key in HANDBOOK:
        (folder / f"{key}.md").write_text(handbook_markdown(key), encoding="utf-8")
    truth = out / "ground_truth"
    truth.mkdir(parents=True, exist_ok=True)
    with (truth / "rag_questions.jsonl").open("w", encoding="utf-8") as f:
        for q in QUESTIONS:
            f.write(json.dumps(q) + "\n")
    with (truth / "rag_permissions.jsonl").open("w", encoding="utf-8") as f:
        for q in FORBIDDEN:
            f.write(json.dumps(q) + "\n")
