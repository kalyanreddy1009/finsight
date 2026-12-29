"""Reads the detailed CAMS/KFintech Consolidated Account Statement (CAS).

THE LAYOUT BELOW IS BUILT FROM THE DOCUMENTED AND COMMONLY KNOWN FORMAT. IT HAS NOT MET A REAL FILE.
A file that differs is refused, not guessed at.

    Consolidated Account Statement                      (title, repeated on each page)
    01-Apr-2025 To 31-Mar-2026                          (statement period)
    Date  Transaction  Amount (INR)  Units  NAV (INR)  Unit Balance
    <fund house>
    Folio No: 91234567 / 89    PAN: ...    KYC: OK
    <investor name>
    128XXDG-<scheme name> - ISIN: INF...(Advisor: DIRECT)  Registrar : CAMS    (may wrap)
    Nominee 1: ...
    Opening Unit Balance: 0.000
    01-Apr-2025  Purchase - Systematic (SIP)   4,999.75   81.456   61.3800   81.456
    01-Apr-2025  *** Stamp Duty ***            0.25
    Closing Unit Balance: 81.456  NAV on 31-Mar-2026: INR 65.1200  Total Cost Value: 4,999.75
        Market Value on 31-Mar-2026: INR 5,304.41       (one line or several)

A transaction line starts with its date and ends with four numbers (amount, units, NAV, unit balance),
one number (money without units) or none (a note). Negative numbers are in brackets. A description may
wrap onto the next line, under the description column.

ASSUMPTION, UNCONFIRMED: the amount of a sale or of a dividend is printed before STT and TDS, so those
lines are taken off it. A statement that prints the net amount would have them taken off twice.

A line that could mean two things refuses the file.

Only scheme names, ISINs, folio numbers, dates and figures leave this package. PAN, names, addresses,
contact details and nominees are never taken from the text, so they cannot be returned or logged.

``models`` is imported by the server and must not import the PDF library; ``reader`` runs only in the
PDF worker process.
"""
