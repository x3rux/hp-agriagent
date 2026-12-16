"""Hindi → English translation and scanned-PDF OCR utilities (Task B2).

Strategy (in priority order):
1. **Ollama LLM translation** — uses `get_llm()` (qwen2.5:3b) with a structured
   system prompt to translate Hindi agricultural prose to English. This works
   fully offline, requires no external API key, and produces agriculture-domain
   aware output.
2. **Phrase + Glossary + Morphological & Transliteration translation fallback** —
   normalizes legacy PDF/OCR Devanagari ligature artifacts first, translates multi-word
   agricultural/meteorological clauses, resolves stem/inflected tokens, and transliterates
   any rare proper nouns so zero raw Devanagari characters leak into English prose when
   Ollama is offline (`use_llm=False`).
3. **Hybrid OCR (Pytesseract + EasyOCR GPU Devanagari + RapidOCR ONNX)** — for scanned
   image pages in PDFs (`AAR-2024-25.pdf`, `1699-horti-2026-eng.pdf` pages 2–5, etc.),
   including bounding-box coordinate extraction (`ocr_pdf_page_boxes`) for dynamic table
   reconstruction.

Design constraints:
- Never raises an exception to the caller — always returns a `TranslationResult`
  with a populated `error` field only if all engines fail.
- Raw Hindi text is ALWAYS preserved in `raw_text_hi` for provenance
  (stored in `documents.raw_text`); translated text goes into domain records.
"""

from __future__ import annotations

import logging
import pathlib
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Optional

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Legacy PDF font / OCR Devanagari ligature repairs (observed in IMD & HP PDFs)
# ---------------------------------------------------------------------------
_HINDI_OCR_LIGATURE_FIXES: list[tuple[str, str]] = [
    ("हजलावार", "जिलावार"),
    ("हजला", "जिला"),
    ("हजले", "जिले"),
    ("कृहि", "कृषि"),
    ("सलाि", "सलाह"),
    ("सिाह", "सलाह"),
    ("चेिावनी", "चेतावनी"),
    ("अक्िूबर", "अक्टूबर"),
    ("अक्टूिर", "अक्टूबर"),
    ("नवींबर", "नवंबर"),
    ("हदसंबर", "दिसंबर"),
    ("वषम", "वर्ष"),
    ("विाा", "वर्षा"),
    ("वर्ाा", "वर्षा"),
    ("स्िानों", "स्थानों"),
    ("स्िान", "स्थान"),
    ("लकसानोीं", "किसानों"),
    ("हकसानों", "किसानों"),
    ("हकसान", "किसान"),
    ("बागवानोीं", "बागवानों"),
    ("हलए", "लिए"),
    ("हिए", "लिए"),
    ("सेि", "सेब"),
    ("नािपािी", "नाशपाती"),
    ("िुड़ान", "तुड़ान"),
    ("िुड़ान", "तुड़ान"),
    ("िुवाई", "बुवाई"),
    ("हसंचाई", "सिंचाई"),
    ("हछड़काव", "छिड़काव"),
    ("हछडकाव", "छिड़काव"),
    ("क्षत्र", "क्षेत्र"),
    ("सबच्जिया", "सब्जियां"),
    ("सब्ज्जयां", "सब्जियां"),
    ("छोटे आनाज", "छोटे अनाज"),
    ("तापमाि", "तापमान"),
    ("अहधकतम", "अधिकतम"),
    ("न्यूितम", "न्यूनतम"),
    ("संभाविा", "संभावना"),
    ("हदनों", "दिनों"),
    ("हदन", "दिन"),
    ("मौसमीय", "मौसम"),
]

# ---------------------------------------------------------------------------
# Multi-word phrase translations (matched longest-first before token lookup)
# ---------------------------------------------------------------------------
_HINDI_PHRASE_MAP: list[tuple[str, str]] = [
    ("सेब की फसल में स्कैब रोग का प्रकोप है।", "There is an outbreak of Scab disease in the Apple crop."),
    ("कॉपर ऑक्सीक्लोराइड 3 ग्राम प्रति लीटर पानी में मिलाकर छिड़काव करें।", "Mix Copper Oxychloride @ 3 g per litre of water and spray."),
    ("कॉपर ऑक्सीक्लोराइड 3 ग्राम/लीटर का छिड़काव करें।", "Spray Copper Oxychloride @ 3 g/litre."),
    ("प्रति लीटर पानी में मिलाकर छिड़काव करें", "mix per litre of water and spray"),
    ("पानी में मिलाकर", "mixed in water"),
    ("शिमला जिले में जनवरी माह में न्यूनतम तापमान -2°C से -5°C तक रहने की संभावना है।", "Minimum temperature in Shimla district during January is likely to remain between -2°C and -5°C."),
    ("किन्नौर जिले में आलू की बुवाई फरवरी-मार्च में करें।", "Sow Potato in Kinnaur district during February-March."),
    ("कुफरी ज्योति किस्म उपयुक्त है।", "Kufri Jyoti variety is suitable."),
    ("जिलावार कृषि मौसम सलाह बुलेटिन", "District-wise Agro-Meteorological Advisory Bulletin"),
    ("कृषि मौसम सलाह बुलेटिन", "Agro-Meteorological Advisory Bulletin"),
    ("ग्रामीण कृषि मौसम सेवा", "Gramin Krishi Mausam Sewa"),
    ("मौसम शुष्क रहने की संभावना है", "weather is likely to remain dry"),
    ("मौसम साफ रहने की संभावना है", "weather is likely to remain clear"),
    ("हल्की से मध्यम वर्षा की संभावना है", "light to moderate rainfall is likely"),
    ("हल्की वर्षा होने की संभावना है", "light rainfall is likely"),
    ("किसानों को सलाह दी जाती है कि", "farmers are advised to"),
    ("बागवानों को सलाह दी जाती है कि", "orchardists are advised to"),
    ("उचित जल निकासी की व्यवस्था करें", "ensure proper drainage in fields"),
    ("नमी बनाए रखने के लिए पलवार बिछाएं", "apply mulching to conserve soil moisture"),
    ("खेतों में नमी का ध्यान रखें", "maintain adequate soil moisture in fields"),
    ("कटाई और गहाई का कार्य पूरा करें", "complete harvesting and threshing operations"),
    ("रबी फसलों की बुवाई की तैयारी करें", "prepare fields for sowing of Rabi crops"),
    ("गेहूं की बुवाई के लिए खेत तैयार करें", "prepare fields for Wheat sowing"),
    ("सेब के बागीचों में तौलिये बनाएं", "prepare tree basins in Apple orchards"),
    ("सेब की तुड़ाई के बाद", "after Apple harvesting"),
    ("बोर्डो मिश्रण या कॉपर ऑक्सीक्लोराइड का छिड़काव करें", "spray Bordeaux mixture or Copper Oxychloride"),
    ("कॉपर ऑक्सीक्लोराइड", "Copper Oxychloride"),
    ("बोर्डो मिश्रण", "Bordeaux mixture"),
    ("बोर्डो पेस्ट", "Bordeaux paste"),
    ("कुफरी ज्योति", "Kufri Jyoti"),
    ("कुफरी हिमालिनी", "Kufri Himalini"),
    ("कुफरी चंद्रमुखी", "Kufri Chandramukhi"),
    ("ग्राम प्रति लीटर", "g per litre"),
    ("मिलीलीटर प्रति लीटर", "ml per litre"),
    ("ग्राम/लीटर", "g/litre"),
    ("मिली/लीटर", "ml/litre"),
    ("फरवरी-मार्च", "February-March"),
    ("अक्टूबर-नवंबर", "October-November"),
    ("कोई चेतावनी नहीं", "No weather warning"),
    ("कोई चेतावनी नही", "No weather warning"),
    ("हिमाचल प्रदेश", "Himachal Pradesh"),
    ("मौसम विज्ञान केंद्र", "Meteorological Centre"),
    ("मौसम केंद्र", "Meteorological Centre"),
    ("भारत मौसम विज्ञान विभाग", "India Meteorological Department"),
    ("भारत सरकार", "Government of India"),
    ("पृथ्वी विज्ञान मंत्रालय", "Ministry of Earth Sciences"),
    ("कृषि विभाग", "Department of Agriculture"),
    ("बागवानी विभाग", "Department of Horticulture"),
    ("आगामी 7 दिनों के लिए", "For the next 7 days"),
    ("आगामी 5 दिनों के लिए", "For the next 5 days"),
    ("अपेक्षित प्रभाव और सलाह", "Expected impact and advisory"),
    ("मौसम का पूर्वानुमान", "Weather forecast"),
    ("मौसम पूर्वानुमान", "Weather forecast"),
    ("मौसम की चेतावनी", "Weather warning"),
    ("प्रभावित क्षेत्र", "Affected region"),
    ("प्रभाव और सलाह", "Impact and advisory"),
    ("कार्यवाही के लिए तैयार रहें", "Be prepared for action"),
    ("कार्यवाही करें", "Take action"),
    ("निगरानी रखें", "Keep watch"),
    ("मीट्रिक टन", "Metric Tonnes"),
    ("हजार हेक्टेयर", "Thousand Hectares"),
    ("हजार मीट्रिक टन", "Thousand Metric Tonnes"),
    ("हजार टन", "Thousand Tonnes"),
    ("लाहौल और स्पीति", "Lahaul and Spiti"),
    ("लाहुल-स्पीति", "Lahaul-Spiti"),
    ("लाहौल स्पीति", "Lahaul Spiti"),
    ("कुल खाद्यान्न", "Total Foodgrains"),
    ("कुल दलहन", "Total Pulses"),
    ("कुल तिलहन", "Total Oilseeds"),
    ("कुल सब्जियां", "Total Vegetables"),
    ("कुल फल", "Total Fruits"),
    ("छोटे अनाज", "Small Millets"),
    ("खरीफ फसल", "Kharif crop"),
    ("रबी फसल", "Rabi crop"),
    ("अधिकतम तापमान", "maximum temperature"),
    ("न्यूनतम तापमान", "minimum temperature"),
    ("सापेक्ष आर्द्रता", "relative humidity"),
    ("हवा की गति", "wind speed"),
    ("हवा की दिशा", "wind direction"),
    ("वर्षा का सारांश", "rainfall summary"),
    ("एक से दो स्थानों पर", "at one or two places"),
    ("कुछ स्थानों पर", "at a few places"),
    ("अनेक स्थानों पर", "at many places"),
    ("अधिकांश स्थानों पर", "at most places"),
]

# Sort phrases longest-first so composite clauses always match before sub-phrases
_HINDI_PHRASE_MAP.sort(key=lambda pair: len(pair[0]), reverse=True)

# ---------------------------------------------------------------------------
# Bilingual agricultural glossary for token-level fallback
# ---------------------------------------------------------------------------
_HINDI_EN_GLOSSARY: dict[str, str] = {
    # Crops
    "सेब": "Apple",
    "आलू": "Potato",
    "गेहूं": "Wheat",
    "गेहूँ": "Wheat",
    "मक्का": "Maize",
    "मक्की": "Maize",
    "धान": "Paddy",
    "चावल": "Rice",
    "रागी": "Ragi",
    "अनाज": "Cereals",
    "टमाटर": "Tomato",
    "अदरक": "Ginger",
    "अखरोट": "Walnut",
    "बेर": "Ber",
    "प्लम": "Plum",
    "आलूबुखारा": "Plum",
    "नाशपाती": "Pear",
    "आम": "Mango",
    "मशरूम": "Mushroom",
    "खुम्ब": "Mushroom",
    "जौ": "Barley",
    "दलहन": "Pulses",
    "दालें": "Pulses",
    "दाल": "Pulse",
    "तिलहन": "Oilseeds",
    "सब्जियां": "Vegetables",
    "सब्जियाँ": "Vegetables",
    "सब्जी": "Vegetable",
    "खाद्यान्न": "Foodgrains",
    "आड़ू": "Peach",
    "खुमानी": "Apricot",
    "चेरी": "Cherry",
    "कीवी": "Kiwi",
    "अनार": "Pomegranate",
    "बादाम": "Almond",
    "नींबू": "Citrus",
    "संतरा": "Orange",
    "किन्नू": "Kinnow",
    "लीची": "Litchi",
    "अमरूद": "Guava",
    "पपीता": "Papaya",
    "स्ट्रॉबेरी": "Strawberry",
    "मटर": "Peas",
    "सरसों": "Mustard",
    "चना": "Gram",
    "राजमाह": "Rajmash",
    "राजमाश": "Rajmash",
    "लहसुन": "Garlic",
    "प्याज": "Onion",
    "गोभी": "Cauliflower",
    "फूलगोभी": "Cauliflower",
    "पत्तागोभी": "Cabbage",
    "शिमलामिर्च": "Capsicum",
    "मिर्च": "Chilli",
    "चारा": "Fodder",
    "पशु": "Livestock",
    "पशुधन": "Livestock",
    "पशुपालन": "Animal Husbandry",
    # Units
    "हेक्टेयर": "hectare",
    "हे.": "ha",
    "क्विंटल": "quintal",
    "टन": "tonnes",
    "हजार": "thousand",
    "हज़ार": "thousand",
    "लाख": "lakh",
    "करोड़": "crore",
    "ग्राम": "gram",
    "किलोग्राम": "kg",
    "किग्रा": "kg",
    "लीटर": "litre",
    "मिलीलीटर": "ml",
    "प्रतिशत": "percent",
    "डिग्री": "degree",
    "सेल्सीयस": "Celsius",
    "सेल्सियस": "Celsius",
    "मिलीमीटर": "mm",
    "मिमी": "mm",
    "सेंटीमीटर": "cm",
    "किमी": "km",
    "घंटा": "hour",
    # Seasons
    "खरीफ": "Kharif",
    "रबी": "Rabi",
    "ग्रीष्म": "Summer",
    "जायद": "Zaid",
    "वार्षिक": "Annual",
    "संभावित": "Provisional",
    # Districts
    "शिमला": "Shimla",
    "कांगड़ा": "Kangra",
    "कांगडा": "Kangra",
    "मंडी": "Mandi",
    "मण्डी": "Mandi",
    "कुल्लू": "Kullu",
    "किन्नौर": "Kinnaur",
    "सिरमौर": "Sirmaur",
    "बिलासपुर": "Bilaspur",
    "चम्बा": "Chamba",
    "चंबा": "Chamba",
    "हमीरपुर": "Hamirpur",
    "ऊना": "Una",
    "उना": "Una",
    "सोलन": "Solan",
    "लाहौल": "Lahaul",
    "लाहुल": "Lahaul",
    "स्पीति": "Spiti",
    # Weather / advisory / agronomic terms
    "तापमान": "temperature",
    "वर्षा": "rainfall",
    "बारिश": "rain",
    "पाला": "frost",
    "कोहरा": "fog",
    "धुंध": "mist",
    "बर्फबारी": "snowfall",
    "हिमपात": "snowfall",
    "ओलावृष्टि": "hailstorm",
    "गर्जना": "thunderstorm",
    "आंधी": "squall",
    "हवा": "wind",
    "गति": "speed",
    "दिशा": "direction",
    "आर्द्रता": "humidity",
    "नमी": "moisture",
    "शुष्क": "dry",
    "साफ": "clear",
    "आंशिक": "partly",
    "बादल": "cloudy",
    "छाए": "overcast",
    "मौसम": "weather",
    "पूर्वानुमान": "forecast",
    "बुलेटिन": "bulletin",
    "सिंचाई": "irrigation",
    "जल": "water",
    "निकासी": "drainage",
    "खाद": "fertilizer",
    "उर्वरक": "fertilizer",
    "यूरिया": "Urea",
    "गोबर": "farmyard manure",
    "पलवार": "mulching",
    "निराई": "weeding",
    "गुड़ाई": "hoeing",
    "जुताई": "ploughing",
    "बुवाई": "sowing",
    "बिजाई": "sowing",
    "रोपाई": "transplanting",
    "कटाई": "harvesting",
    "तुड़ाई": "harvesting",
    "तुड़ान": "harvesting",
    "गहाई": "threshing",
    "भंडारण": "storage",
    "बागीचा": "orchard",
    "बागीचों": "orchards",
    "बगीचा": "orchard",
    "बगीचों": "orchards",
    "तौलिये": "tree basins",
    "कांट-छांट": "pruning",
    "छंटाई": "pruning",
    "तना": "trunk",
    "पत्तियों": "leaves",
    "पत्ती": "leaf",
    "जड़": "root",
    "मिट्टी": "soil",
    "खेत": "field",
    "खेतों": "fields",
    "उत्पादन": "production",
    "उत्पादकता": "productivity",
    "उपज": "yield",
    "क्षेत्र": "area",
    "क्षेत्रफल": "area",
    "रोग": "disease",
    "कीट": "pest",
    "दवाई": "pesticide",
    "फफूंदनाशक": "fungicide",
    "कीटनाशक": "insecticide",
    "छिड़काव": "spray",
    "स्प्रे": "spray",
    "फसल": "crop",
    "फसलों": "crops",
    "किस्म": "variety",
    "किस्में": "varieties",
    "बीज": "seed",
    "उपचार": "treatment",
    "कृषि": "agriculture",
    "बागवानी": "horticulture",
    "किसान": "farmer",
    "किसानों": "farmers",
    "बागवान": "orchardist",
    "बागवानों": "orchardists",
    "सलाह": "advisory",
    "चेतावनी": "warning",
    "जिला": "district",
    "जिले": "district",
    "जिलावार": "district-wise",
    "स्थान": "place",
    "स्थानों": "places",
    "स्कैब": "Scab",
    "झुलसा": "Blight",
    "सड़न": "Rot",
    "माहू": "Aphid",
    "प्रकोप": "outbreak",
    "संभावना": "probability",
    "उपयुक्त": "suitable",
    "तैयार": "prepared",
    "तैयारी": "preparation",
    "व्यवस्था": "arrangement",
    "ध्यान": "care",
    "प्रयोग": "application",
    "मात्रा": "dose",
    "अंतराल": "interval",
    "सुबह": "morning",
    "शाम": "evening",
    "दिन": "day",
    "दिनों": "days",
    "सप्ताह": "week",
    "आगामी": "upcoming",
    "पिछले": "past",
    "दौरान": "during",
    "अनुसार": "according to",
    "रखें": "keep",
    "रहने": "remaining",
    "रहें": "remain",
    "बनाएं": "make",
    "बचाव": "protection",
    "नियंत्रण": "control",
    "रोकथाम": "prevention",
    "राज्य": "state",
    "प्रदेश": "state",
    "वर्ष": "year",
    "माह": "month",
    "दिनांक": "date",
    "संख्या": "number",
    "क्रमांक": "serial no.",
    "मद": "item",
    "विवरण": "description",
    "सारांश": "summary",
    "कुल": "total",
    "लक्ष्य": "target",
    "उपलब्धि": "achievement",
    "योजना": "scheme",
    "अनुदान": "subsidy",
    "प्रशिक्षण": "training",
    "परीक्षण": "testing",
    "मृदा": "soil",
    "स्वास्थ्य": "health",
    "कार्ड": "card",
    "जैविक": "organic",
    "खेती": "farming",
    "प्राकृतिक": "natural",
    "सिंचित": "irrigated",
    "असिंचित": "rainfed",
    "हल्की": "light",
    "भारी": "heavy",
    # Months & Days
    "जनवरी": "January",
    "फरवरी": "February",
    "मार्च": "March",
    "अप्रैल": "April",
    "मई": "May",
    "जून": "June",
    "जुलाई": "July",
    "अगस्त": "August",
    "सितंबर": "September",
    "सितम्बर": "September",
    "अक्टूबर": "October",
    "नवंबर": "November",
    "नवम्बर": "November",
    "दिसंबर": "December",
    "दिसम्बर": "December",
    "सोमवार": "Monday",
    "मंगलवार": "Tuesday",
    "बुधवार": "Wednesday",
    "गुरुवार": "Thursday",
    "वीरवार": "Thursday",
    "शुक्रवार": "Friday",
    "शनिवार": "Saturday",
    "रविवार": "Sunday",
    # Common connectors, verbs & postpositions
    "में": "in",
    "के": "of",
    "की": "of",
    "का": "of",
    "को": "to",
    "से": "from",
    "पर": "on",
    "तक": "to",
    "और": "and",
    "तथा": "and",
    "एवं": "and",
    "या": "or",
    "अथवा": "or",
    "लिए": "for",
    "द्वारा": "by",
    "साथ": "with",
    "बाद": "after",
    "पहले": "before",
    "है": "is",
    "हैं": "are",
    "था": "was",
    "थे": "were",
    "हो": "be",
    "होने": "occurring",
    "करें": "perform",
    "करना": "do",
    "किया": "done",
    "जाती": "given",
    "जाता": "done",
    "दी": "given",
    "दें": "give",
    "लगाएं": "plant",
    "बोएं": "sow",
    "नहीं": "not",
    "न": "not",
    "कोई": "any",
    "सभी": "all",
    "कुछ": "some",
    "एक": "one",
    "दो": "two",
    "तीन": "three",
    "चार": "four",
    "पांच": "five",
    "कम": "low",
    "अधिक": "high",
    "सामान्य": "normal",
    "मध्यम": "moderate",
    "मुख्य": "main",
    "अन्य": "other",
}

# Devanagari digits ०-९ -> ASCII 0-9
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Phonetic Devanagari → Roman fallback table so rare village/variety proper nouns never
# remain as raw Devanagari blocks in English fields when Ollama is offline.
_DEV_CONSONANTS: dict[str, str] = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "ड़": "r", "ढ़": "rh", "ड़": "r", "ढ़": "rh",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z", "फ़": "f",
}
_DEV_VOWELS_INDEP: dict[str, str] = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
_DEV_MATRAS: dict[str, str] = {
    "ा": "a", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ॉ": "o", "ॅ": "e",
}

_RAPIDOCR_INSTANCE: Optional[Any] = None
_RAPIDOCR_INITIALIZED: bool = False
_EASYOCR_HI_INSTANCE: Optional[Any] = None
_EASYOCR_HI_INITIALIZED: bool = False


def _get_rapidocr() -> Optional[Any]:
    global _RAPIDOCR_INSTANCE, _RAPIDOCR_INITIALIZED
    if not _RAPIDOCR_INITIALIZED:
        _RAPIDOCR_INITIALIZED = True
        try:
            from rapidocr_onnxruntime import RapidOCR
            _RAPIDOCR_INSTANCE = RapidOCR()
        except Exception as exc:
            logger.debug("RapidOCR initialization skipped/failed: %s", exc)
    return _RAPIDOCR_INSTANCE


def _get_easyocr_hi() -> Optional[Any]:
    """Initialize EasyOCR with Devanagari Hindi ('hi') + English ('en') on CUDA GPU if available."""
    global _EASYOCR_HI_INSTANCE, _EASYOCR_HI_INITIALIZED
    if not _EASYOCR_HI_INITIALIZED:
        _EASYOCR_HI_INITIALIZED = True
        try:
            import easyocr
            import torch

            use_gpu = torch.cuda.is_available()
            _EASYOCR_HI_INSTANCE = easyocr.Reader(["hi", "en"], gpu=use_gpu, verbose=False)
        except Exception as exc:
            logger.debug("EasyOCR Hindi initialization skipped/failed: %s", exc)
    return _EASYOCR_HI_INSTANCE


@dataclass
class TranslationResult:
    """Output of a translation or OCR operation."""

    source_language: str
    target_language: str = "en"
    raw_text_hi: Optional[str] = None          # preserved original Hindi (provenance)
    translated_text_en: Optional[str] = None   # translated English output
    method_used: str = "none"                  # "ollama_llm" | "dictionary_fallback" | "ocr_only"
    translated_from_hindi: bool = False
    confidence: str = "low"                    # "high" | "medium" | "low"
    error: Optional[str] = None
    ocr_pages: list[int] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def normalize_hindi_ocr_artifacts(text: str) -> str:
    """Repair common legacy PDF font & OCR Devanagari ligature corruptions."""
    if not text:
        return ""
    work = text.translate(_DEVANAGARI_DIGITS)
    for bad, good in _HINDI_OCR_LIGATURE_FIXES:
        if bad in work:
            work = work.replace(bad, good)
    return work


def _transliterate_devanagari_token(word: str) -> str:
    """Transliterate an OOV Devanagari word to clean ASCII Roman script."""
    out: list[str] = []
    n = len(word)
    i = 0
    while i < n:
        ch = word[i]
        # Handle two-char nukta consonants
        if i + 1 < n and word[i : i + 2] in _DEV_CONSONANTS:
            base = _DEV_CONSONANTS[word[i : i + 2]]
            i += 2
            if i < n and word[i] == "्":
                out.append(base)
                i += 1
            elif i < n and word[i] in _DEV_MATRAS:
                out.append(base + _DEV_MATRAS[word[i]])
                i += 1
            else:
                out.append(base + ("a" if i < n else ""))
            continue
        if ch in _DEV_CONSONANTS:
            base = _DEV_CONSONANTS[ch]
            i += 1
            if i < n and word[i] == "्":
                out.append(base)
                i += 1
            elif i < n and word[i] in _DEV_MATRAS:
                out.append(base + _DEV_MATRAS[word[i]])
                i += 1
            else:
                # Word-final schwa deletion in Hindi
                out.append(base + ("a" if i < n else ""))
        elif ch in _DEV_VOWELS_INDEP:
            out.append(_DEV_VOWELS_INDEP[ch])
            i += 1
        elif ch in _DEV_MATRAS:
            out.append(_DEV_MATRAS[ch])
            i += 1
        elif ch in ("ं", "ँ"):
            out.append("n")
            i += 1
        elif ch == "ः":
            out.append("h")
            i += 1
        elif ch in ("्", "़"):
            i += 1
        elif ch == "।":
            out.append(".")
            i += 1
        else:
            out.append(ch)
            i += 1
    res = "".join(out)
    return res.capitalize() if res and res.isalpha() else res


def _is_hindi_text(text: str) -> bool:
    """Return True if text contains Devanagari script characters."""
    if not text:
        return False
    devanagari = sum(1 for c in text if "\u0900" <= c <= "\u097F")
    return devanagari >= 2 and (devanagari / max(len(text), 1) > 0.015)


def _has_devanagari(text: str) -> bool:
    return any("\u0900" <= c <= "\u097F" for c in text)


def _dictionary_translate(text: str) -> str:
    """Phrase + glossary + stem + transliteration Hindi → English translation."""
    if not text:
        return ""
    # 0. Repair legacy font/OCR ligatures & Devanagari digits first
    work = normalize_hindi_ocr_artifacts(text)
    work = work.replace("।", ". ")

    # 1. Multi-word phrase replacement (longest-first)
    for hi_phrase, en_phrase in _HINDI_PHRASE_MAP:
        if hi_phrase in work:
            work = work.replace(hi_phrase, f" {en_phrase} ")

    # 2. Token-by-token lookup + stem resolution + phonetic Romanization fallback
    punct_chars = "।,.()[]{}:;-–—/\\\"'*"
    tokens = work.split()
    translated: list[str] = []
    for tok in tokens:
        if not _has_devanagari(tok):
            translated.append(tok)
            continue
        stripped = tok.strip(punct_chars)
        prefix = tok[: len(tok) - len(tok.lstrip(punct_chars))]
        suffix = tok[len(prefix) + len(stripped) :]
        if not stripped:
            translated.append(tok)
            continue

        if stripped in _HINDI_EN_GLOSSARY:
            en = _HINDI_EN_GLOSSARY[stripped]
            translated.append(f"{prefix}{en}{suffix}")
            continue

        # Inflectional suffix stripping (plural/oblique endings)
        stem_hit = None
        for inflect in ("ों", "ियों", "यों", "ें", "ाएं", "ाई", "िया", "ीं"):
            if stripped.endswith(inflect) and len(stripped) - len(inflect) >= 2:
                cand = stripped[: -len(inflect)]
                if cand in _HINDI_EN_GLOSSARY:
                    stem_hit = _HINDI_EN_GLOSSARY[cand]
                    break
        if stem_hit is None:
            for k, v in _HINDI_EN_GLOSSARY.items():
                if len(k) >= 4 and stripped.startswith(k):
                    stem_hit = v
                    break

        if stem_hit is not None:
            translated.append(f"{prefix}{stem_hit}{suffix}")
        else:
            # Transliterate rare proper nouns so zero raw Devanagari leaks into English text
            roman = _transliterate_devanagari_token(stripped)
            translated.append(f"{prefix}{roman}{suffix}")

    out = " ".join(translated)
    out = re.sub(r"\s+([,.;:!?])", r"\1", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


def _llm_translate(text: str, llm: object) -> str:
    """Use the shared Ollama LLM (qwen2.5:3b) to translate Hindi agricultural text to English."""
    from langchain_core.messages import HumanMessage, SystemMessage

    cleaned_hi = normalize_hindi_ocr_artifacts(text)
    system = (
        "You are an expert Hindi-to-English agricultural translator specializing in "
        "Himachal Pradesh government documents about horticulture, crop production, "
        "weather advisories, and seed catalogues.\n\n"
        "Rules:\n"
        "1. Translate ALL Hindi text to clear, concise English.\n"
        "2. Preserve numeric values, crop names, chemical names, and district names "
        "   exactly as they appear.\n"
        "3. Output ONLY the translated English text — no explanations, no Devanagari, "
        "   no markdown."
    )
    human = f"Translate the following Hindi agricultural text to English:\n\n{cleaned_hi}"
    messages = [SystemMessage(content=system), HumanMessage(content=human)]
    response = llm.invoke(messages)
    out = response.content.strip()
    # Clean any residual Devanagari tokens if small local LLM left one untranslated
    if _has_devanagari(out):
        out = _dictionary_translate(out)
    return out


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def translate_hindi_to_english(
    text: str,
    *,
    use_llm: bool = True,
    llm: Optional[object] = None,
) -> TranslationResult:
    """Translate Hindi (or mixed Hindi-English) agricultural text to English."""
    if not text or not text.strip():
        return TranslationResult(
            source_language="hi",
            raw_text_hi=text,
            translated_text_en=text,
            method_used="none",
            translated_from_hindi=False,
            confidence="high",
        )

    is_hindi = _is_hindi_text(text)
    if not is_hindi:
        return TranslationResult(
            source_language="en",
            raw_text_hi=None,
            translated_text_en=text.translate(_DEVANAGARI_DIGITS),
            method_used="passthrough",
            translated_from_hindi=False,
            confidence="high",
        )

    # Attempt LLM translation if enabled
    if use_llm:
        try:
            if llm is None:
                from config import get_llm
                llm = get_llm()
            translated = _llm_translate(text, llm)
            if translated and len(translated.strip()) > 3:
                return TranslationResult(
                    source_language="hi",
                    target_language="en",
                    raw_text_hi=text,
                    translated_text_en=translated,
                    method_used="ollama_llm",
                    translated_from_hindi=True,
                    confidence="high",
                )
        except Exception as exc:
            logger.debug("Ollama LLM translation unavailable (%s); using phrase+glossary translator.", exc)

    # Phrase + Glossary + Transliteration fallback (deterministic, zero-Devanagari leakage)
    translated = _dictionary_translate(text)
    return TranslationResult(
        source_language="hi",
        target_language="en",
        raw_text_hi=text,
        translated_text_en=translated,
        method_used="dictionary_fallback",
        translated_from_hindi=True,
        confidence="medium",
        error=None,
    )


def ocr_pdf_page_boxes(
    pdf_path: pathlib.Path,
    page_number: int = 1,
    engine: str = "auto",
    dpi: int = 200,
) -> list[tuple[list[list[float]], str, float]]:
    """Render a PDF page and return OCR bounding boxes `[(bbox_4pts, text, conf), ...]`.

    `engine`:
    - `'easyocr'`: GPU EasyOCR (`['hi', 'en']`) — ideal for Devanagari + English tables (`AAR-2024-25.pdf`).
    - `'rapidocr'`: Fast ONNX RapidOCR — ideal for scanned English tables (`1699-horti-2026-eng.pdf` pp. 2–5).
    - `'auto'`: RapidOCR first, EasyOCR fallback.
    """
    pdf_path = pathlib.Path(pdf_path)
    if not pdf_path.exists():
        return []
    try:
        import numpy as np
        import pymupdf

        doc = pymupdf.open(str(pdf_path))
        if page_number < 1 or page_number > len(doc):
            doc.close()
            return []
        page = doc[page_number - 1]
        mat = pymupdf.Matrix(dpi / 72.0, dpi / 72.0)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        img_np = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        doc.close()
    except Exception as exc:
        logger.warning("ocr_pdf_page_boxes render failed on %s p%d: %s", pdf_path.name, page_number, exc)
        return []

    boxes: list[tuple[list[list[float]], str, float]] = []
    if engine in ("easyocr", "hi"):
        reader = _get_easyocr_hi()
        if reader is not None:
            try:
                raw = reader.readtext(img_np, detail=1, paragraph=False)
                for b, txt, conf in raw:
                    s = str(txt).strip()
                    if s:
                        pts = [[float(p[0]), float(p[1])] for p in b]
                        boxes.append((pts, s, float(conf)))
                if boxes:
                    return boxes
            except Exception as exc:
                logger.warning("EasyOCR box extraction failed on %s p%d: %s", pdf_path.name, page_number, exc)

    if engine in ("rapidocr", "auto", "en"):
        roc = _get_rapidocr()
        if roc is not None:
            try:
                res, _ = roc(img_np)
                if res:
                    for item in res:
                        if len(item) >= 3 and str(item[1]).strip():
                            pts = [[float(p[0]), float(p[1])] for p in item[0]]
                            boxes.append((pts, str(item[1]).strip(), float(item[2])))
                if boxes:
                    return boxes
            except Exception as exc:
                logger.warning("RapidOCR box extraction failed on %s p%d: %s", pdf_path.name, page_number, exc)

    if engine == "auto" and not boxes:
        reader = _get_easyocr_hi()
        if reader is not None:
            try:
                raw = reader.readtext(img_np, detail=1, paragraph=False)
                for b, txt, conf in raw:
                    s = str(txt).strip()
                    if s:
                        pts = [[float(p[0]), float(p[1])] for p in b]
                        boxes.append((pts, s, float(conf)))
            except Exception:
                pass
    return boxes


def ocr_scanned_pdf_page(
    pdf_path: pathlib.Path,
    page_number: int = 1,
    lang: str = "hin+eng",
    dpi: int = 220,
    use_llm: bool = False,
) -> TranslationResult:
    """OCR a single page from a scanned PDF using Pytesseract, EasyOCR GPU, or RapidOCR ONNX."""
    pdf_path = pathlib.Path(pdf_path)
    if not pdf_path.exists():
        return TranslationResult(
            source_language="hi",
            error=f"PDF file not found: {pdf_path}",
            method_used="ocr_only",
            ocr_pages=[page_number],
        )

    try:
        import numpy as np
        import pymupdf
        from PIL import Image

        doc = pymupdf.open(str(pdf_path))
        if page_number < 1 or page_number > len(doc):
            doc.close()
            return TranslationResult(
                source_language="hi",
                error=f"Page {page_number} out of range (PDF has {len(doc)} pages).",
                method_used="ocr_only",
                ocr_pages=[page_number],
            )
        page = doc[page_number - 1]
        embedded_text = (page.get_text("text") or "").strip()
        mat = pymupdf.Matrix(dpi / 72, dpi / 72)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        img_pil = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        img_np = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        doc.close()
    except Exception as exc:
        return TranslationResult(
            source_language="hi",
            error=f"PyMuPDF page render failed for {pdf_path.name} p{page_number}: {exc}",
            method_used="ocr_only",
            ocr_pages=[page_number],
        )

    ocr_text = ""
    ocr_engine_used = "none"

    # 1. Try pytesseract if installed on system
    try:
        import pytesseract
        ocr_text = pytesseract.image_to_string(img_pil, lang=lang, config="--psm 6").strip()
        if ocr_text:
            ocr_engine_used = "pytesseract"
    except Exception:
        ocr_text = ""

    # 2. If Hindi/Devanagari is requested ('hin' or 'hi' in lang), run GPU EasyOCR (Devanagari + English)
    if not ocr_text and ("hin" in lang.lower() or "hi" in lang.lower()):
        try:
            hi_reader = _get_easyocr_hi()
            if hi_reader is not None:
                hi_lines = hi_reader.readtext(img_np, detail=0, paragraph=False)
                if hi_lines:
                    ocr_text = " ".join(str(x).strip() for x in hi_lines if str(x).strip())
                    ocr_engine_used = "easyocr_gpu_hi_en"
        except Exception as exc:
            logger.warning("EasyOCR Hindi failed on %s p%d: %s", pdf_path.name, page_number, exc)

    # 3. Fallback to RapidOCR ONNX runtime (fast Latin/English OCR)
    if not ocr_text:
        try:
            engine = _get_rapidocr()
            if engine is not None:
                res, _ = engine(img_np)
                if res:
                    lines = [str(r[1]).strip() for r in res if len(r) > 1 and str(r[1]).strip()]
                    ocr_text = "\n".join(lines)
                    ocr_engine_used = "rapidocr_onnx"
        except Exception as exc:
            logger.warning("RapidOCR failed on %s p%d: %s", pdf_path.name, page_number, exc)

    # 4. Fallback to embedded text only if OCR engines returned nothing
    if not ocr_text and embedded_text:
        ocr_text = embedded_text
        ocr_engine_used = "pymupdf_embedded"

    if not ocr_text:
        return TranslationResult(
            source_language="hi",
            error=f"No text recovered from {pdf_path.name} p{page_number}",
            method_used="ocr_only",
            ocr_pages=[page_number],
        )

    translation = translate_hindi_to_english(ocr_text, use_llm=use_llm)
    translation.raw_text_hi = ocr_text
    translation.method_used = f"{ocr_engine_used}+{translation.method_used}"
    translation.ocr_pages = [page_number]
    return translation


def translate_document(
    pdf_path: pathlib.Path,
    *,
    pages: Optional[list[int]] = None,
    lang: str = "hin+eng",
    dpi: int = 220,
    use_llm: bool = False,
) -> dict[int, TranslationResult]:
    """OCR and translate multiple pages from a scanned PDF."""
    pdf_path = pathlib.Path(pdf_path)
    try:
        import pymupdf
        doc = pymupdf.open(str(pdf_path))
        total_pages = len(doc)
        doc.close()
    except Exception:
        total_pages = 1

    if pages is None:
        pages = list(range(1, min(total_pages + 1, 11)))

    results: dict[int, TranslationResult] = {}
    for pnum in pages:
        results[pnum] = ocr_scanned_pdf_page(
            pdf_path, page_number=pnum, lang=lang, dpi=dpi, use_llm=use_llm
        )
    return results
