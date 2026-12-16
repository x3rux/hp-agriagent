"""Canonical Gazetteers for Himachal Pradesh Districts, Crops, and Units.

Resolves English, Devanagari Hindi, and spelling variants (e.g. 'Kinnour' -> 'HP_KINNAUR',
'Sirmour' -> 'HP_SIRMAUR', 'Lahaul Spiti' -> 'HP_LAHAUL_SPITI', 'मक्की' -> 'CROP_MAIZE')
using exact alias lookup first and RapidFuzz token-ratio fallback second.
"""

from __future__ import annotations

from functools import lru_cache
import re
from typing import Any, Optional
from rapidfuzz import fuzz, process

# ---------------------------------------------------------------------------
# 1. HP Districts Gazetteer (12 Districts + State Aggregate)
# ---------------------------------------------------------------------------
DISTRICTS: list[dict[str, Any]] = [
    {
        "district_id": "HP_BILASPUR",
        "name_en": "Bilaspur",
        "name_hi": "बिलासपुर",
        "lgd_code": 15,
        "agro_climatic_zone": "Zone-I (Sub-Mountain & Low Hills Subtropical)",
        "aliases": ["bilaspur", "bilas pur", "बिलासपुर"],
    },
    {
        "district_id": "HP_CHAMBA",
        "name_en": "Chamba",
        "name_hi": "चंबा",
        "lgd_code": 16,
        "agro_climatic_zone": "Zone-III (High Hills Temperate Wet)",
        "aliases": ["chamba", "चंबा", "चम्बा"],
    },
    {
        "district_id": "HP_HAMIRPUR",
        "name_en": "Hamirpur",
        "name_hi": "हमीरपुर",
        "lgd_code": 17,
        "agro_climatic_zone": "Zone-I (Sub-Mountain & Low Hills Subtropical)",
        "aliases": ["hamirpur", "hamirpu", "हमीरपुर"],
    },
    {
        "district_id": "HP_KANGRA",
        "name_en": "Kangra",
        "name_hi": "कांगड़ा",
        "lgd_code": 18,
        "agro_climatic_zone": "Zone-II (Mid Hills Sub-Humid)",
        "aliases": ["kangra", "rkangra", "कांगड़ा", "कांगडा", "dharamshala", "palampur"],
    },
    {
        "district_id": "HP_KINNAUR",
        "name_en": "Kinnaur",
        "name_hi": "किन्नौर",
        "lgd_code": 19,
        "agro_climatic_zone": "Zone-IV (High Hills Temperate Dry)",
        "aliases": ["kinnaur", "kinnour", "kinour", "kinn-aur", "kinn- aur", "किन्नौर", "reckong peo"],
    },
    {
        "district_id": "HP_KULLU",
        "name_en": "Kullu",
        "name_hi": "कुल्लू",
        "lgd_code": 20,
        "agro_climatic_zone": "Zone-III (High Hills Temperate Wet)",
        "aliases": ["kullu", "kulu", "कुल्लू", "kullu valley"],
    },
    {
        "district_id": "HP_LAHAUL_SPITI",
        "name_en": "Lahaul & Spiti",
        "name_hi": "लाहौल और स्पीति",
        "lgd_code": 21,
        "agro_climatic_zone": "Zone-IV (High Hills Temperate Dry)",
        "aliases": [
            "lahaul & spiti",
            "lahaul and spiti",
            "lahaul spiti",
            "lahaul-spiti",
            "l/spiti",
            "l / spiti",
            "lahul & spiti",
            "lahul and spiti",
            "lahul spiti",
            "l&s",
            "l & s",
            "l. & s.",
            "लाहौल और स्पीति",
            "लाहौल स्पीति",
            "लाहौल-स्पीति",
        ],
    },
    {
        "district_id": "HP_MANDI",
        "name_en": "Mandi",
        "name_hi": "मंडी",
        "lgd_code": 22,
        "agro_climatic_zone": "Zone-II (Mid Hills Sub-Humid)",
        "aliases": ["mandi", "मंडी", "मण्डी", "sundernagar"],
    },
    {
        "district_id": "HP_SHIMLA",
        "name_en": "Shimla",
        "name_hi": "शिमला",
        "lgd_code": 24,
        "agro_climatic_zone": "Zone-III (High Hills Temperate Wet)",
        "aliases": ["shimla", "simla", "शिमला", "rohru", "kotkhai", "theog"],
    },
    {
        "district_id": "HP_SIRMAUR",
        "name_en": "Sirmaur",
        "name_hi": "सिरमौर",
        "lgd_code": 23,
        "agro_climatic_zone": "Zone-II (Mid Hills Sub-Humid)",
        "aliases": ["sirmaur", "sirmour", "sirmur", "सिरमौर", "nahan", "paonta sahib"],
    },
    {
        "district_id": "HP_SOLAN",
        "name_en": "Solan",
        "name_hi": "सोलन",
        "lgd_code": 25,
        "agro_climatic_zone": "Zone-II (Mid Hills Sub-Humid)",
        "aliases": ["solan", "सोलन", "nauni"],
    },
    {
        "district_id": "HP_UNA",
        "name_en": "Una",
        "name_hi": "ऊना",
        "lgd_code": 26,
        "agro_climatic_zone": "Zone-I (Sub-Mountain & Low Hills Subtropical)",
        "aliases": ["una", "ऊना", "उना"],
    },
    {
        "district_id": "HP_STATE",
        "name_en": "Himachal Pradesh (State Total)",
        "name_hi": "हिमाचल प्रदेश (कुल)",
        "lgd_code": 2,
        "agro_climatic_zone": "All Zones (State Aggregate)",
        "aliases": [
            "himachal pradesh",
            "h.p.",
            "hp",
            "hp_state",
            "state total",
            "total",
            "grand total",
            "total h.p.",
            "all districts",
            "कुल",
            "हिमाचल प्रदेश",
            "हि० प्र०",
            "हि.प्र.",
        ],
    },
]

# ---------------------------------------------------------------------------
# 2. HP Crops Gazetteer (Focus Crops + Full Horticulture & Field Crop Coverage)
# ---------------------------------------------------------------------------
CROPS: list[dict[str, Any]] = [
    {
        "crop_id": "CROP_APPLE",
        "name_en": "Apple",
        "name_hi": "सेब",
        "category": "Horticulture (Temperate Fruit)",
        "default_season": "Annual",
        "is_focus_crop": True,
        "aliases": ["apple", "apples", "सेब", "सेि", "seb"],
    },
    {
        "crop_id": "CROP_POTATO",
        "name_en": "Potato",
        "name_hi": "आलू",
        "category": "Field Crop / Vegetable",
        "default_season": "Kharif",
        "is_focus_crop": True,
        "aliases": ["potato", "potatoes", "seed potato", "आलू", "aaloo", "alu"],
    },
    {
        "crop_id": "CROP_WHEAT",
        "name_en": "Wheat",
        "name_hi": "गेहूं",
        "category": "Field Crop (Rabi)",
        "default_season": "Rabi",
        "is_focus_crop": True,
        "aliases": ["wheat", "गेहूं", "गेहूँ", "gehun", "gehu"],
    },
    {
        "crop_id": "CROP_MAIZE",
        "name_en": "Maize",
        "name_hi": "मक्की",
        "category": "Field Crop (Kharif)",
        "default_season": "Kharif",
        "is_focus_crop": True,
        "aliases": ["maize", "corn", "मक्की", "मक्का", "makki", "makka"],
    },
    {
        "crop_id": "CROP_PADDY",
        "name_en": "Paddy (Rice)",
        "name_hi": "धान",
        "category": "Field Crop (Kharif)",
        "default_season": "Kharif",
        "is_focus_crop": True,
        "aliases": ["paddy", "rice", "paddy (rice)", "धान", "चावल", "dhan", "chawal"],
    },
    {
        "crop_id": "CROP_TOMATO",
        "name_en": "Tomato",
        "name_hi": "टमाटर",
        "category": "Vegetable (Kharif)",
        "default_season": "Kharif",
        "is_focus_crop": True,
        "aliases": ["tomato", "tomatoes", "टमाटर", "tamatar"],
    },
    {
        "crop_id": "CROP_GINGER",
        "name_en": "Ginger",
        "name_hi": "अदरक",
        "category": "Spice / Cash Crop",
        "default_season": "Kharif",
        "is_focus_crop": True,
        "aliases": ["ginger", "green ginger", "अदरक", "अदरक हरा", "adrak"],
    },
    {
        "crop_id": "CROP_WALNUT",
        "name_en": "Walnut",
        "name_hi": "अखरोट",
        "category": "Horticulture (Nut)",
        "default_season": "Annual",
        "is_focus_crop": True,
        "aliases": ["walnut", "walnuts", "dry walnut", "अखरोट", "akhrot"],
    },
    {
        "crop_id": "CROP_PLUM",
        "name_en": "Plum",
        "name_hi": "प्लम",
        "category": "Horticulture (Stone Fruit)",
        "default_season": "Annual",
        "is_focus_crop": True,
        "aliases": ["plum", "plums", "प्लम", "आलूबुखारा", "alubukhara"],
    },
    {
        "crop_id": "CROP_PEAR",
        "name_en": "Pear",
        "name_hi": "नाशपाती",
        "category": "Horticulture (Pome Fruit)",
        "default_season": "Annual",
        "is_focus_crop": True,
        "aliases": ["pear", "pears", "नाशपाती", "नािपािी", "nashpati"],
    },
    {
        "crop_id": "CROP_MANGO",
        "name_en": "Mango",
        "name_hi": "आम",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": True,
        "aliases": ["mango", "mangoes", "आम", "aam"],
    },
    {
        "crop_id": "CROP_MUSHROOM",
        "name_en": "Mushroom",
        "name_hi": "मशरूम (खुम्ब)",
        "category": "Horticulture (Specialty)",
        "default_season": "Annual",
        "is_focus_crop": True,
        "aliases": ["mushroom", "mushrooms", "button mushroom", "मशरूम", "खुम्ब", "khumb"],
    },
    # Field crops, Millets, Pulses, Vegetables & Group Totals
    {
        "crop_id": "CROP_BARLEY",
        "name_en": "Barley",
        "name_hi": "जौ",
        "category": "Field Crop (Rabi)",
        "default_season": "Rabi",
        "is_focus_crop": False,
        "aliases": ["barley", "जौ", "jau"],
    },
    {
        "crop_id": "CROP_RAGI",
        "name_en": "Ragi (Finger Millet)",
        "name_hi": "रागी",
        "category": "Field Crop (Millet)",
        "default_season": "Kharif",
        "is_focus_crop": False,
        "aliases": ["ragi", "finger millet", "mandua", "रागी", "मंडुआ"],
    },
    {
        "crop_id": "CROP_SMALL_MILLETS",
        "name_en": "Small Millets",
        "name_hi": "छोटे अनाज",
        "category": "Field Crop (Millet)",
        "default_season": "Kharif",
        "is_focus_crop": False,
        "aliases": ["small millets", "common millets", "millets", "छोटे अनाज", "छोटे आनाज"],
    },
    {
        "crop_id": "CROP_GRAM",
        "name_en": "Gram (Chickpea)",
        "name_hi": "चना",
        "category": "Pulse (Rabi)",
        "default_season": "Rabi",
        "is_focus_crop": False,
        "aliases": ["gram", "chickpea", "bengal gram", "चना", "chana"],
    },
    {
        "crop_id": "CROP_RAJMASH",
        "name_en": "Rajmash (Kidney Bean)",
        "name_hi": "राजमाश",
        "category": "Pulse (Kharif)",
        "default_season": "Kharif",
        "is_focus_crop": False,
        "aliases": ["rajmash", "rajma", "kidney bean", "राजमाश", "राजमा"],
    },
    {
        "crop_id": "CROP_PEAS",
        "name_en": "Green Peas",
        "name_hi": "मटर",
        "category": "Vegetable",
        "default_season": "Rabi",
        "is_focus_crop": False,
        "aliases": ["peas", "green peas", "garden pea", "pea", "मटर", "matar"],
    },
    {
        "crop_id": "CROP_GARLIC",
        "name_en": "Garlic",
        "name_hi": "लहसुन",
        "category": "Spice / Vegetable",
        "default_season": "Rabi",
        "is_focus_crop": False,
        "aliases": ["garlic", "लहसुन", "िहसुन", "lahsun"],
    },
    {
        "crop_id": "CROP_CAULIFLOWER",
        "name_en": "Cauliflower & Cabbage",
        "name_hi": "फूलगोभी",
        "category": "Vegetable",
        "default_season": "Rabi",
        "is_focus_crop": False,
        "aliases": [
            "cauliflower",
            "cabbage",
            "cole crops",
            "फूलगोभी",
            "पत्ता गोभी",
            "फूलगोभी/पत्ता गोभी",
            "गोभी",
        ],
    },
    {
        "crop_id": "CROP_MUSTARD",
        "name_en": "Rapeseed & Mustard",
        "name_hi": "सरसों",
        "category": "Oilseed (Rabi)",
        "default_season": "Rabi",
        "is_focus_crop": False,
        "aliases": ["mustard", "rapeseed", "rapeseed & mustard", "sarson", "सरसों", "तोरिया"],
    },
    {
        "crop_id": "CROP_PULSES",
        "name_en": "Pulses (Dalhan)",
        "name_hi": "दलहन",
        "category": "Field Crop (Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": [
            "pulses",
            "total pulses",
            "दलहन",
            "दालें",
            "दाले",
            "दालें {खरीफ}",
            "दालें {रबी}",
            "दालें (खरीफ)",
            "दालें (रबी)",
            "dalhan",
        ],
    },
    {
        "crop_id": "CROP_OILSEEDS",
        "name_en": "Oilseeds (Tilhan)",
        "name_hi": "तिलहन",
        "category": "Field Crop (Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["oilseeds", "oil seeds", "total oilseeds", "तिलहन", "tilhan"],
    },
    {
        "crop_id": "CROP_VEGETABLES",
        "name_en": "Vegetables (Sabziyan)",
        "name_hi": "सब्जियां",
        "category": "Vegetable (Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": [
            "vegetables",
            "other vegetables",
            "सब्जियां",
            "सब्जियाँ",
            "सबच्जिया",
            "सबजियां",
            "सब्जी",
            "sabzi",
        ],
    },
    {
        "crop_id": "CROP_FOODGRAINS",
        "name_en": "Total Foodgrains",
        "name_hi": "कुल खाद्यान्न",
        "category": "Field Crop (Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": [
            "foodgrains",
            "total foodgrains",
            "total cereals",
            "खाद्यान्न",
            "कुल खाद्यान्न",
            "कुल अनाज",
            "कुल {खरीफ+रबी}",
            "कुल (खरीफ+रबी)",
        ],
    },
    {
        "crop_id": "CROP_TOTAL_KHARIF",
        "name_en": "Total Kharif Foodgrains",
        "name_hi": "कुल खरीफ",
        "category": "Field Crop (Group)",
        "default_season": "Kharif",
        "is_focus_crop": False,
        "aliases": ["total kharif", "कुल खरीफ"],
    },
    {
        "crop_id": "CROP_TOTAL_RABI",
        "name_en": "Total Rabi Foodgrains",
        "name_hi": "कुल रबी",
        "category": "Field Crop (Group)",
        "default_season": "Rabi",
        "is_focus_crop": False,
        "aliases": ["total rabi", "कुल रबी"],
    },
    # Full eUdyan HP Horticulture Fruit, Nut & Citrus Coverage (Zero Dropped Crops)
    {
        "crop_id": "CROP_PEACH",
        "name_en": "Peach",
        "name_hi": "आड़ू",
        "category": "Horticulture (Stone Fruit)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["peach", "peaches", "आड़ू", "aadu"],
    },
    {
        "crop_id": "CROP_APRICOT",
        "name_en": "Apricot",
        "name_hi": "खुमानी",
        "category": "Horticulture (Stone Fruit)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["apricot", "apricots", "खुमानी", "khumani"],
    },
    {
        "crop_id": "CROP_CHERRY",
        "name_en": "Cherry",
        "name_hi": "चेरी",
        "category": "Horticulture (Stone Fruit)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["cherry", "cherries", "चेरी"],
    },
    {
        "crop_id": "CROP_KIWI",
        "name_en": "Kiwi",
        "name_hi": "कीवी",
        "category": "Horticulture (Temperate Fruit)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["kiwi", "kiwi fruit", "kiwifruit", "कीवी"],
    },
    {
        "crop_id": "CROP_POMEGRANATE",
        "name_en": "Pomegranate",
        "name_hi": "अनार",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["pomegranate", "anardana", "अनार", "दाड़ू"],
    },
    {
        "crop_id": "CROP_ALMOND",
        "name_en": "Almond",
        "name_hi": "बादाम",
        "category": "Horticulture (Nut)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["almond", "almonds", "बादाम"],
    },
    {
        "crop_id": "CROP_GREEN_ALMOND",
        "name_en": "Green Almond",
        "name_hi": "हरा बादाम",
        "category": "Horticulture (Nut)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["g. almond", "g.almond", "green almond", "हरा बादाम"],
    },
    {
        "crop_id": "CROP_PECANNUT",
        "name_en": "Pecan Nut",
        "name_hi": "पेकन नट",
        "category": "Horticulture (Nut)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["pecannut", "pecan nut", "pecan", "पेकन नट"],
    },
    {
        "crop_id": "CROP_HAZELNUT",
        "name_en": "Hazelnut",
        "name_hi": "हेज़लनट",
        "category": "Horticulture (Nut)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["hazelnut", "hazeulnut", "hazulnut", "hazel nut", "bhotia badam"],
    },
    {
        "crop_id": "CROP_CHESTNUT",
        "name_en": "Chestnut",
        "name_hi": "चेस्टनट",
        "category": "Horticulture (Nut)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["chestnut", "chest nut", "horse chestnut"],
    },
    {
        "crop_id": "CROP_PERSIMMON",
        "name_en": "Persimmon",
        "name_hi": "जापानी फल",
        "category": "Horticulture (Temperate Fruit)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["persimmon", "japani phal", "जापानी फल"],
    },
    {
        "crop_id": "CROP_STRAWBERRY",
        "name_en": "Strawberry",
        "name_hi": "स्ट्रॉबेरी",
        "category": "Horticulture (Berry)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["strawberry", "strawberries", "स्ट्रॉबेरी"],
    },
    {
        "crop_id": "CROP_OLIVE",
        "name_en": "Olive",
        "name_hi": "जैतून",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["olive", "olives", "जैतून"],
    },
    {
        "crop_id": "CROP_GRAPES",
        "name_en": "Grapes",
        "name_hi": "अंगूर",
        "category": "Horticulture (Vine Fruit)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["grapes", "grape", "अंगूर"],
    },
    {
        "crop_id": "CROP_LITCHI",
        "name_en": "Litchi",
        "name_hi": "लीची",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["litchi", "lychee", "लीची"],
    },
    {
        "crop_id": "CROP_GUAVA",
        "name_en": "Guava",
        "name_hi": "अमरूद",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["guava", "amrood", "अमरूद"],
    },
    {
        "crop_id": "CROP_AONLA",
        "name_en": "Aonla (Indian Gooseberry)",
        "name_hi": "आंवला",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["aonla", "amla", "indian gooseberry", "आंवला"],
    },
    {
        "crop_id": "CROP_PAPAYA",
        "name_en": "Papaya",
        "name_hi": "पपीता",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["papaya", "पपीता"],
    },
    {
        "crop_id": "CROP_BANANA",
        "name_en": "Banana",
        "name_hi": "केला",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["banana", "plantain", "केला"],
    },
    {
        "crop_id": "CROP_LOQUAT",
        "name_en": "Loquat",
        "name_hi": "लोकाट",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["loquat", "लोकाट"],
    },
    {
        "crop_id": "CROP_BER",
        "name_en": "Ber (Indian Jujube)",
        "name_hi": "बेर",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["ber", "jujube", "बेर"],
    },
    {
        "crop_id": "CROP_FIG",
        "name_en": "Fig",
        "name_hi": "अंजीर",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["fig", "anjeer", "अंजीर"],
    },
    {
        "crop_id": "CROP_JACKFRUIT",
        "name_en": "Jackfruit",
        "name_hi": "कटहल",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["jackfruit", "jack fruit", "kathal", "कटहल"],
    },
    {
        "crop_id": "CROP_SAPOTA",
        "name_en": "Sapota (Chikoo)",
        "name_hi": "चीकू",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["sapota", "spota", "chikoo", "चीकू"],
    },
    {
        "crop_id": "CROP_BAEL",
        "name_en": "Bael",
        "name_hi": "बेल",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["bael", "beal", "wood apple", "बेल"],
    },
    {
        "crop_id": "CROP_JAMUN",
        "name_en": "Jamun",
        "name_hi": "जामुन",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["jamun", "java plum", "जामुन"],
    },
    {
        "crop_id": "CROP_KARONDA",
        "name_en": "Karonda",
        "name_hi": "करौंदा",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["karonda", "करौंदा"],
    },
    {
        "crop_id": "CROP_HARAD",
        "name_en": "Harad (Myrobalan)",
        "name_hi": "हरड़",
        "category": "Horticulture (Medicinal Fruit)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["harad", "harar", "हरड़"],
    },
    {
        "crop_id": "CROP_BAHERHA",
        "name_en": "Baherha (Beleric)",
        "name_hi": "बहेड़ा",
        "category": "Horticulture (Medicinal Fruit)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["baherha", "bahera", "बहेड़ा"],
    },
    {
        "crop_id": "CROP_DEON",
        "name_en": "Deon (Artocarpus lakoocha)",
        "name_hi": "देयों",
        "category": "Horticulture (Subtropical)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["deon", "dheu", "lakoocha", "देयों"],
    },
    # Distinct Citrus Species + Aggregate Citrus Total
    {
        "crop_id": "CROP_ORANGE_KINNOW",
        "name_en": "Orange / Kinnow",
        "name_hi": "संतरा / किन्नू",
        "category": "Horticulture (Citrus)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["orange/kinnow", "orange / kinnow", "kinnow", "orange", "mandarin", "संतरा", "किन्नू"],
    },
    {
        "crop_id": "CROP_MALTA",
        "name_en": "Malta / Mosambi (Sweet Orange)",
        "name_hi": "माल्टा / मौसम्बी",
        "category": "Horticulture (Citrus)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": [
            "malta/mausammi",
            "malta/musambi",
            "malta / mosambi",
            "malta",
            "mosambi",
            "sweet orange",
            "माल्टा",
            "मौसम्बी",
        ],
    },
    {
        "crop_id": "CROP_KAGZI_LIME",
        "name_en": "Kagzi Lime",
        "name_hi": "कागजी नींबू",
        "category": "Horticulture (Citrus)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["kagzi lime", "b./k. lime", "b/k lime", "lime", "lemon", "कागजी नींबू"],
    },
    {
        "crop_id": "CROP_GALGAL",
        "name_en": "Galgal (Hill Lemon)",
        "name_hi": "गलगल",
        "category": "Horticulture (Citrus)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["galgal", "hill lemon", "गलगल"],
    },
    {
        "crop_id": "CROP_GRAPEFRUIT",
        "name_en": "Grapefruit",
        "name_hi": "चकोतरा",
        "category": "Horticulture (Citrus)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["grape fruit", "grapefruit", "pomelo", "चकोतरा"],
    },
    {
        "crop_id": "CROP_CITRUS_TOTAL",
        "name_en": "Citrus (All)",
        "name_hi": "नींबू वर्गीय फल",
        "category": "Horticulture (Citrus Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["citrus", "total citrus", "cirtus", "नींबू वर्गीय फल", "नींबू"],
    },
    # eUdyan Horticulture Sub-Group Totals & Grand Totals
    {
        "crop_id": "CROP_OTHER_TEMPERATE_FRUITS",
        "name_en": "Other Temperate Fruits (OTF)",
        "name_hi": "अन्य शीतोष्ण फल",
        "category": "Horticulture (Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["otf", "other temperate fruits", "total temperate fruits"],
    },
    {
        "crop_id": "CROP_NUTS_AND_DRY_FRUITS",
        "name_en": "Nuts & Dry Fruits",
        "name_hi": "मेवे एवं सूखे फल",
        "category": "Horticulture (Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["n&d", "nuts & dry", "nuts and dry fruits", "total nuts & dry fruits"],
    },
    {
        "crop_id": "CROP_OTHER_SUBTROPICAL_FRUITS",
        "name_en": "Other Sub-Tropical Fruits (OSTF)",
        "name_hi": "अन्य उपोष्ण फल",
        "category": "Horticulture (Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["ostf", "other sub-tropical fruits", "other subtropical fruits", "total sub-tropical fruits"],
    },
    {
        "crop_id": "CROP_OTHER_FRUITS",
        "name_en": "Other Fruits",
        "name_hi": "अन्य फल",
        "category": "Horticulture (Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": ["other fruit", "other fruits", "misc fruits", "अन्य फल"],
    },
    {
        "crop_id": "CROP_ALL_FRUITS",
        "name_en": "All Fruits (Total Horticulture Fruit)",
        "name_hi": "कुल फल",
        "category": "Horticulture (Group)",
        "default_season": "Annual",
        "is_focus_crop": False,
        "aliases": [
            "all fruits",
            "total fruits",
            "grand total",
            "total",
            "कुल फल",
        ],
    },
]

# ---------------------------------------------------------------------------
# 3. Units Gazetteer & Multipliers
# ---------------------------------------------------------------------------
UNITS: list[dict[str, Any]] = [
    {
        "unit_id": "HA",
        "symbol": "ha",
        "dimension": "area",
        "to_base_multiplier": 1.0,
        "base_unit": "ha",
        "aliases": ["ha", "hect", "hect.", "hectare", "hectares", "हेक्टेयर", "हैक्टेयर", "हे."],
    },
    {
        "unit_id": "THOUSAND_HA",
        "symbol": "'000 ha",
        "dimension": "area",
        "to_base_multiplier": 1000.0,
        "base_unit": "ha",
        "aliases": [
            "000 ha",
            "'000 ha",
            "thousand ha",
            "thousand hectares",
            "हजार हेक्टेयर",
            "000 हेक्टेयर",
            "000 हैक्टेयर",
            "हजार हे.",
        ],
    },
    {
        "unit_id": "LAKH_HA",
        "symbol": "Lakh ha",
        "dimension": "area",
        "to_base_multiplier": 100000.0,
        "base_unit": "ha",
        "aliases": ["lakh ha", "lakh hectares", "लाख हेक्टेयर"],
    },
    {
        "unit_id": "MT",
        "symbol": "MT",
        "dimension": "mass",
        "to_base_multiplier": 1.0,
        "base_unit": "MT",
        "aliases": ["mt", "m.t.", "metric ton", "metric tonnes", "tonnes", "tons", "मीट्रिक टन", "टन"],
    },
    {
        "unit_id": "THOUSAND_MT",
        "symbol": "'000 MT",
        "dimension": "mass",
        "to_base_multiplier": 1000.0,
        "base_unit": "MT",
        "aliases": [
            "000 mt",
            "'000 mt",
            "thousand mt",
            "thousand tonnes",
            "हजार मीट्रिक टन",
            "हजार टन",
            "000 मीट्रिक टन",
        ],
    },
    {
        "unit_id": "LAKH_MT",
        "symbol": "Lakh MT",
        "dimension": "mass",
        "to_base_multiplier": 100000.0,
        "base_unit": "MT",
        "aliases": ["lakh mt", "lakh tonnes", "लाख टन", "लाख मीट्रिक टन"],
    },
    {
        "unit_id": "QUINTAL",
        "symbol": "Qtl",
        "dimension": "mass",
        "to_base_multiplier": 0.1,
        "base_unit": "MT",
        "aliases": ["qtl", "quintal", "quintals", "क्विंटल"],
    },
    {
        "unit_id": "MT_PER_HA",
        "symbol": "MT/ha",
        "dimension": "yield",
        "to_base_multiplier": 1.0,
        "base_unit": "MT/ha",
        "aliases": ["mt/ha", "t/ha", "tonnes/ha"],
    },
    {
        "unit_id": "KG_PER_HA",
        "symbol": "kg/ha",
        "dimension": "yield",
        "to_base_multiplier": 0.001,
        "base_unit": "MT/ha",
        "aliases": ["kg/ha", "kgs/ha", "किलोग्राम प्रति हेक्टेयर"],
    },
]

# Build fast lookup maps
_DISTRICT_ALIAS_MAP: dict[str, dict[str, Any]] = {}
_DISTRICT_LGD_MAP: dict[str, int] = {}
for d in DISTRICTS:
    _DISTRICT_ALIAS_MAP[d["district_id"].lower()] = d
    _DISTRICT_ALIAS_MAP[d["name_en"].lower()] = d
    _DISTRICT_ALIAS_MAP[d["name_hi"]] = d
    _DISTRICT_LGD_MAP[d["district_id"]] = d["lgd_code"]
    _DISTRICT_LGD_MAP[d["name_en"].lower()] = d["lgd_code"]
    for a in d["aliases"]:
        _DISTRICT_ALIAS_MAP[a.lower().strip()] = d


def get_lgd_code(district_id_or_name: str) -> Optional[int]:
    """Return official Local Government Directory (LGD) integer code for an HP district."""
    if not district_id_or_name:
        return None
    if district_id_or_name in _DISTRICT_LGD_MAP:
        return _DISTRICT_LGD_MAP[district_id_or_name]
    resolved = resolve_district(district_id_or_name)
    if resolved:
        return resolved.get("lgd_code")
    return None


_CROP_ALIAS_MAP: dict[str, dict[str, Any]] = {}
for c in CROPS:
    _CROP_ALIAS_MAP[c["crop_id"].lower()] = c
    _CROP_ALIAS_MAP[c["name_en"].lower()] = c
    _CROP_ALIAS_MAP[c["name_hi"]] = c
    for a in c["aliases"]:
        _CROP_ALIAS_MAP[a.lower().strip()] = c


def _clean_label(raw: str) -> str:
    """Strip numbering prefixes like '1.', 'I.', '(a)', extra spaces, and punctuation."""
    if not raw:
        return ""
    s = str(raw).strip()
    # Ignore pure numbers / column indices
    if re.fullmatch(r"[\d\.\-\(\)\[\]\{\}\s]+", s):
        return ""
    s = re.sub(r"^[\(\[]?[0-9IVXivx]{1,4}[\)\]\.\-:]\s*", "", s)
    s = re.sub(r"\s+", " ", s)
    s = s.strip(" .:-_/\t\n\r`")
    if re.fullmatch(r"[\d\W]+", s):
        return ""
    return s


@lru_cache(maxsize=4096)
def resolve_district(raw_name: str, fuzzy_threshold: int = 80) -> Optional[dict[str, Any]]:
    """Resolve a raw district string (English, Hindi, or misspelled) to canonical district dict."""
    cleaned = _clean_label(raw_name)
    if not cleaned:
        return None
    low = cleaned.lower()

    # 1. Exact alias match
    if low in _DISTRICT_ALIAS_MAP:
        return _DISTRICT_ALIAS_MAP[low]
    if cleaned in _DISTRICT_ALIAS_MAP:
        return _DISTRICT_ALIAS_MAP[cleaned]

    # 2. Substring check for compound strings like "District: Shimla (HP)"
    for alias, entry in _DISTRICT_ALIAS_MAP.items():
        if len(alias) >= 4 and alias in low:
            return entry

    # 3. Fuzzy match against aliases
    choices = list(_DISTRICT_ALIAS_MAP.keys())
    match = process.extractOne(low, choices, scorer=fuzz.WRatio)
    if match and match[1] >= fuzzy_threshold:
        return _DISTRICT_ALIAS_MAP[match[0]]

    return None


@lru_cache(maxsize=4096)
def resolve_crop(raw_name: str, fuzzy_threshold: int = 82) -> Optional[dict[str, Any]]:
    """Resolve a raw crop name (English or Hindi) to canonical crop dict."""
    cleaned = _clean_label(raw_name)
    if not cleaned:
        return None
    low = cleaned.lower()

    if low in _CROP_ALIAS_MAP:
        return _CROP_ALIAS_MAP[low]
    if cleaned in _CROP_ALIAS_MAP:
        return _CROP_ALIAS_MAP[cleaned]

    # Strip trailing parenthetical qualifiers like "Wheat (गेहूं)" or "दालें {खरीफ}"
    base_part = re.split(r"[\(\{\[]", cleaned)[0].strip()
    if base_part:
        if base_part.lower() in _CROP_ALIAS_MAP:
            return _CROP_ALIAS_MAP[base_part.lower()]
        if base_part in _CROP_ALIAS_MAP:
            return _CROP_ALIAS_MAP[base_part]

    for alias, entry in _CROP_ALIAS_MAP.items():
        if len(alias) >= 4 and (
            re.search(rf"\b{re.escape(alias)}\b", low) or alias in cleaned
        ):
            return entry

    choices = list(_CROP_ALIAS_MAP.keys())
    match = process.extractOne(low, choices, scorer=fuzz.WRatio)
    if match and match[1] >= fuzzy_threshold:
        return _CROP_ALIAS_MAP[match[0]]

    return None


def normalize_unit(raw_unit: str, metric: str = "area") -> tuple[str, float]:
    """Return (canonical_base_unit, multiplier_to_base) from raw unit text."""
    u = (raw_unit or "").strip().lower()
    if any(k in u for k in ["lakh", "लाख"]):
        if metric == "area" or "ha" in u or "हे" in u or "है" in u:
            return ("ha", 100000.0)
        if metric == "production" or "mt" in u or "टन" in u or "ton" in u:
            return ("MT", 100000.0)
    if any(k in u for k in ["000", "०००", "thousand", "हजार", "हज़ार"]):
        if metric == "area" or "ha" in u or "हे" in u or "है" in u:
            return ("ha", 1000.0)
        if metric == "production" or "mt" in u or "टन" in u or "ton" in u:
            return ("MT", 1000.0)
    if "qtl" in u or "quintal" in u or "क्विंटल" in u:
        return ("MT", 0.1)
    if "kg/ha" in u:
        return ("MT/ha", 0.001)
    if metric == "area":
        return ("ha", 1.0)
    if metric == "production":
        return ("MT", 1.0)
    return ("MT/ha", 1.0)
