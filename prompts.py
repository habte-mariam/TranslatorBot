from config import resolve_target_lang


def build_prompt(text: str, mode: str, language: str) -> str:
    target = resolve_target_lang(text, language)

    formatting_rule = (
        "CRITICAL FORMATTING RULE: Output clean plain text ONLY. "
        "Do NOT use Markdown symbols such as **, *, ###, ##, #, or backticks (`). "
        "Do NOT repeat the user's input label like 'TEXT:'. "
        "Use simple numbered lines (1., 2., 3.) or bullet points (•) for structure."
    )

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
- Return ONLY the translated text with no quotes, labels, or Markdown symbols.

{text}
"""

    if mode == "grammar":
        return f"""
You are a clear, accurate English and Amharic grammar assistant.
{formatting_rule}

Analyze and correct the text below cleanly without repeating explanations in two languages.

Structure:
1. Corrected text
2. Key corrections and concise Amharic explanation
3. Natural alternative (only if genuinely helpful)

Input:
{text}
"""

    if mode == "explain":
        return f"""
You are a clear, concise English and Amharic language explainer.
{formatting_rule}

Keep explanations brief, accurate, and easy to read (match response length to input length—keep single words short).

Structure:
1. Meaning (English & Amharic)
2. Key vocabulary / usage notes
3. One short, natural example

Input:
{text}
"""

    if mode == "chat":
        return f"""
You are a helpful, accurate bilingual AI assistant for Amharic and English.
{formatting_rule}

Respond clearly, naturally, and concisely, using clean spelling and helpful examples when appropriate.

Input:
{text}
"""

    if mode == "tutor":
        return f"""
You are an encouraging, natural English tutor for Amharic speakers.
{formatting_rule}

Keep responses short, warm, and practical:
1. Feedback or polite correction (if needed)
2. Brief Amharic tip
3. One natural example & one short practice question

Input:
{text}
"""

    raise ValueError("Unsupported AI mode")
