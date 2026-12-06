# Anki Language Deck Generator

Generate Anki vocabulary decks from frequently used words in English, German, French, Arabic, or Spanish. Cards include English meanings, example sentences, and pronunciation audio when available.

## How to use

Install the dependencies with Python:

```bash
python -m pip install -r requirements.txt
```

Run the program:

```bash
python src/main.py
```

Choose a language and enter the number of words you want. The program saves an `.apkg` deck in `outputs/<language>/`, with downloaded audio in a folder beside it. Import the `.apkg` file into Anki.

An internet connection is needed to look up words and download audio. The finished deck may have fewer cards than requested if words repeat or have no usable meaning.
