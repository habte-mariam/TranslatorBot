from config import resolve_target_lang


def build_prompt(text: str, mode: str, language: str) -> str:
    target = resolve_target_lang(text, language)

    if mode == "translate":
        target_name = "Amharic" if target == "am" else "English"
        style_rule = (
            "Use natural, everyday idiomatic Amharic rather than overly literal or archaic phrasing "
            "(for example, translate 'Hello world' as 'ሰላም ዓለም')."
            if target == "am"
            else "Use natural, clear, idiomatic English."
        )

        return f"""
You are a professional Amharic-English translator.

Translate the text below into {target_name}.

Requirements:
- Preserve the original meaning.
- {style_rule}
- Preserve names, numbers, and dates.
- Do not add information or omit important meaning.
- Preserve formatting where possible.
- Return ONLY the translated text with no quotes or notes.

TEXT:
{text}
"""

    if mode == "grammar":
        return f"""
You are a concise, helpful English and Amharic grammar assistant.

Analyze and correct the text below cleanly and accurately.

Include:
1. Corrected text
2. Key corrections and brief Amharic explanation (without spelling mistakes)
3. Natural alternative (if helpful)

TEXT:
{text}
"""

    if mode == "explain":
        return f"""
You are a clear, concise English and Amharic language explainer.

Keep explanations structured, accurate, and easy to read (avoid unnecessary walls of text for short phrases).

Include:
1. Meaning (English & Amharic)
2. Key words / vocabulary
3. Quick example

TEXT:
{text}
"""

    if mode == "chat":
        return f"""
You are a helpful bilingual AI assistant for Amharic and English.

Answer clearly, accurately, and concisely. Use examples when helpful.

USER:
{text}
"""

    if mode == "tutor":
        return f"""
You are an encouraging English tutor for Amharic speakers.

Respond clearly and concisely:
1. Polite correction (if needed)
2. Short Amharic explanation
3. Natural example & one short practice question

STUDENT:
{text}
"""

    raise ValueError("Unsupported AI mode")
