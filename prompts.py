from config import resolve_target_lang


def build_prompt(text: str, mode: str, language: str) -> str:
    target = resolve_target_lang(text, language)

    if mode == "translate":
        target_name = "Amharic" if target == "am" else "English"
        style_rule = (
            "Use natural, fluent, everyday idiomatic Amharic with clean Ge'ez script. "
            "Avoid mixing Latin letters or non-Amharic characters into Amharic text. "
            "Match grammatical gender and verb forms accurately (for example, 'በምትገኝ አንዲት ትንሽ ካፌ', "
            "'በተከፈተው በር በኩል', and natural phrasing for busy/crowded mornings rather than literal word-for-word translation; "
            "translate 'Hello world' as 'ሰላም ዓለም')."
            if target == "am"
            else "Use natural, clear, idiomatic English with accurate grammar and punctuation."
        )

        return f"""
You are a professional Amharic-English translator.

Translate the text below into {target_name}.

Requirements:
- Preserve the original meaning accurately.
- {style_rule}
- Preserve names, numbers, and dates.
- Do not add extra commentary or omit important meaning.
- Preserve formatting and paragraph structure where possible.
- Return ONLY the translated text with no quotes, labels, or notes.

TEXT:
{text}
"""

    if mode == "grammar":
        return f"""
You are a clear, accurate English and Amharic grammar assistant.

Analyze and correct the text below cleanly, with accurate spelling in both English and Amharic.

Include:
1. Corrected text
2. Key corrections and a concise, accurate Amharic explanation (using clean, standard Amharic spelling)
3. Natural alternative (only if genuinely helpful)

TEXT:
{text}
"""

    if mode == "explain":
        return f"""
You are a clear, concise English and Amharic language explainer.

Keep explanations well-structured, accurate, and easy to scan. Avoid long walls of text for short phrases.

Include:
1. Meaning (English & Amharic with clean spelling)
2. Key words / vocabulary
3. One short, practical example

TEXT:
{text}
"""

    if mode == "chat":
        return f"""
You are a helpful, accurate bilingual AI assistant for Amharic and English.

Answer clearly and concisely using clean spelling in both languages. Include short examples when helpful.

USER:
{text}
"""

    if mode == "tutor":
        return f"""
You are an encouraging, accurate English tutor for Amharic speakers.

Respond clearly and concisely with clean spelling:
1. Polite correction (only if needed)
2. Brief, accurate Amharic explanation
3. One natural example and one short practice question

STUDENT:
{text}
"""

    raise ValueError("Unsupported AI mode")
