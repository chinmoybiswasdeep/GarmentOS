# Decisions and assumptions

## Missing specification

The specification received starts at Part 6. **Parts 1 to 5 were not provided.** The choices marked "assumed" may conflict with them and should be checked before Slice 2.

| Choice | Why | Assumed |
|---|---|---|
| Python 3.12, FastAPI, SQLAlchemy, Alembic | The specification asks for Python services, Pydantic schemas and migrations | Yes |
| Next.js, TypeScript, Tailwind | The specification asks for a separate frontend per application but names no framework | Yes |
| One repository, one folder per application | Separate deployment with shared event schemas | Yes |
| PostgreSQL 16 with pgvector | Named in the specification. pgvector is available but unused until Slice 2 | No |
| "200 products and SKUs" means 200 products with 6 SKUs each | The wording allows either reading | Yes |
| "Purchase orders" means orders from buyers | 2,000 of them. Orders to suppliers are generated from material demand | Yes |

## Build or buy

| Need | Chosen | Rejected | Reason |
|---|---|---|---|
| Local PostgreSQL | Binaries from `pixeltable-pgserver` | Docker, Homebrew | Neither was installed. Nothing outside the project folder changes |
| PDF text and tables | pdfplumber | Paid document APIs | Runs locally, and digital files are read correctly |
| OCR | RapidOCR, optional | Tesseract, cloud OCR | Installs with pip and keeps documents on the machine. It often drops spaces, so a person confirms scanned values |
| Password hashing | Argon2 | Custom code | Established library |
| Field extraction | Our own rules | Language model | Repeatable, free and testable. A model becomes useful for layouts the rules cannot read |

## Data modelling

- `invoice_no` is not unique. A duplicate supplier invoice has to be stored before it can be flagged.
- The demo has a fixed clock (`factory.business_date`), so figures do not drift as real time passes. The interface says so.
- Generated orders get a material allowance 3% above plan. The surplus is sold monthly as a stock lot, as an ordinary ledger movement.

## Stock ownership

TextileFlow owns the stock ledger today. When FactoryTrack is built it will report physical movements as events, and TextileFlow will post each one once, using the event's ID as the movement key. FactoryTrack will not write to this database.
