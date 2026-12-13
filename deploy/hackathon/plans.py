"""Server-owned INR monthly plans. Clients cannot choose prices or allowances."""

import os

FREE_FEATURES = [
    "Sleep, movement, food, hydration, focus, screen-time and stress tracking",
    "Saved health records, goals, reminders and existing tracking summaries",
    "Rule-based Aayu daily guidance (not generative AI)",
    "Access to existing records and available privacy controls after cancellation",
]

AI_TOOLS = {
    "plate_studio": {"title": "Plate Studio", "tier": "plus",
        "description": "Flexible meal ideas from your food preferences and ingredients, without invented calorie counts."},
    "movement_mixer": {"title": "Movement Mixer", "tier": "plus",
        "description": "A practical steps, strength or sport session shaped around the time and equipment you enter."},
    "calm_studio": {"title": "Calm Studio", "tier": "plus",
        "description": "A short, gentle meditation script tailored to the time and mood you choose."},
    "daily_compass": {"title": "Daily Compass", "tier": "plus",
        "description": "Turn a brief check-in into one grounded, optional focus for today."},
    "video_coach": {"title": "Video Coach", "tier": "plus",
        "description": "Get bounded, timestamped practice observations and drills from a short sports clip."},
    "pattern_lab": {"title": "Pattern Lab", "tier": "pro",
        "description": "Explore user-entered weekly signals and design one small experiment; no diagnosis or prediction."},
    "habit_experiment": {"title": "Habit Experiment Builder", "tier": "pro",
        "description": "Create a reversible, seven-day behavior experiment with a simple reflection question."},
    "wellness_arc": {"title": "Wellness Arc", "tier": "max",
        "description": "Draft a flexible four-week sequence of small habits from preferences you choose to share."},
    "coach_brief": {"title": "Coach-Ready Brief", "tier": "max",
        "description": "Prepare a private, user-controlled summary that you can review before choosing whether to share it."},
}

PLANS = {
    "free": {"id":"free", "name":"Free", "amount_inr":"0.00", "ai_limit":0, "voice_limit":0, "available":True, "tools":[]},
    "plus": {"id":"plus", "name":"Aayu Plus", "amount_inr":"999.00", "ai_limit":100, "voice_limit":30, "available":True,
             "tools":["plate_studio", "movement_mixer", "calm_studio", "daily_compass", "video_coach"]},
    # Pro and Max describe human services that are not staffed. They cannot be
    # checked out, whatever the client sends, until the owner approves a launch.
    "pro": {"id":"pro", "name":"Aayu Pro", "amount_inr":"3999.00", "ai_limit":500, "voice_limit":150, "available":False,
            "tools":["plate_studio", "movement_mixer", "calm_studio", "daily_compass", "pattern_lab", "habit_experiment"]},
    "max": {"id":"max", "name":"Aayu Max", "amount_inr":"9999.00", "ai_limit":1500, "voice_limit":500, "available":False,
            "tools":["plate_studio", "movement_mixer", "calm_studio", "daily_compass", "pattern_lab", "habit_experiment", "wellness_arc", "coach_brief"]},
}
PAID_PLAN_IDS = frozenset(PLANS) - {"free"}
PURCHASABLE_PLAN_IDS = frozenset(pid for pid in PAID_PLAN_IDS if PLANS[pid]["available"])

# Plain-language comparison used by the plan page. Planned items are never "included".
COMPARISON = {
    "free": {"status": "Available",
             "what_you_get": "All tracking, history, goals, corrections, export and deletion.",
             "ai_voice": "None", "human": "None", "review_frequency": "None",
             "privacy": "Tracking stays on your device unless you choose to share."},
    "plus": {"status": "Not yet available — payments not enabled",
             "what_you_get": "Plate Studio, Movement Mixer, Calm Studio and Daily Compass, plus source-linked AI coaching and voice within proposed monthly limits.",
             "ai_voice": "100 AI and 30 voice requests a month (proposed)", "human": "None",
             "review_frequency": "None",
             "privacy": "Only the fields you consent to are sent to the AI provider."},
    "pro": {"status": "Planned preview — not available to buy.",
            "what_you_get": "Planned: Plus tools, Pattern Lab and Habit Experiment Builder. No human-coach service is currently staffed.",
            "ai_voice": "Planned", "human": "Planned: facilitated group and human habit-plan review",
            "review_frequency": "Planned: to be defined before launch",
            "privacy": "Coaches would see only the fields you choose to share."},
    "max": {"status": "Planned preview — not available to buy.",
            "what_you_get": "Planned: Pro tools, Wellness Arc and a private Coach-Ready Brief. This is AI preparation, not access to a human coach.",
            "ai_voice": "Planned", "human": "Planned: named coach, one-to-one reviews",
            "review_frequency": "Planned: with written response commitments",
            "privacy": "Coaches would see only the fields you choose to share."},
}


def public_catalog():
    stripe_demo = os.getenv('STRIPE_TEST_ENABLED') == 'true' and os.getenv('STRIPE_WEBHOOK_SECRET', '').startswith('whsec_')
    ai_ready = bool(os.getenv('GEMINI_API_KEY') and os.getenv('GEMINI_MODEL'))
    voice_ready = bool(os.getenv('SARVAM_API_KEY') and os.getenv('SARVAM_SPEAKER'))
    comparison = {**COMPARISON['plus'],
        'status': 'Stripe test checkout available' if stripe_demo else 'Payments not enabled',
        'what_you_get': ('Test subscription and free tracking. AI and voice are still being connected.'
                         if not (ai_ready and voice_ready) else COMPARISON['plus']['what_you_get'])}
    return [{**plan, "currency":"INR", "interval":"month", "comparison": COMPARISON[plan_id],
             "ai_tools":[{"id":tool_id, **AI_TOOLS[tool_id]} for tool_id in plan["tools"]],
             "price_label": ("Free" if plan_id == "free" else
                 "₹999 per month · Stripe test only" if plan_id == "plus" and stripe_demo else
                 f"Proposed ₹{int(float(plan['amount_inr'])):,} per month · Price not final"),
             "features": (FREE_FEATURES if plan_id == 'free' else
                 ['All Free features',
                  'Gemini wellness tools' if ai_ready else 'Gemini wellness tools (not connected)',
                  'Voice replies' if voice_ready else 'Voice replies (not connected)'])}
            | ({'comparison': comparison} if plan_id == 'plus' else {})
            for plan_id, plan in PLANS.items()]
