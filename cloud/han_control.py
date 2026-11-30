"""WarmLink manual requests. Only the Silent bit has a Cloud write path."""

HAN_CONTROL_CODE = "hanControl"
SILENT_BIT = 0x0002
ACTION_BITS = 0x0005  # Manual defrost and manual heating.


def han_control_word(value):
    """Accept the observed binary string or an unsigned JSON integer."""
    if type(value) is int and 0 <= value <= 0xFFFF:
        return value
    if isinstance(value, str) and len(value) == 16 and set(value) <= {"0", "1"}:
        return int(value, 2)
    raise ValueError("hanControl benötigt ein gültiges 16-Bit-Wort.")


def silent_word(baseline, enabled):
    baseline = han_control_word(baseline)
    if type(enabled) is not bool:
        raise ValueError("Silent erwartet Ein oder Aus.")
    word = (baseline | SILENT_BIT) if enabled else (baseline & ~SILENT_BIT)
    if word != baseline and baseline & ACTION_BITS:
        raise ValueError("Silent nicht geschrieben: Manuelles Abtauen oder Heizen ist angefordert.")
    return word
