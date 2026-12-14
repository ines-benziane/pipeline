"""Name of the report PDF of an exam: "<exam year>_<exam ID>_<NO>_<Pr>.pdf", e.g. 2025_CL2KZ260107_DI_Ba.pdf
(NO: first 2 letters of the last name, Pr: of the first name). Pure rule: the files already in the folder are
given by the caller, nothing is read here."""

import unicodedata


def report_file_name(exam_id, exam_date, last_name, first_name, taken):
    """exam_date: "2025-01-07" (as in the results JSON). last_name / first_name: None if the identity is unknown,
    then no initials. taken: names of the files already in the report folder; a name taken gets _2, _3..."""
    base = f"{exam_date[:4]}_{exam_id}"
    if last_name and first_name:
        base += f"_{_without_accents(last_name)[:2].upper()}_{_without_accents(first_name)[:2].capitalize()}"
    name = f"{base}.pdf"
    number = 2
    while name in taken:
        name = f"{base}_{number}.pdf"
        number += 1
    return name


def _without_accents(text):
    """"Émilie" -> "Emilie": NFKD splits a letter from its accent, the accent is then dropped."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.strip()) if not unicodedata.combining(c))
