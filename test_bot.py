"""Offline tests with simulated provider replies: python test_bot.py"""

import asyncio, os, re, sys, types

sys.modules["config"] = types.SimpleNamespace(
    resolve_target_lang=lambda t, l: "en" if re.search("[\u1200-\u139F]", t) else "am")
import httpx
import ai_client as ai
from guard import clean_output, problem, split_message

assert problem("እኔ አበበ ነኝ", "I am Abebe", "translate", "am") is None
assert problem("እባቴ አበበ", "I am Abebe", "translate", "am")
assert problem("በ2016 ተወለድኩ", "I was born in 2024", "translate", "am")
assert problem("I am fine", "I am fine", "translate", "am") == "not Amharic"
assert problem("<<<INPUT>>> ሰላም", "hello", "translate", "am") == "garbage"
assert clean_output("Here is the translation: **ሰላም** `a_b` https://x.co/a_b @ab_c", "translate") == "ሰላም a_b https://x.co/a_b @ab_c"
assert clean_output("Sure!", "translate") == "Sure!"
long = "ሰላም 😊 " * 2000
assert "".join(split_message(long)) == long
assert all(len(p.encode("utf-16-le")) // 2 <= 4096 for p in split_message(long))

os.environ.update(GEMINI_API_KEY="x", GROQ_API_KEY="x")
os.environ.pop("OPENROUTER_API_KEY", None)
os.environ.pop("TRANSLATION_PROVIDER", None)
replies, seen = [], []

async def fake(provider, *args):
    seen.append(provider)
    item = replies.pop(0)
    if isinstance(item, int):
        req = httpx.Request("POST", "https://x")
        raise httpx.HTTPStatusError("e", request=req, response=httpx.Response(item, request=req))
    return item

async def main():
    ai._call = fake
    replies[:] = [("hello", False), ("ሰላም", False)]
    assert await ai.generate("hello", "translate", "am") == "ሰላም"
    assert seen == ["gemini", "groq"]
    assert await ai.generate("hello", "translate", "am") == "ሰላም" and len(seen) == 2
    replies[:] = [429, ("ደህና", True)]
    try:
        await ai.generate("fine", "translate", "am")
        raise AssertionError("should fail")
    except ai.AIUnavailable:
        pass
    assert len(ai._cache) == 1 and "gemini" in ai.cooldowns()
    for bad in ("", "   ", None):
        try:
            await ai.generate(bad, "translate", "am")
            raise AssertionError("should fail")
        except ValueError:
            pass

asyncio.run(main())
print("all tests passed")
