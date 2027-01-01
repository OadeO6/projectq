"""Makes the folder of models that the engine package reads, from the frozen engine1-fork.

    export PYTHONPATH=packages/engine/src:packages/contracts/src
    /usr/bin/python3 -B -m tests.parity.make_models REFERENCE MODELS

MODELS then holds, by the names the package gives them:

    main/          the main model (a link to engine1-fork's file, as for every model)
    second/        the second one, with the bands of pitch that it listens to
    third/         the third one
    reading/       the reading model, and the tokens that it writes in
    quran.txt      the text of the Quran, a copy of projectq's
    spelling.json  each word of it in the everyday spelling that the main model writes, from Tanzil (free_tables.py)
    tanzil.txt     the notice that Tanzil wants beside its text
    read_as.json   each word as the reading model was trained to write it, with the marks of the vowels
    words.json     two facts about each word of the Quran, which `listen` once took from a translation
    cuts.npz       the model of where people cut captions (cut_model.py)
    bound.json     for each verse a string with 1 for a verb whose subject is the next word, and 0 for every other word
    models.json    the sha256 of each file. Its own sha256 names the set: `made_by.models` in a Recognition

It runs with the server's own Python, where engine1-fork's libraries are, and can be run again at any time.

The facts of words.json are about an English text laid along the Arabic word by word: Saheeh International, which
engine1-fork cuts captions by, whatever translation it shows. For each verse there are two strings, a digit a word:

    what stands after the English of that word: 3 the end of a sentence, 2 one of ; : -, 1 a comma, 0 nothing
    1 when the word has no English of its own, because that of a neighbour says both

That text is in copyright, and nobody has given permission (docs/licences.md). So the file is not in git, and is made
anew when the text is replaced. The same holds for bound.json, which comes from a table of Arabic grammar.
"""

import json
import shutil
import sys
from pathlib import Path
from typing import Any

from tests.parity.cut_model import write
from tests.parity.free_tables import everyday_spelling, notice, write_table
from tests.parity.run_engine1 import load, look_in
from tests.parity.sums import write_sums

LINKED = {
    "main/config.json": "models/w2v-quran-large/config.json",
    "main/model.safetensors": "models/w2v-quran-large/model.safetensors",
    "main/vocab.json": "models/w2v-quran-large/vocab.json",
    "second/model.onnx": "models/fc-quran-ctc/onnx/model_int8.onnx",
    "second/bands.bin": "models/fc-quran-ctc/onnx/fb.bin",
    "second/vocab.json": "models/fc-quran-ctc/vocab.json",
    "third/config.json": "models/w2vbert-quran/config.json",
    "third/model.safetensors": "models/w2vbert-quran/model.safetensors",
    "third/vocab.json": "models/w2vbert-quran/vocab.json",
    "reading/config.json": "models/fw-base-quran/config.json",
    "reading/model.bin": "models/fw-base-quran/model.bin",
    "reading/vocabulary.json": "models/fw-base-quran/vocabulary.json",
    "reading/preprocessor_config.json": "models/fw-base-quran/preprocessor_config.json",
}
TOKENS = "reading/tokenizer.json"
TOKENS_KEPT = Path.home() / ".cache/huggingface/hub/models--openai--whisper-tiny/snapshots"
"""engine1-fork has no such file beside this model. Its library then takes the one of openai/whisper-tiny, from the
network the first time, and from here since. All many-language Whispers have the same tokens."""
QURAN = Path(__file__).parents[2] / "data/quran/tanzil-uthmani-1.1.txt"


def word_facts(tree: Path) -> dict[str, list[str]]:
    look_in(tree)
    bfeat, qtext, sahih_split2 = (load(name) for name in ("bfeat", "qtext", "sahih_split2"))
    text: dict[str, Any] = qtext.Q
    facts = {}
    for surah in range(1, 115):
        for verse in text[str(surah)]["verses"]:
            ayah, count = verse["ayah"], len(verse["words"])
            first = qtext.VERSE_START[(surah, ayah)]
            sahih_split2.align_verse(surah, ayah)  # what it cannot lay along the Arabic, `eng_punct` would call 0
            bare = sahih_split2.empty_pieces(surah, ayah)
            facts[f"{surah}:{ayah}"] = [
                "".join(str(bfeat.eng_punct(g)) for g in range(first, first + count)),
                "".join(str(int(word in bare)) for word in range(1, count + 1)),
            ]
    return facts


def bound(pairs: dict[str, str]) -> dict[str, str]:
    """pairs: engine1-fork's `morph/tight.json`, for each verse a letter for each word but the last one: what binds it
    to the next. The engine asks for one kind only, B."""
    return {verse: "".join(str(int(kind == "B")) for kind in kinds) + "0" for verse, kinds in pairs.items()}


def spelling_of_reading(tree: Path) -> dict[str, list[str]]:
    """Quran.com's imlaei text, which engine1-fork has beside each word."""
    text: dict[str, Any] = json.loads((tree / "data/quran.json").read_text(encoding="utf-8"))
    return {
        f"{surah}:{verse['ayah']}": [word["im"] for word in verse["words"]]
        for surah, of_surah in text.items()
        for verse in of_surah["verses"]
    }


def main() -> None:
    reference, models = (Path(a).resolve() for a in sys.argv[1:])
    for name, source in LINKED.items():
        link = models / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to((reference / "tree/data" / source).resolve(strict=True))
    (tokens,) = TOKENS_KEPT.glob("*/tokenizer.json")
    shutil.copyfile(tokens, models / TOKENS)
    write(reference, models)
    (models / "words.json").write_text(json.dumps(word_facts(reference / "tree"), indent=0) + "\n")
    write_table(models, "spelling.json", everyday_spelling())
    (models / "tanzil.txt").write_text(notice(), encoding="utf-8")
    pairs = json.loads((reference / "tree/data/morph/tight.json").read_text(encoding="utf-8"))
    (models / "bound.json").write_text(json.dumps(bound(pairs), indent=0) + "\n")
    read_as = json.dumps(spelling_of_reading(reference / "tree"), ensure_ascii=False, indent=0)
    (models / "read_as.json").write_text(read_as + "\n", encoding="utf-8")
    shutil.copyfile(QURAN, models / "quran.txt")
    write_sums(models, "models.json")


if __name__ == "__main__":
    main()
