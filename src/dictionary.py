from copy import copy
import re
from urllib.parse import urljoin
import time

import requests
from bs4 import BeautifulSoup


WIKTIONARY = "https://en.wiktionary.org"
LANGUAGES = {"en": "English", "de": "German", "fr": "French", "ar": "Arabic", "es": "Spanish"}
PARTS_OF_SPEECH = {
  "Adjective", "Adverb", "Article", "Circumfix", "Classifier", "Conjunction",
  "Contraction", "Determiner", "Interjection", "Noun", "Numeral", "Particle",
  "Phrase", "Postposition", "Prefix", "Preposition", "Pronoun", "Proper noun",
  "Proverb", "Punctuation mark", "Suffix", "Symbol", "Verb",
}


def translate_words(words, lang):
  """Return (word, meaning, example, English example, audio URL, other meanings)."""
  lang = lang.strip().lower()
  language = LANGUAGES.get(lang, lang.title())
  words = list(words)
  results = {}
  print("Getting your words...")
  with requests.Session() as session:
    session.headers["User-Agent"] = "AnkiDeckGenerator/1.0 (Python Wiktionary lookup)"
    for word in dict.fromkeys(words):
      result = _lookup(session, word, language)
      # Frequency lists can lowercase German words that Wiktionary files as nouns.
      if result[1] is None and language == "German" and word.islower():
        capitalized = _lookup(session, word[:1].upper() + word[1:], language)
        if capitalized[1] is not None:
          result = capitalized
      results[word] = result
  return [results[word] for word in words]


def _lookup(session, word, language):
  max_attempts = 3

  for attempt in range(max_attempts):
    try:
        response = session.get(
          f"{WIKTIONARY}/w/api.php",
          params={"action": "parse", "page": word, "prop": "text",
                  "redirects": 1, "format": "json", "formatversion": 2},
          timeout=10,
        )

        if response.status_code != 429:
          response.raise_for_status()
          break
    except requests.exceptions.Timeout:
      if attempt == max_attempts - 1:
        print(f"Timed out looking up {word}. Skipping it.")
        return word, None, None, None, None, []

      wait_seconds = 2 ** attempt
      print(f"Timed out looking up {word}, Retrying in {wait_seconds} seconds...")
      time.sleep(wait_seconds)
      continue

    if attempt == max_attempts - 1:
      response.raise_for_status()

    retry_after = response.headers.get("Retry-After", "5")
    try:
      wait_seconds = max(0,int(retry_after))
    except ValueError:
      wait_seconds = 5

    print(f"Wiktionary is busy. Retrying in {wait_seconds} seconds...")
    time.sleep(wait_seconds)

  data = response.json()

  if "error" in data:
    if data["error"]["code"] == "missingtitle":
      return word, None, None, None, None, []
    raise requests.RequestException(data["error"]["info"])
  return _parse_entry(data["parse"]["text"], word, language)


def _parse_entry(html, word, language):
  soup = BeautifulSoup(html, "html.parser")
  in_language = False
  heading = etymology = None
  headword = None
  meanings = []
  audio = {}
  pronunciations = {}
  for node in soup.find_all(["h2", "h3", "h4", "h5", "h6", "p", "ol", "ul", "audio", "a"]):
    if node.name == "h2":
      if in_language:
        break
      title = node.select_one(".mw-headline") or node
      in_language = title.get_text(strip=True) == language
    elif not in_language:
      continue
    elif node.name.startswith("h"):
      title = node.select_one(".mw-headline") or node
      heading = re.sub(r" \d+$", "", title.get_text(strip=True))
      headword = None
      if heading == "Etymology":
        etymology = title.get_text(strip=True)
    elif heading == "Pronunciation":
      if node.name == "ul":
        pronunciations.setdefault(etymology, []).extend(
          ipa.get_text(strip=True) for ipa in node.select(".IPA")
        )
        for link in node.select("a"):
          label = link.get_text(strip=True).strip("()")
          if label in {"aspirated h", "mute h"}:
            pronunciations[etymology].append(label)
      elif node.name == "audio":
        source = node.select_one("source[src]")
        url = node.get("src") or (source and source["src"])
        if url:
          audio.setdefault(etymology, urljoin(WIKTIONARY, url))
      elif node.name == "a":
        url = urljoin(WIKTIONARY, node.get("href", ""))
        if url.startswith("https://upload.wikimedia.org/") and url.endswith((".ogg", ".oga", ".mp3", ".wav")):
          audio.setdefault(etymology, url)
    elif heading in PARTS_OF_SPEECH:
      if node.name == "p" and node.select_one(".headword"):
        headword = node
      elif node.name == "ol" and node.find_parent(["li", "dd", "table"]) is None:
        for item in node.find_all("li", recursive=False):
          _read_meanings(item, meanings, heading, headword, etymology, language)

  if not meanings:
    return word, None, None, None, None, []

  entries = []
  for gloss, example, translation, pos, headword, section in meanings:
    pronunciation = pronunciations.get(section) or pronunciations.get(None, [])
    display = _with_article(word, language, pos, headword, pronunciation)
    entries.append((display, gloss, example, translation, section))

  display, gloss, example, translation, section = entries[0]
  other_meanings = [(entry[0], entry[1]) for entry in entries[1:]]
  return display, gloss, example, translation, audio.get(section) or audio.get(None), other_meanings


def _read_meanings(item, meanings, pos, headword, etymology, language):
  gloss = copy(item)
  for child in gloss.find_all(["dl", "ol", "ul"], recursive=False):
    child.decompose()
  for child in gloss.select(".reference"):
    child.decompose()
  text = short_meaning(gloss.get_text(strip=False))
  if text:
    example, translation = _example(item, language)
    meanings.append((" ".join(text.split()), example, translation, pos, headword, etymology))

  for sublist in item.find_all("ol", recursive=False):
    for child in sublist.find_all("li", recursive=False):
      _read_meanings(child, meanings, pos, headword, etymology, language)


def short_meaning(text):
  """Keep short translations, excluding grammar notes and usage descriptions."""
  if not text:
    return None
  # Repeat to remove nested notes such as "(subject (nominative) pronoun)".
  while re.search(r"\([^()]*\)|\[[^\[\]]*\]", text):
    text = re.sub(r"\([^()]*\)|\[[^\[\]]*\]", "", text)
  text = " ".join(text.replace("\u200e", "").split()).strip(" ,;:.")
  if re.match(r"^(?:nominative|accusative|dative|genitive).*\barticle,\s*", text, re.I):
    text = text.rsplit(",", 1)[-1].strip()
  if re.match(
    r"^(?:used\b|forms\b|links\b|as a\b|an intensifier\b|"
    r"(?:inflection|contraction|plural|singular|genitive|dative|nominative|accusative) of\b)",
    text, re.I,
  ):
    return None
  # Long definitions cannot reliably be turned into English words by truncation.
  translations = [part.strip() for part in re.split(r"[;,]", text)]
  translations = [part for part in translations if part and len(part.split()) <= 4 and ":" not in part]
  return "; ".join(translations) or None


def _example(item, language):
  examples = item.find("dl", recursive=False)
  if examples is None:
    return None, None
  first_untranslated = None
  for entry in examples.find_all("dd", recursive=False):
    sentence = entry.select_one(".e-example, .e-quotation, .mention[lang]")
    if sentence is not None:
      text = sentence.get_text().strip()
      if not text:
        continue
      translation = entry.select_one(".e-translation, .translation[lang='en']")
      english = translation.get_text().strip() if translation else None
      if language == "English":
        return text, text
      if english and "please add" not in english.lower():
        return text, english
      first_untranslated = first_untranslated or text
  return first_untranslated, None


def _with_article(word, language, pos, headword, pronunciation):
  if pos != "Noun":
    return word

  gender = headword.select_one(".gender") if headword else None
  tags = {tag.get_text(strip=True) for tag in gender.select("abbr")} if gender else set()
  if language == "English":
    return f"the {word}"
  if language == "Arabic":
    return word if word.startswith(("ال", "ٱل")) else f"ال{word}"
  if "p" in tags:
    spanish_plural = "las" if "f" in tags else "los" if "m" in tags else None
    article = {"German": "die", "French": "les", "Spanish": spanish_plural}.get(language)
    return f"{article} {word}" if article else word

  genders = tags & {"m", "f", "n"}
  if len(genders) != 1:
    return word
  gender = genders.pop()
  if language == "German":
    article = {"m": "der", "f": "die", "n": "das"}[gender]
    return f"{article} {word}"
  if language == "French" and gender in {"m", "f"}:
    if word.lower().startswith(tuple("aàâäeéèêëiîïoôöuùûüœæ")):
      return f"l’{word}"
    if word.lower().startswith("h"):
      if "aspirated h" not in pronunciation:
        return f"l’{word}" if "mute h" in pronunciation else word
    return f"{'la' if gender == 'f' else 'le'} {word}"
  if language == "Spanish" and gender in {"m", "f"}:
    if gender == "f" and word.lower().startswith(("a", "á", "ha", "há")):
      if word.lower() in {"a", "hache"}:
        return f"la {word}"
      if word.lower().startswith(("á", "há")) or any(
        sound.startswith(("/ˈa", "[ˈa")) for sound in pronunciation
      ):
        return f"el {word}"
      if not pronunciation:
        return word
    return f"{'la' if gender == 'f' else 'el'} {word}"
  return word
