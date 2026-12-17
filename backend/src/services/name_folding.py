"""
Card names compared the way people type them: in lower case, with umlauts and accents folded to
their base letter (ä = a), ß as ss, and the German spellings ae, oe and ue as a, o and u, so
`ungezahm` and `ungezaehmt` both find "Ungezähmter Hunger". The database function `fold_name`
(migration 0015) does the same for the stored names; `fold` here does it for the searched text.
The two must stay alike.
"""
ACCENTED = "äöüÄÖÜàáâãåÀÁÂÃÅèéêëÈÉÊËìíîïÌÍÎÏòóôõøÒÓÔÕØùúûÙÚÛñÑçÇ"
PLAIN = "aouaouaaaaaaaaaaeeeeeeeeiiiiiiiioooooooooouuuuuunncc"
DIGRAPHS = (("ae", "a"), ("oe", "o"), ("ue", "u"))
_TABLE = str.maketrans(ACCENTED, PLAIN)


def fold(text: str) -> str:
    """The text folded as `fold_name` folds a stored name."""
    folded = text.lower().replace("ß", "ss").translate(_TABLE)
    for digraph, letter in DIGRAPHS:
        folded = folded.replace(digraph, letter)
    return folded
