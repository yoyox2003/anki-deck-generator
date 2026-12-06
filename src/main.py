from wordfreq import top_n_list
from simplemma import lemmatize
from requests import RequestException
from dictionary import translate_words
from deck_generator import generate_deck

while True:
  lang = input("Which language do you want to learn? (English, German, French, Arabic, Spanish)\n")
  lang = lang.strip().lower()

  match lang:
    case "english":
      langCode = "en"
      break
    case "german":
      langCode = "de"
      break
    case "french":
      langCode = "fr"
      break
    case "arabic":
      langCode = "ar"
      break
    case "spanish":
      langCode = "es"
      break
    case _:
      print("Language not supported!! Please answer the question again")
      continue

word_count = int(input("How many words should your deck have? \n"))

# Function to lemmatize words
def lemmatize_words(words, lang_code):
  return [lemmatize(word, lang=lang_code) for word in words]

words = top_n_list(langCode,word_count)
lem_words = lemmatize_words(words, langCode)

try:
  translated_words = translate_words(lem_words, langCode)
  generate_deck(translated_words, langCode, word_count)
except RequestException as error:
  raise SystemExit(f"Could not load Wiktionary entries: {error}") from None
