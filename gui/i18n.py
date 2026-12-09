"""Language of the interface: turns the domain's problem codes into sentences. Change LANG to switch."""

from runner.domain.doctor_note import MAX_IMAGES, NoteProblem

LANG = "fr"

MESSAGES = {
    "fr": {
        NoteProblem.EMPTY: "Il faut un texte ou une image.",
        NoteProblem.TOO_MANY_IMAGES: f"{MAX_IMAGES} images au plus.",
    },
    "en": {
        NoteProblem.EMPTY: "A text or an image is needed.",
        NoteProblem.TOO_MANY_IMAGES: f"{MAX_IMAGES} images at most.",
    },
}


def message(problem, lang=None):
    """The sentence for this problem in the interface language (or in `lang`)."""
    return MESSAGES[lang or LANG][problem]
