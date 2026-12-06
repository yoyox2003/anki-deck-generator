from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html import escape
from pathlib import Path
import shutil
import time
from urllib.parse import urlparse

import genanki
import requests
from dictionary import short_meaning


LANGUAGES = {"en": "english", "de": "german", "fr": "french", "ar": "arabic", "es": "spanish"}
OUTPUTS = Path(__file__).resolve().parents[1] / "outputs"
USER_AGENT = "AnkiDeckGenerator/1.0 (https://github.com/yoyox2003/anki-deck-generator)"
MODEL = genanki.Model(
  1749258310,
  "Vocabulary with examples and audio",
  fields=[{"name": name} for name in
          ("Word", "Meaning", "Example", "EnglishExample", "OtherMeanings", "Audio")],
  templates=[{
    "name": "Word to English",
    "qfmt": '<div dir="auto">{{Word}}</div>{{Audio}}',
    "afmt": """<div dir="auto">{{Word}} — {{Meaning}}</div>{{Audio}}
      {{#Example}}<p dir="auto">{{Example}}</p>{{/Example}}
      {{#EnglishExample}}<p>{{EnglishExample}}</p>{{/EnglishExample}}
      {{#OtherMeanings}}<hr><div>{{OtherMeanings}}</div>{{/OtherMeanings}}""",
  }],
  css=".card { font-family: Arial; font-size: 24px; text-align: center; }",
)


def generate_deck(translated_words, language, word_count):
  """Save a dated Anki package and audio folder, and return the package path."""
  language = LANGUAGES.get(language.lower(), language.lower())
  if language not in LANGUAGES.values():
    raise ValueError(f"Unsupported language: {language}")

  output_dir = OUTPUTS / language
  output_dir.mkdir(parents=True, exist_ok=True)
  # Microseconds keep exports made in the same second separate.
  name = f"{datetime.now():%Y-%m-%d_%H-%M-%S-%f}_{word_count}words"
  package_path = output_dir / f"{name}.apkg"
  audio_dir = output_dir / f"{name}audios"
  audio_dir.mkdir()

  deck_id = int(sha256(f"vocabulary:{language}".encode()).hexdigest()[:8], 16)
  deck = genanki.Deck(deck_id, f"{language.title()} vocabulary")
  media = {}
  seen = set()
  skipped = []
  failed_audio = []

  with requests.Session() as session:
    session.headers["User-Agent"] = USER_AGENT
    for word, meaning, example, english_example, audio_url, other_meanings in translated_words:
      if word in seen:
        continue
      seen.add(word)
      meaning = short_meaning(meaning)
      if not meaning:
        skipped.append(word)
        continue

      audio = ""
      if audio_url:
        if audio_url not in media:
          try:
            media[audio_url] = _download_audio(session, audio_url, audio_dir)
          except (requests.RequestException, OSError, ValueError) as error:
            media[audio_url] = None
            print(f"Audio download failed for {word}: {error}")
        if media[audio_url] is not None:
          audio = f"[sound:{media[audio_url].name}]"
        else:
          failed_audio.append(word)

      other_lines = []
      for other_word, other_meaning in other_meanings:
        translation = short_meaning(other_meaning)
        if translation:
          line = f"{escape(other_word)} — {escape(translation)}"
          if line not in other_lines and (other_word, translation) != (word, meaning):
            other_lines.append(line)
      others = "<br>".join(other_lines)
      note = genanki.Note(
        model=MODEL,
        guid=genanki.guid_for("vocabulary", language, word),
        fields=[escape(word), escape(meaning), escape(example or ""),
                escape(english_example or ""), others, audio],
      )
      deck.add_note(note)

  package = genanki.Package(deck)
  package.media_files = [str(path) for path in media.values() if path is not None]
  temporary_package = package_path.with_suffix(".apkg.part")
  try:
    package.write_to_file(str(temporary_package))
    temporary_package.replace(package_path)
  finally:
    temporary_package.unlink(missing_ok=True)

  print(f"Created {len(deck.notes)} cards from {word_count} requested words.")
  if skipped:
    print(f"Skipped words without a meaning: {', '.join(skipped)}")
  if failed_audio:
    print(f"Cards without downloaded audio: {', '.join(failed_audio)}")
  print(f"Deck: {package_path}")
  print(f"Audio folder: {audio_dir}")
  return package_path


def _download_audio(session, url, audio_dir):
  extension = Path(urlparse(url).path).suffix.lower()
  if extension not in {".mp3", ".ogg", ".oga", ".wav", ".flac", ".m4a", ".webm"}:
    raise ValueError("Unrecognized audio file extension")
  filename = sha256(url.encode()).hexdigest() + extension
  destination = audio_dir / filename
  temporary = destination.with_suffix(extension + ".part")
  # Reuse completed files from earlier exports, retaining a copy beside this deck.
  if destination.exists() and destination.stat().st_size:
    return destination
  for cached in audio_dir.parent.glob(f"*audios/{filename}"):
    if cached != destination and cached.stat().st_size:
      try:
        shutil.copyfile(cached, temporary)
        temporary.replace(destination)
      finally:
        temporary.unlink(missing_ok=True)
      return destination

  try:
    for attempt in range(5):
      try:
        # Pace every network request, including retries and requests for new words.
        next_request = getattr(session, "_audio_next_request", 0)
        delay = max(0, next_request - time.monotonic())
        if delay:
          time.sleep(delay)
        session._audio_next_request = time.monotonic() + 2
        with session.get(url, timeout=20, stream=True) as response:
          if response.status_code in {429, 500, 502, 503, 504}:
            delay = _retry_delay(response.headers.get("Retry-After"), attempt)
            # Preserve cooldown even if this word exhausts its retries.
            session._audio_next_request = time.monotonic() + delay
            if attempt < 4:
              print(f"Audio server returned {response.status_code}. Waiting {delay:.0f}s before retry {attempt + 1}/4.")
              continue
          response.raise_for_status()
          content_type = response.headers.get("Content-Type", "").split(";")[0]
          if content_type and not content_type.startswith("audio/") and content_type != "application/ogg":
            raise ValueError(f"Expected audio, received {content_type}")
          with temporary.open("wb") as file:
            for chunk in response.iter_content(chunk_size=65536):
              file.write(chunk)
        if temporary.stat().st_size == 0:
          raise ValueError("Empty audio response")
        temporary.replace(destination)
        return destination
      except requests.HTTPError:
        raise
      except requests.RequestException:
        if attempt == 4:
          raise
        session._audio_next_request = max(
          session._audio_next_request, time.monotonic() + 30 * (2 ** attempt)
        )
  finally:
    temporary.unlink(missing_ok=True)


def _retry_delay(retry_after, attempt):
  """Honor seconds or HTTP dates, falling back to 30, 60, 120, 240 seconds."""
  delay = 30 * (2 ** attempt)
  if retry_after:
    try:
      server_delay = float(retry_after)
    except ValueError:
      try:
        date = parsedate_to_datetime(retry_after)
        server_delay = (date - datetime.now(timezone.utc)).total_seconds()
      except (TypeError, ValueError, OverflowError):
        return delay
    delay = max(delay, server_delay)
  return delay
