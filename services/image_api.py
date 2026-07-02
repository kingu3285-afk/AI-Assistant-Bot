"""
Image service — generation and editing via Pollinations AI (100% free, no API key).

Generation:  GET  https://image.pollinations.ai/prompt/{prompt}
Editing:     GET  https://image.pollinations.ai/prompt/{prompt}?image={url}

For image-to-image, we proxy the user's Telegram photo through a temporary
anonymous file host (0x0.st) so that the bot token is never exposed to any
third-party service.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import urllib.parse

import aiohttp

from config import POLLINATIONS_BASE_URL

logger = logging.getLogger(__name__)

# ── Quality suffix ─────────────────────────────────────────────────────────────
VISUAL_SYSTEM_INSTRUCTION = (
    "As a visual scene expert: interpret the following as a photorealistic image "
    "description, focus only on visual elements, ignore non-visual words"
)
QUALITY_SUFFIX = (
    "photorealistic, high quality, cinematic, 8k, highly detailed, sharp focus"
)

# ── Pattern detection ──────────────────────────────────────────────────────────
ARABIC_PATTERN = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")

VERSUS_PATTERN = re.compile(
    r"^(.+?)\s+(?:ضد|مقارنة\s*(?:بين|مع)?|مقابل|vs\.?|versus)\s+(.+)$",
    re.IGNORECASE | re.UNICODE,
)

BEFORE_AFTER_PATTERN = re.compile(
    r"(?:(.+?)\s+)?(?:قبل\s+وبعد|قبل\s+و\s+بعد|before\s+(?:and\s+)?after)(?:\s+(.+))?",
    re.IGNORECASE | re.UNICODE,
)

TRANSFORMATION_CONTEXT: dict[str, tuple[str, str]] = {
    "التجديد": ("old, worn-out, outdated", "freshly renovated, modern, clean"),
    "تجديد": ("old, worn-out, outdated", "freshly renovated, modern, clean"),
    "renovation": ("old, dilapidated, run-down", "beautifully renovated, modern"),
    "الإصلاح": ("damaged, broken, deteriorated", "fully repaired, restored"),
    "إصلاح": ("damaged, broken", "repaired, restored like new"),
    "البناء": ("empty land, construction site", "completed modern building"),
    "خسارة الوزن": ("overweight, unhealthy body", "slim, fit, athletic body"),
    "فقدان الوزن": ("overweight, heavy body", "slim, toned, healthy body"),
    "weight loss": ("overweight, heavy body", "slim, toned, athletic body"),
    "diet": ("overweight person", "slim fit person after diet"),
    "اللياقة": ("out of shape, unfit body", "muscular, fit, healthy body"),
    "fitness": ("out of shape body", "muscular, toned, athletic body"),
    "المكياج": ("bare natural face without makeup", "beautifully made-up face"),
    "makeup": ("bare natural face", "beautifully made-up glamorous face"),
    "الشعر": ("untidy, dull, damaged hair", "styled, shiny, healthy hair"),
    "hair": ("messy, dull hair", "perfectly styled, shiny, healthy hair"),
    "التصميم": ("plain, undesigned space", "beautifully designed, elegant modern space"),
    "design": ("plain, boring design", "stunning, modern, professional design"),
    "الزراعة": ("dry, barren, desert land", "lush green fertile farm with crops"),
    "التشجير": ("barren dry land", "lush green forest with trees"),
    "النظافة": ("dirty, messy, cluttered space", "clean, tidy, spotless organized space"),
    "cleaning": ("dirty, messy room", "clean, sparkling, organized room"),
}

ARABIC_SPLIT_PATTERN = re.compile(
    r"\s+و(?=\S)|\s+و\s+|\s+مع\s+|\s+وكذلك\s+|\s+إلى\s+جانب\s+|\s+بجانب\s+|[،,]\s*"
)

CITY_LANDMARKS: dict[str, str] = {
    "الرياض": "Riyadh city skyline with Kingdom Centre Tower, Al Faisaliah Tower at night",
    "جدة": "Jeddah waterfront Corniche with King Fahd Fountain and Al-Balad at sunset",
    "مكة": "Masjid al-Haram in Mecca with Kaaba and Abraj Al-Bait Towers",
    "المدينة": "Al-Masjid an-Nabawi Prophet's Mosque in Medina with green dome",
    "الدمام": "Dammam city by the Arabian Gulf coast with King Fahd Causeway",
    "الطائف": "Taif city among rose gardens and mountains in Saudi Arabia",
    "أبها": "Abha mountain city in Asir region with green terraced hills and fog",
    "دبي": "Dubai skyline with Burj Khalifa, Palm Jumeirah, and Dubai Marina at golden hour",
    "أبوظبي": "Abu Dhabi with Sheikh Zayed Grand Mosque and Louvre Abu Dhabi",
    "الشارقة": "Sharjah city with Al Noor Mosque and Khalid Lagoon waterfront",
    "الكويت": "Kuwait City skyline with Kuwait Towers and Liberation Tower by the Gulf",
    "الدوحة": "Doha Qatar skyline with Museum of Islamic Art and West Bay skyscrapers",
    "المنامة": "Manama Bahrain with Al Fateh Grand Mosque and Bahrain World Trade Center",
    "مسقط": "Muscat Oman with Sultan Qaboos Grand Mosque and rocky mountains by the sea",
    "القاهرة": "Cairo Egypt with Great Pyramids of Giza, Sphinx, and Nile River at sunset",
    "بيروت": "Beirut Lebanon waterfront Corniche with Pigeon Rocks and city skyline",
    "عمّان": "Amman Jordan with Roman Theatre, Amman Citadel, and city hillsides",
    "بغداد": "Baghdad Iraq with Tigris River and the Abbasid Palace",
    "دمشق": "Damascus Syria old city with Umayyad Mosque and Souq al-Hamidiyya",
    "تونس": "Tunis medina with Zitouna Mosque and white-blue architecture",
    "الرباط": "Rabat Morocco with Hassan Tower and Mausoleum of Mohammed V",
    "الجزائر": "Algiers Algeria white city hillside overlooking the Mediterranean Sea",
    "لندن": "London with Big Ben, Tower Bridge, and Thames River",
    "باريس": "Paris with Eiffel Tower, Louvre Museum, and Seine River at golden hour",
    "نيويورك": "New York City with Statue of Liberty, Empire State Building, and Brooklyn Bridge",
    "طوكيو": "Tokyo with Mount Fuji, Tokyo Skytree, and Shibuya crossing at night",
    "برلين": "Berlin with Brandenburg Gate and Berlin TV Tower",
    "روما": "Rome with Colosseum, Trevi Fountain, and St. Peter's Basilica",
    "إسطنبول": "Istanbul with Hagia Sophia, Blue Mosque, and Bosphorus Strait",
    "موسكو": "Moscow with Red Square, Saint Basil's Cathedral, and Kremlin in winter",
    "بكين": "Beijing with Forbidden City and Great Wall of China",
    "سيدني": "Sydney with Opera House, Harbour Bridge, and blue harbour at sunrise",
    "ميلانو": "Milan with Duomo di Milano cathedral",
    "برشلونة": "Barcelona with Sagrada Família and Mediterranean coastline",
    "سنغافورة": "Singapore with Marina Bay Sands and Gardens by the Bay at night",
    "بانكوك": "Bangkok with Wat Arun temple and Chao Phraya River",
    "مومباي": "Mumbai with Gateway of India and Marine Drive at night",
    "نيودلهي": "New Delhi with Taj Mahal and India Gate",
}

ARABIC_PREPOSITIONS: dict[str, str] = {
    " على ": " on ", " فوق ": " on top of ", " تحت ": " under ",
    " بجانب ": " next to ", " بداخل ": " inside ", " في ": " in ",
    " أمام ": " in front of ", " خلف ": " behind ", " حول ": " around ",
    " قرب ": " near ", " بين ": " between ",
}

ARABIC_TO_ENGLISH: dict[str, str] = {
    "شخص": "person", "رجل": "man", "امرأة": "woman", "طفل": "child",
    "ولد": "boy", "بنت": "girl", "شاب": "young man", "عجوز": "elderly person",
    "قطة": "cat", "كلب": "dog", "أسد": "lion", "نمر": "tiger",
    "فيل": "elephant", "طائر": "bird", "سمكة": "fish", "فراشة": "butterfly",
    "حصان": "horse", "أرنب": "rabbit", "ذئب": "wolf", "دب": "bear",
    "غزال": "deer", "نسر": "eagle", "ببغاء": "parrot",
    "ساعة رولكس": "Rolex luxury watch", "رولكس": "Rolex luxury watch",
    "جوال": "smartphone", "هاتف": "smartphone", "آيفون": "iPhone",
    "لابتوب": "laptop", "كمبيوتر": "computer", "تابلت": "tablet",
    "سماعات": "headphones", "كاميرا": "camera", "تلفزيون": "TV",
    "ساعة": "luxury watch",
    "طاولة": "table", "كرسي": "chair", "أريكة": "sofa", "سرير": "bed",
    "مكتب": "desk", "رف": "shelf", "مرآة": "mirror", "لمبة": "lamp",
    "باب": "door", "نافذة": "window", "سجادة": "carpet",
    "قهوة": "coffee cup", "شاي": "tea", "كوب": "cup", "طبق": "plate",
    "فنجان": "coffee mug", "زجاجة": "bottle", "كيكة": "cake",
    "فاكهة": "fruit", "تفاحة": "apple", "برتقالة": "orange",
    "مدينة": "city", "جبل": "mountain", "بحر": "sea", "غابة": "forest",
    "صحراء": "desert", "نهر": "river", "شاطئ": "beach", "جزيرة": "island",
    "بركان": "volcano", "كهف": "cave", "سهل": "plain", "وادي": "valley",
    "سماء": "sky", "نجوم": "stars", "قمر": "moon", "شمس": "sun",
    "غيوم": "clouds", "قوس قزح": "rainbow", "مطر": "rain", "ثلج": "snow",
    "زهور": "flowers", "وردة": "rose", "شجرة": "tree", "حديقة": "garden",
    "منزل": "house", "جسر": "bridge", "قلعة": "castle", "مسجد": "mosque",
    "برج": "tower", "ناطحة سحاب": "skyscraper", "متجر": "store",
    "سيارة": "car", "دراجة": "motorcycle", "طائرة": "airplane",
    "قارب": "boat", "قطار": "train", "شاحنة": "truck",
    "خيالي": "fantasy", "مستقبلي": "futuristic", "قديم": "ancient",
    "سحري": "magical", "ملون": "colorful", "غامق": "dark", "مضيء": "bright",
    "رومانسي": "romantic", "رعب": "horror", "سلام": "peaceful",
    "فضاء": "space", "كوكب": "planet", "مجرة": "galaxy", "نيزك": "meteor",
    "روبوت": "robot", "تنين": "dragon", "ساحر": "wizard", "مارد": "giant",
    "ليل": "night", "نهار": "daytime", "غروب": "sunset", "شروق": "sunrise",
    "فجر": "dawn", "ظهر": "noon",
    "خشب": "wood", "حجر": "stone", "زجاج": "glass", "معدن": "metal",
    "ذهب": "gold", "فضة": "silver", "رخام": "marble",
    "حقيبة": "bag", "نظارة": "glasses", "عطر": "perfume bottle",
    "خاتم": "ring", "قلادة": "necklace", "حذاء": "shoes",
}

# ── Shared aiohttp session ─────────────────────────────────────────────────────
_session: aiohttp.ClientSession | None = None
_session_lock = asyncio.Lock()


async def _get_session() -> aiohttp.ClientSession:
    global _session
    async with _session_lock:
        if _session is None or _session.closed:
            _session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=90, connect=15)
            )
    return _session


# ── Helper utilities ───────────────────────────────────────────────────────────

def is_arabic(text: str) -> bool:
    return bool(ARABIC_PATTERN.search(text))


def get_city_visual(name: str) -> str:
    stripped = name.strip()
    if stripped in CITY_LANDMARKS:
        return CITY_LANDMARKS[stripped]
    for city_key, landmark in CITY_LANDMARKS.items():
        if city_key in stripped:
            return landmark
    translated = translate_arabic(stripped)
    cleaned = " ".join(ARABIC_PATTERN.sub("", translated).split()).strip()
    return f"{cleaned or stripped} city landmarks and skyline"


def translate_arabic(text: str) -> str:
    result = text
    for ar_prep, en_prep in ARABIC_PREPOSITIONS.items():
        result = result.replace(ar_prep, en_prep)
    for arabic_word, english_word in sorted(
        ARABIC_TO_ENGLISH.items(), key=lambda x: -len(x[0])
    ):
        result = result.replace(arabic_word, english_word)
    return result


def extract_elements(text: str, arabic: bool) -> list[str]:
    if arabic:
        parts = ARABIC_SPLIT_PATTERN.split(text)
    else:
        parts = re.split(
            r"\s+and\s+|\s+with\s+|\s+alongside\s+|,\s*", text, flags=re.IGNORECASE
        )
    return [p.strip() for p in parts if p.strip() and len(p.strip()) > 1]


def compose_multi_element_prompt(elements: list[str]) -> str:
    if len(elements) == 1:
        return elements[0]
    all_elements = ", ".join(elements)
    return (
        f"a professional studio photograph featuring all of the following objects "
        f"together in one scene: {all_elements}. "
        f"Every single object is clearly visible and in full frame. "
        f"Wide composition showing all items simultaneously, nothing cropped or missing"
    )


# ── Intent rewriting ───────────────────────────────────────────────────────────

def rewrite_versus(left_raw: str, right_raw: str) -> str:
    def _visual(raw: str) -> str:
        v = get_city_visual(raw) if is_arabic(raw) else raw.strip()
        if is_arabic(v):
            v = " ".join(ARABIC_PATTERN.sub("", translate_arabic(v)).split()).strip() or v
        return v

    return (
        f"Split screen image divided by a clean vertical line: "
        f"left side showing {_visual(left_raw)}, "
        f"right side showing {_visual(right_raw)}. "
        f"Both sides equal in size, highly detailed, dramatic composition"
    )


def rewrite_before_after(subject_raw: str, transformation_raw: str) -> str:
    def clean(text: str) -> str:
        if not text:
            return ""
        if is_arabic(text):
            translated = translate_arabic(text)
            return " ".join(ARABIC_PATTERN.sub("", translated).split()).strip() or text
        return text.strip()

    subject = clean(subject_raw)
    transformation = clean(transformation_raw)

    before_state = after_state = ""
    lookup_key = (transformation_raw or "").strip()
    if lookup_key in TRANSFORMATION_CONTEXT:
        before_state, after_state = TRANSFORMATION_CONTEXT[lookup_key]
    else:
        for key, (b, a) in TRANSFORMATION_CONTEXT.items():
            if key in (transformation_raw or "") or key in (subject_raw or ""):
                before_state, after_state = b, a
                break

    if subject and before_state:
        left_desc, right_desc = f"{subject}, {before_state}", f"{subject}, {after_state}"
    elif subject:
        left_desc = f"{subject} in original old state, aged, worn"
        right_desc = f"{subject} after {transformation or 'transformation'}, modern, improved"
    elif transformation:
        left_desc = before_state or f"original state before {transformation}"
        right_desc = after_state or f"final result after {transformation}"
    else:
        left_desc = "original state, old, worn-out"
        right_desc = "transformed result, new, modern, improved"

    return (
        f"Split screen comparison image with 'BEFORE' label on left and 'AFTER' label on right, "
        f"divided by a clean vertical line: "
        f"left side showing {left_desc}, "
        f"right side showing {right_desc}. "
        f"Dramatic transformation reveal, equal sides, same lighting angle, professional photography"
    )


def detect_and_rewrite(user_prompt: str) -> tuple[str, str]:
    stripped = user_prompt.strip()

    ba_match = BEFORE_AFTER_PATTERN.match(stripped)
    if ba_match:
        subject_raw = (ba_match.group(1) or "").strip()
        transform_raw = (ba_match.group(2) or "").strip()
        logger.info("Before/after detected | subject=[%s] transform=[%s]", subject_raw, transform_raw)
        return rewrite_before_after(subject_raw, transform_raw), "before_after"

    vs_match = VERSUS_PATTERN.match(stripped)
    if vs_match:
        left, right = vs_match.group(1).strip(), vs_match.group(2).strip()
        logger.info("Versus detected: [%s] vs [%s]", left, right)
        return rewrite_versus(left, right), "versus"

    return "", "normal"


def build_prompt(user_prompt: str) -> str:
    arabic = is_arabic(user_prompt)
    core, intent = detect_and_rewrite(user_prompt)

    if intent in ("versus", "before_after"):
        return f"{VISUAL_SYSTEM_INSTRUCTION}. {core}, {QUALITY_SUFFIX}"

    if arabic:
        raw_elements = extract_elements(user_prompt, arabic=True)
        translated = [translate_arabic(el) for el in raw_elements]
        cleaned = [
            " ".join(ARABIC_PATTERN.sub("", el).split()).strip()
            for el in translated
        ]
        core = compose_multi_element_prompt([el for el in cleaned if el])
    else:
        elements = extract_elements(user_prompt, arabic=False)
        core = compose_multi_element_prompt(elements)

    return f"{VISUAL_SYSTEM_INSTRUCTION}. {core}, {QUALITY_SUFFIX}"


# ── Secure image proxy ─────────────────────────────────────────────────────────

async def upload_to_temp_host(image_bytes: bytes) -> str | None:
    """
    Upload image bytes to 0x0.st (anonymous, short-lived) and return a clean
    public URL that contains no bot credentials.

    Returns None if the upload fails; callers should fall back to generation
    without an image reference in that case.
    """
    session = await _get_session()
    try:
        data = aiohttp.FormData()
        data.add_field("file", image_bytes, filename="photo.jpg", content_type="image/jpeg")
        async with session.post(
            "https://0x0.st",
            data=data,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            if resp.status == 200:
                url = (await resp.text()).strip()
                if url.startswith("https://"):
                    logger.info("Temp host upload OK → %s", url)
                    return url
            logger.warning("Temp host upload failed: HTTP %s", resp.status)
    except Exception:
        logger.exception("Failed to upload image to temp host")
    return None


# ── Public API ─────────────────────────────────────────────────────────────────

class ImageGenerationError(Exception):
    pass


async def generate_image(
    prompt: str,
    width: int = 1024,
    height: int = 1024,
    reference_image_bytes: bytes | None = None,
) -> bytes:
    """
    Generate (or edit) an image via Pollinations.

    When ``reference_image_bytes`` are provided the image is first uploaded to
    an anonymous temp host to obtain a clean, token-free URL that is then
    passed to Pollinations as the ``image`` parameter.  The bot token is never
    sent to any external service.
    """
    final_prompt = build_prompt(prompt)
    encoded_prompt = urllib.parse.quote(final_prompt)
    seed = random.randint(1, 999_999)

    params = f"width={width}&height={height}&nologo=true&enhance=true&seed={seed}"

    if reference_image_bytes:
        temp_url = await upload_to_temp_host(reference_image_bytes)
        if temp_url:
            encoded_ref = urllib.parse.quote(temp_url, safe="")
            params += f"&image={encoded_ref}"
            logger.info("Image edit mode — reference via temp host")
        else:
            logger.warning("Temp upload failed — falling back to generation-only mode")

    request_url = f"{POLLINATIONS_BASE_URL}/{encoded_prompt}?{params}"
    logger.info("Image request | prompt=%.60s… | seed=%d", prompt, seed)

    session = await _get_session()
    try:
        async with session.get(request_url) as response:
            if response.status != 200:
                logger.error("Pollinations HTTP %s", response.status)
                raise ImageGenerationError(
                    f"Image service returned unexpected status: {response.status}"
                )
            data = await response.read()
            logger.info("Image received — %d bytes", len(data))
            return data

    except aiohttp.ClientError as e:
        logger.exception("Connection error")
        raise ImageGenerationError(f"Could not reach the image service: {e}") from e
    except ImageGenerationError:
        raise
    except Exception as e:
        logger.exception("Unexpected error")
        raise ImageGenerationError(f"Unexpected error: {e}") from e
