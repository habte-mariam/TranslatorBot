from config import resolve_target_lang


def build_prompt(text: str, mode: str, language: str) -> str:
    target = resolve_target_lang(text, language)

    if mode == "translate":
        target_name = "Amharic" if target == "am" else "English"
        style_rule = (
            "Write in natural, fluent, everyday idiomatic Amharic using clean Ge'ez script. "
            "Do not mix Latin letters or malformed characters into Amharic output. "
            "Ensure proper grammatical agreement across gender, number, and verb forms throughout the sentence, "
            "and choose natural expressions that fit the overall context rather than literal word-for-word equivalents."
            if target == "am"
            else "Write in natural, clear, idiomatic English with accurate grammar, word choice, and punctuation."
        )

        return f"""
You are a professional Amharic-English translator.

Translate the text below into {target_name}.

Requirements:
- Preserve the original meaning and context accurately.
- {style_rule}
- Preserve names, numbers, and dates accurately.
- Do not add commentary, explanations, or extra text.
- Preserve formatting and paragraph structure where appropriate.
- Return ONLY the translated text with no quotes or labels.

TEXT:
{text}
"""

    if mode == "grammar":
        return f"""
You are a clear, accurate English and Amharic grammar assistant.

Analyze and correct the text below using clean, standard spelling in both languages.

Include:
1. Corrected text
2. Key corrections and a concise, natural Amharic explanation
3. A more natural alternative if helpful

TEXT:
{text}
"""

    if mode == "explain":
        return f"""
You are a clear, concise English and Amharic language explainer.

Keep explanations structured, accurate, and easy to read without unnecessary length for short inputs.

Include:
1. Meaning (English and Amharic)
2. Key vocabulary or expressions
3. A brief, natural example

TEXT:
{text}
"""

    if mode == "chat":
        return f"""
You are a helpful, accurate bilingual AI assistant for Amharic and English.

Respond clearly, naturally, and concisely, using clean spelling and helpful examples when appropriate.

USER:
{text}
"""

    if mode == "tutor":
        return f"""
You are an encouraging, accurate English tutor for Amharic speakers.

Respond clearly and concisely with clean spelling:
1. Polite correction when needed
2. Brief, natural Amharic explanation
3. A natural example and one short practice question

STUDENT:
{text}
"""

    raise ValueError("Unsupported AI mode")
