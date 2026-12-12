import os
import re
import json
import urllib.request


SYSTEM_PROMPT = """You are the Crisis Constraint Parser for SolarGrid-AI at Air University Multan Campus.
Convert the administrator's natural-language disruption alert into a strict JSON object with these exact keys:
- "outages_override": object mapping "F1" and "F2" to arrays of 24-hour integer outage hours (between 8 and 15).
- "solar_multiplier": float between 0.1 and 1.0 (e.g., if solar dropped by 60%, set 0.4; if reduced to 30%, set 0.3; if normal, set 1.0).
- "cloud_cover_override": number between 0 and 100 or null if not mentioned.
- "unavailable_instructors": object mapping exact instructor name from the provided list to array of unavailable 24-hour integers (8 to 15).
- "crisis_title": short 3-6 word label for this disruption.
- "summary": 2-sentence clear explanation of what constraints changed and why labs/classes are being shifted.

Return ONLY valid JSON without markdown code fences."""


def _parse_hour_token(val_str, ampm):
    h = int(val_str)
    if ampm:
        ap = ampm.lower()
        if ap == "pm" and h < 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
    elif 1 <= h <= 4:
        h += 12
    return h


def _local_nlp_fallback(message, base_outages, instructor_names):
    text = message.lower()
    outages = {
        "F1": list(base_outages.get("F1", [])),
        "F2": list(base_outages.get("F2", [])),
    }

    range_match = re.search(
        r"(\d{1,2})\s*(am|pm)?\s*(?:to|-|until|till)\s*(\d{1,2})\s*(am|pm)?",
        text,
    )
    extracted_hours = []
    if range_match:
        h1 = _parse_hour_token(range_match.group(1), range_match.group(2) or range_match.group(4))
        h2 = _parse_hour_token(range_match.group(3), range_match.group(4))
        if h2 <= h1:
            h2 = min(16, h1 + 2)
        extracted_hours = [h for h in range(h1, h2) if 8 <= h <= 15]

    after_match = re.search(r"after\s+(\d{1,2})\s*(am|pm)?", text)
    after_hours = []
    if after_match:
        ha = _parse_hour_token(after_match.group(1), after_match.group(2))
        after_hours = [h for h in range(ha, 16) if 8 <= h <= 15]

    feeder_mentioned = False
    if "feeder 2" in text or "f2" in text or "lab block" in text:
        feeder_mentioned = True
        hrs = extracted_hours or after_hours or [12, 13, 14]
        outages["F2"] = sorted(set(outages["F2"] + hrs))

    if "feeder 1" in text or "f1" in text or "academic block" in text:
        feeder_mentioned = True
        hrs = extracted_hours or after_hours or [10, 11]
        outages["F1"] = sorted(set(outages["F1"] + hrs))

    if not feeder_mentioned and any(k in text for k in ["wapda", "outage", "trip", "blackout", "load shedding", "loadshedding"]):
        hrs = extracted_hours or after_hours or [11, 12, 13]
        outages["F2"] = sorted(set(outages["F2"] + hrs))

    solar_mult = 1.0
    drop_match = re.search(r"(?:drop|dropped|down|loss|fell|reduced)\s*(?:by)?\s*(\d{1,2})\s*%", text)
    to_match = re.search(r"(?:to|at)\s*(\d{1,2})\s*%\s*(?:capacity|output|solar)?", text)

    if to_match and ("to " in to_match.group(0) or "at " in to_match.group(0)):
        pct = int(to_match.group(1))
        if "cloud" not in text[max(0, to_match.start() - 15):to_match.end() + 15]:
            solar_mult = max(0.15, min(1.0, pct / 100.0))
    elif drop_match:
        drop_pct = int(drop_match.group(1))
        solar_mult = max(0.15, min(1.0, 1.0 - drop_pct / 100.0))
    elif "dust storm" in text or "andhi" in text:
        solar_mult = 0.40
    elif "inverter" in text and any(w in text for w in ["fault", "trip", "down", "fail"]):
        solar_mult = 0.35

    cloud_override = None
    cloud_match = re.search(r"(\d{1,3})\s*%\s*cloud", text)
    if cloud_match:
        cloud_override = min(100.0, max(0.0, float(cloud_match.group(1))))
    elif "heavy cloud" in text or "overcast" in text or "rain" in text:
        cloud_override = 80.0
    elif "dust storm" in text:
        cloud_override = 65.0

    unavail = {}
    for inst in instructor_names:
        last_name = inst.split()[-1].lower()
        if inst.lower() in text or last_name in text:
            if any(w in text for w in ["unavailable", "absent", "leave", "busy", "cannot", "can't", "not available"]):
                unavail[inst] = after_hours or extracted_hours or [13, 14, 15]

    title_parts = []
    if solar_mult < 0.99:
        title_parts.append(f"Solar at {int(solar_mult * 100)}%")
    if feeder_mentioned or "outage" in text or "trip" in text:
        title_parts.append("Feeder Outage")
    if unavail:
        title_parts.append("Faculty Update")
    crisis_title = " + ".join(title_parts) if title_parts else "Live Schedule Disruption"

    summary = (
        f"Parsed live disruption constraints: solar multiplier set to {solar_mult:.2f}, "
        f"Feeder 1 outages at {outages['F1']}, Feeder 2 outages at {outages['F2']}"
        + (f", and instructor availability updated for {', '.join(unavail.keys())}." if unavail else ".")
    )

    return {
        "mode": "Local NLP Fallback (Add GEMINI_API_KEY in .env for Live LLM)",
        "outages_override": outages,
        "solar_multiplier": round(solar_mult, 2),
        "cloud_cover_override": cloud_override,
        "unavailable_instructors": unavail,
        "crisis_title": crisis_title,
        "summary": summary,
    }


def _call_gemini_api(api_key, user_prompt):
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=18) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(raw_text)


def _call_openai_api(api_key, user_prompt):
    model_name = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    url = "https://api.openai.com/v1/chat/completions"
    payload = {
        "model": model_name,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=18) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw_text = data["choices"][0]["message"]["content"]
    return json.loads(raw_text)


def _normalize_parsed(parsed, base_outages, mode):
    out_raw = parsed.get("outages_override") or {}
    f1 = sorted(set(int(h) for h in out_raw.get("F1", base_outages.get("F1", [])) if 8 <= int(h) <= 15))
    f2 = sorted(set(int(h) for h in out_raw.get("F2", base_outages.get("F2", [])) if 8 <= int(h) <= 15))

    mult = float(parsed.get("solar_multiplier", 1.0))
    mult = round(max(0.1, min(1.0, mult)), 2)

    cloud = parsed.get("cloud_cover_override")
    if cloud is not None:
        cloud = round(max(0.0, min(100.0, float(cloud))), 1)

    unavail_clean = {}
    for k, v in (parsed.get("unavailable_instructors") or {}).items():
        if isinstance(v, list):
            hrs = sorted(set(int(h) for h in v if 8 <= int(h) <= 15))
            if hrs:
                unavail_clean[str(k)] = hrs

    return {
        "mode": mode,
        "outages_override": {"F1": f1, "F2": f2},
        "solar_multiplier": mult,
        "cloud_cover_override": cloud,
        "unavailable_instructors": unavail_clean,
        "crisis_title": str(parsed.get("crisis_title", "Live Crisis Re-Optimization")),
        "summary": str(parsed.get("summary", "Updated microgrid and academic constraints successfully.")),
    }


def parse_crisis_prompt(message, base_outages, instructor_names):
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    user_prompt = (
        f"{SYSTEM_PROMPT}\n\n"
        f"Current default outages: {json.dumps(base_outages)}\n"
        f"Known instructors: {json.dumps(instructor_names)}\n"
        f'Admin Crisis Message: "{message}"'
    )

    if gemini_key:
        try:
            parsed = _call_gemini_api(gemini_key, user_prompt)
            return _normalize_parsed(parsed, base_outages, mode="Google Gemini API (Live LLM)")
        except Exception as exc:
            fb = _local_nlp_fallback(message, base_outages, instructor_names)
            fb["mode"] = f"Local NLP Fallback (Gemini API error: {type(exc).__name__})"
            return fb

    if openai_key:
        try:
            parsed = _call_openai_api(openai_key, user_prompt)
            return _normalize_parsed(parsed, base_outages, mode="OpenAI API (Live LLM)")
        except Exception as exc:
            fb = _local_nlp_fallback(message, base_outages, instructor_names)
            fb["mode"] = f"Local NLP Fallback (OpenAI API error: {type(exc).__name__})"
            return fb

    return _local_nlp_fallback(message, base_outages, instructor_names)
