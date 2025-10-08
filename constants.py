# KJV book list (66)
KJV_BOOKS = [
 "Genesis","Exodus","Leviticus","Numbers","Deuteronomy","Joshua","Judges","Ruth",
 "1 Samuel","2 Samuel","1 Kings","2 Kings","1 Chronicles","2 Chronicles","Ezra",
 "Nehemiah","Esther","Job","Psalms","Proverbs","Ecclesiastes","Song of Solomon",
 "Isaiah","Jeremiah","Lamentations","Ezekiel","Daniel","Hosea","Joel","Amos",
 "Obadiah","Jonah","Micah","Nahum","Habakkuk","Zephaniah","Haggai","Zechariah",
 "Malachi","Matthew","Mark","Luke","John","Acts","Romans","1 Corinthians",
 "2 Corinthians","Galatians","Ephesians","Philippians","Colossians",
 "1 Thessalonians","2 Thessalonians","1 Timothy","2 Timothy","Titus","Philemon",
 "Hebrews","James","1 Peter","2 Peter","1 John","2 John","3 John","Jude","Revelation"
]

# book name anywhere in the line (normalized + aliases)
ALIASES = {
    # TOC / common variants
    "song of songs": "Song of Solomon",
    "songs of solomon": "Song of Solomon",
    "canticles": "Song of Solomon",
    "song of songs ...": "Song of Solomon",
    # Genesis often appears as "The First Book of Moses" / "First Book of Moses, called Genesis"
    "first book of moses": "Genesis",
    "the first book of moses": "Genesis",
    "first book of moses called genesis": "Genesis",
    "second book of moses": "Exodus",
    "the second book of moses": "Exodus",
    "third book of moses": "Leviticus",
    "the third book of moses": "Leviticus",
    "fourth book of moses": "Numbers",
    "the fourth book of moses": "Numbers",
    "fifth book of moses": "Deuteronomy",
    "the fifth book of moses": "Deuteronomy",
    # Psalms variants
    "psalm": "Psalms",
    "psalms of david": "Psalms",
    # Revelation variants
    "apocalypse": "Revelation",
    "revelations": "Revelation",
}