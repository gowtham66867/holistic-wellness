# Aayu deployed product feature demo

Video: [Aayu-Product-Feature-Demo.mp4](Aayu-Product-Feature-Demo.mp4) (2:57)

The video is a screen recording of the Aayu workspace, not a slide presentation. Its live sections use the Cloud Run deployment at https://aayu-stripe-demo-412542191970.asia-south1.run.app/workspace/. The client and coach sections use the same application source with seeded synthetic accounts on localhost; the on-screen lower third labels those shots `LOCAL SYNTHETIC TEST DATA`.

## What the video shows

1. The public Today view opens without a sign-in page. Google account access is an explicit action, not an automatic login based on an email address.
2. Daily check-in inputs and area previews on the public page. These preview values are not sent to the server or persisted as health records.
3. Client check-ins, history, consent choices and access log, demonstrated with a synthetic local account.
4. Coach team, review queue and group summary, demonstrated with a synthetic local account. Assignment and current consent govern access.
5. The live Stripe test catalog. Aayu Plus is INR 999 per month in test mode. Guest checkout is disabled; paid access requires a verified client account and server-verified payment.
6. Sarvam voice is configured for eligible paid use. Gemini generation is **not** configured on this Cloud Run service and is not depicted as live.

Narration was generated with Sarvam Bulbul v4 Flash. Gemini TTS was attempted but its API returned HTTP 402 (billing required), so this version makes no Gemini-voice claim. No real payment, private health data or completed Google sign-in is shown. The screen recording uses Playwright with Google Chrome; audio and video were assembled with FFmpeg. The narration and capture sequence are in `tool/build_deployed_product_video.py` and `tool/capture_deployed_video.cjs`.
