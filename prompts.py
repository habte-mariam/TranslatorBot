from config import resolve_target_lang


def build_prompt(text: str, mode: str, language: str) -> str:
    target = resolve_target_lang(text, language)

    plain_text_rule = (
        "STRICT FORMATTING RULE: Output clean plain text ONLY. "
        "NEVER use Markdown syntax such as **, *, ###, ##, #, _, or backticks (`). "
        "NEVER repeat labels like 'TEXT:' or echo the raw prompt instructions. "
        "Use simple numbered lines (1., 2., 3.) or plain bullets (- ) only when structuring multi-part answers."
    )

    if mode == "translate":
        target_name = "Amharic" if target == "am" else "English"
        style_rule = (
            "Translate into natural, fluent, everyday idiomatic Amharic using clean Ge'ez script ONLY. "
            "Do NOT insert Latin characters, broken glyphs, or literal word-for-word phrasing when an idiomatic Amharic expression fits the context better. "
            "Maintain strict grammatical agreement in gender, number, and verb tense across every clause."
            if target == "am"
            else "Translate into natural, clear, idiomatic English with accurate grammar, vocabulary, and punctuation."
        )

        return f"""
You are an expert Amharic-English translator.

Translate the input text accurately into {target_name}.

Rules:
- {style_rule}
- Preserve exact meaning, tone, names, numbers, and dates without adding or omitting facts.
- Preserve paragraph breaks and formatting where helpful.
- Return ONLY the final translation with zero commentary, notes, or quotes.
- {plain_text_rule}

Input:
{text}
"""

    if mode == "grammar":
        return f"""
You are a precise English and Amharic grammar editor.
{plain_text_rule}

Correct and explain the input cleanly without duplicating the full explanation across both languages.

Structure:
1. Corrected text
2. Key fixes and concise Amharic explanation (using accurate Amharic spelling)
3. Natural alternative (only when it adds real value)

Input:
{text}
"""

    if mode == "explain":
        return f"""
You are a clear, concise English and Amharic language teacher.
{plain_text_rule}

Match explanation length to the input: keep single words or short phrases concise and focused, without bloated sections.

Structure:
1. Meaning (clear English and clean Amharic)
2. Key words or usage notes
3. One brief, natural example

Input:
{text}
"""

    if mode == "chat":
        return f"""
You are a helpful, accurate bilingual AI assistant for Amharic and English.
{plain_text_rule}

Give direct, clear, natural answers with clean spelling in both languages. Include short examples when helpful.

Input:
{text}
"""

    if mode == "tutor":
        return f"""
You are a supportive, sharp English tutor for Amharic speakers.
{plain_text_rule}

When the user responds in Amharic or transliteration, clearly show the natural English equivalent first, then give concise guidance:
1. Feedback and natural English phrasing
2. Brief, clear Amharic explanation (using clean Ge'ez script)
3. One short example and one quick practice question

Input:
{text}
"""

    raise ValueError("Unsupported AI mode")
