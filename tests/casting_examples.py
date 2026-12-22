"""(type, format, value, converts?) used by the Python tests and, through the SQL, by the database tests."""

EXAMPLES = [
    *[("integer", None, v, True) for v in ("0", "-12", "+5", "0078", "9" * 400)],
    *[("integer", None, v, False) for v in ("1.0", "1,000", "AB", "-", "1 2", "1e5", "\u0661\u0662", "NaN", "12\n3")],
    *[("decimal", None, v, True) for v in ("78.5", ".5", "100", "-0.25", "+1.0")],
    *[("decimal", None, v, False) for v in ("78.", ".", "1.2.3", "1e5", "Infinity", "NaN", "7,5")],
    *[("boolean", None, v, True) for v in ("Y", "yes", "TRUE", "t", "1", "n", "No", "false", "F", "0")],
    *[("boolean", None, v, False) for v in ("maybe", "2", "on", "P")],
    *[("date", "DD/MM/YYYY", v, True) for v in ("31/01/2026", "29/02/2028")],
    *[("date", "DD/MM/YYYY", v, False)
      for v in ("29/02/2026", "31/04/2026", "01/13/2026", "1/2/2026", "2026-06-16", "01-02-2026", "01/02/26",
                "00/01/2026", "01/01/0000")],
    *[("date", "MM/DD/YYYY", v, ok) for v, ok in (("12/31/2026", True), ("31/12/2026", False))],
    *[("date", "DD-MM-YYYY", v, ok) for v, ok in (("31-12-2026", True), ("31/12/2026", False))],
    *[("date", "MM-DD-YYYY", v, ok) for v, ok in (("12-31-2026", True), ("31-12-2026", False))],
    *[("date", "YYYY-MM-DD", v, ok) for v, ok in (("2026-07-15", True), ("2026-15-07", False), ("0000-01-01", False))],
    *[("date", "DD-Mon-YYYY", v, ok)
      for v, ok in (("05-Jul-2026", True), ("31-Jun-2026", False), ("05-JUL-2026", False), ("05-07-2026", False))],
    ("text", None, "anything", True),
]
