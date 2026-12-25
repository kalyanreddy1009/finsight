# Bank statement PDF layouts

The layouts the PDF parsers in `backend/app/ingestion/parsers/` read. They are **synthetic**: written
from general knowledge of how these banks print statements, not from real samples. A real statement may
differ. When it does, the parser must refuse the file; it must never guess a column.

All pages are A4 portrait (595 x 842 points). Positions are x coordinates in points from the left edge.

| | SBI | HDFC | ICICI | Axis |
|---|---|---|---|---|
| Name printed above the table | State Bank of India | HDFC BANK | ICICI Bank | AXIS BANK |
| IFSC prefix | SBIN0 | HDFC0 | ICIC0 | UTIB0 |
| Date format | 5 Jan 2026 | 05/01/26 | 05/01/2026 | 05-01-2026 |
| Row order | oldest first | oldest first | newest first | oldest first |
| Header repeated on every page | yes | yes | no, page 1 only | yes |

Columns, in order, as `header (left edge to right edge, alignment of the cells)`:

- **SBI**: Txn Date (30-80, left), Value Date (85-135, left), Description (140-280, left),
  Ref No./Cheque No. (285-365, left), Debit (370-430, right), Credit (435-495, right),
  Balance (500-565, right). Dates contain spaces.
- **HDFC**: Date (30-70, left), Narration (75-240, left), Chq./Ref.No. (245-325, left),
  Value Dt (330-370, left), Withdrawal Amt. (375-440, right), Deposit Amt. (445-505, right),
  Closing Balance (510-575, right). The words of "Narration" are centred over their column, so narration
  text starts left of the header text.
- **ICICI**: S No. (25-50, left), Value Date (55-110, left), Transaction Date (115-170, left),
  Cheque Number (175-225, left), Transaction Remarks (230-365, left), Withdrawal Amount (INR )
  (370-430, right), Deposit Amount (INR ) (435-495, right), Balance (INR ) (500-570, right). The header
  takes two lines: "Withdrawal Amount" on the first and "(INR )" on the second; "Transaction" and "Date"
  may also break over the two lines.
- **Axis**: Tran Date (30-85, left), Chq No (90-130, left), Particulars (135-330, left),
  Debit (335-400, right), Credit (405-470, right), Balance (475-540, right), Init. Br (545-575, left).

Text around the table:

- Every bank prints, above the table on page 1, the bank name, an "IFSC" line with the code, the holder's
  name and address, and the account number: SBI `Account Number : 00000012345678901`, HDFC
  `Account No : 50100012345678`, ICICI `Account Number : 001201512345`, Axis
  `Statement of Account No : 912010012345678`. A masked number such as `XXXXXXXX5678` is also possible.
- Period: SBI `Start Date : 1 Jan 2026` and `End Date : 31 Jan 2026`; HDFC
  `Statement From : 01/01/2026 To : 31/01/2026`; ICICI
  `Statement of Transactions in Savings Account for the period 01/01/2026 to 31/01/2026`; Axis
  `for the period (From : 01-01-2026 To : 31-01-2026)`.
- Opening and closing balance:
  - SBI: `Balance as on 1 Jan 2026 : 10,000.00` above the table (opening). No closing line.
  - HDFC: after the last row, the line `STATEMENT SUMMARY :-`, then a line of labels
    `Opening Balance Dr Count Cr Count Debits Credits Closing Bal`, then a line of values in that order,
    `10,000.00 3 2 1,500.00 20,000.00 28,500.00`.
  - ICICI: none.
  - Axis: a first table row `OPENING BALANCE` in Particulars with only a Balance; after the last
    transaction a row `TRANSACTION TOTAL` with the debit and credit totals, then a row `CLOSING BALANCE`
    with only a Balance.
- Every page ends with a footer below the table: `Page 1 of 2` and a line of legal text.
  HDFC prints `HDFC BANK LIMITED` and `*Closing balance includes funds earmarked for hold` in the footer.

Cells:

- Amounts use Indian grouping and two decimals: `1,20,000.00`. An unused Debit or Credit cell is empty or
  `-`. ICICI prints `0.00` in the unused cell. An overdrawn balance is `1,250.00Dr`, `1,250.00 Dr` or
  `-1,250.00`; `Cr` marks a normal one.
- A long description continues on the next lines, under the first one, with every other cell empty. It can
  continue at the top of the next page. The first line of a description is level with its date.
- Descriptions can contain dates, amounts and the names of other banks.
